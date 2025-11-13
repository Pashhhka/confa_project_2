import argparse
import sys
import os
import re
import tempfile
import zipfile
from urllib.parse import urlparse
from urllib.request import urlopen, Request
from urllib.error import URLError
from collections import deque
import subprocess  # Для вызова PlantUML


def validate_args(args):
    errors = []

    # package_name
    if not args.package_name or not args.package_name.strip():
        errors.append("package_name must be a non-empty string")

    # repository_url или test_repo_path
    if not args.test_repo_mode:
        if not args.repository_url or not args.repository_url.strip():
            errors.append("repository_url must be a non-empty string when test_repo_mode is False")
    else:
        if not args.test_repo_path or not args.test_repo_path.strip():
            errors.append("test_repo_path must be a non-empty string when test_repo_mode is True")

    # test_repo_mode
    if not isinstance(args.test_repo_mode, bool):
        pass

    # test_repo_path (если нужен)
    if args.test_repo_mode:
        if not os.path.exists(args.test_repo_path):
            errors.append(f"test_repo_path '{args.test_repo_path}' does not exist")

    # package_version
    if not args.package_version or not args.package_version.strip():
        errors.append("package_version must be a non-empty string")

    # output_image
    if not args.output_image or not args.output_image.strip():
        errors.append("output_image must be a non-empty string")

    # ascii_tree_mode
    if not isinstance(args.ascii_tree_mode, bool):
        pass

    # max_depth
    if args.max_depth < 0:
        errors.append("max_depth must be a non-negative integer")

    if errors:
        raise ValueError("Validation errors:\n" + "\n".join(errors))


def load_test_graph(path):
    """
    Загружает граф из тестового файла.
    Формат:
    A -> B
    A -> C
    B -> D
    """
    graph = {}
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if '->' in line:
                src, dest = line.split('->')
                src = src.strip()
                dest = dest.strip()
                if src not in graph:
                    graph[src] = []
                graph[src].append(dest)
    return graph


def get_dependencies_from_test_graph(graph, package_name):
    return graph.get(package_name, [])


def extract_dependencies_from_setup_py(content):
    """
    Извлекает зависимости из install_requires в setup.py.
    Улучшенная версия, умеет работать с переменными и условиями версий.
    """
    # Найдём, что передаётся в install_requires
    install_requires_match = re.search(r'install_requires\s*=\s*([^\n,]+)', content)
    if not install_requires_match:
        return []

    value = install_requires_match.group(1).strip()

    # Если это переменная (например, install_requires=requires)
    if not value.startswith('['):
        var_name = value
        var_pattern = rf'{var_name}\s*=\s*\[(.*?)\]'
        var_match = re.search(var_pattern, content, re.DOTALL)
        if not var_match:
            return []
        req_str = var_match.group(1)
    else:
        req_str = value.strip().strip('[]')

    # Убираем комментарии (строки, начинающиеся с #)
    lines = req_str.splitlines()
    filtered_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith('#'):
            # Удаляем комментарии в конце строки
            comment_pos = -1
            in_string = False
            quote_char = None
            for i, char in enumerate(line):
                if char in ('"', "'"):
                    if not in_string:
                        in_string = True
                        quote_char = char
                    elif char == quote_char:
                        in_string = False
                        quote_char = None
                elif char == '#' and not in_string:
                    comment_pos = i
                    break
            if comment_pos != -1:
                line = line[:comment_pos]
            filtered_lines.append(line)
    req_str = ''.join(filtered_lines)

    # Используем ast.literal_eval для безопасного парсинга списка
    import ast
    list_str = f"[{req_str}]"
    try:
        # Убираем лишние запятые в конце
        list_str = list_str.rstrip(',')
        deps_list = ast.literal_eval(list_str)
        if isinstance(deps_list, list):
            deps = deps_list
        else:
            deps = []
    except (ValueError, SyntaxError):
        # Если не удалось распарсить, возвращаем пустой список
        deps = []

    # deps теперь список строк
    # Убираем кавычки и пробелы
    final_deps = []
    for dep in deps:
        dep = dep.strip().strip('"\'')
        if dep:
            # Извлекаем только имя пакета, убирая спецификаторы версий
            # package>=1.0 -> package
            package_name = re.split(r'[<>=!~]', dep)[0].strip()
            if package_name:
                final_deps.append(package_name)

    return final_deps


def extract_dependencies_from_pyproject_toml(content):
    """
    Извлекает зависимости из pyproject.toml (в разделе [project] или [tool.setuptools]).
    """
    # Очень упрощённый парсер TOML, не используя сторонние библиотеки.
    # Ищем [project] -> dependencies
    lines = content.splitlines()
    in_project = False
    in_dependencies = False
    deps = []
    bracket_count = 0
    dep_content = ""

    for line in lines:
        if line.strip().startswith("[project]"):
            in_project = True
            continue
        if in_project and line.strip().startswith("dependencies"):
            in_dependencies = True
            bracket_count = 0
            dep_content = ""
            continue
        if in_dependencies:
            if line.strip().startswith("["):
                # Началась новая секция
                break
            dep_content += line + "\n"
            bracket_count += line.count("[")
            bracket_count -= line.count("]")
            if bracket_count == 0 and "]" in line:
                break

    if in_dependencies and dep_content:
        # Извлекаем зависимости из строки
        dep_lines = dep_content.strip().strip("[]").split("\n")
        for dep_line in dep_lines:
            dep_line = dep_line.strip().strip(',').strip('"\'')
            if dep_line:
                deps.append(dep_line)
    return deps


def extract_dependencies_from_requirements_txt(content):
    """
    Извлекает зависимости из requirements.txt.
    """
    lines = content.splitlines()
    deps = []
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and not line.startswith("-"):
            # Убираем комментарии после #
            dep = line.split("#")[0].strip()
            if dep:
                deps.append(dep)
    return deps


def get_dependencies_from_repo_url(repo_url, package_version):
    """
    Скачивает исходный код пакета и извлекает зависимости.
    """
    # Пример: https://github.com/user/repo/archive/v1.0.0.zip -> https://github.com/user/repo/archive/refs/tags/v1.0.0.zip
    # Нужно подставить версию в URL.
    # Упрощённый способ: предположим, что URL указывает на репозиторий, и версия - это тег.
    # Например, для GitHub: https://github.com/user/repo/archive/refs/tags/v1.0.0.zip
    parsed_url = urlparse(repo_url)
    path_parts = parsed_url.path.strip('/').split('/')
    if len(path_parts) < 2:
        raise ValueError("Invalid repository URL format")

    user = path_parts[0]
    repo = path_parts[1]

    # Составляем URL для скачивания архива
    # Попробуем разные форматы тегов
    tag_formats = [
        f"v{package_version}",
        package_version,
        f"release-{package_version}",
        f"Release-{package_version}"
    ]
    zip_url = None
    for tag in tag_formats:
        test_url = f"https://github.com/{user}/{repo}/archive/refs/tags/{tag}.zip"
        try:
            req = Request(test_url)
            req.get_method = lambda: 'HEAD'  # Отправляем HEAD-запрос
            response = urlopen(req)
            if response.getcode() == 200:
                zip_url = test_url
                break
        except URLError:
            continue

    if not zip_url:
        # Попробуем формат без refs/tags/
        for tag in tag_formats:
            test_url = f"https://github.com/{user}/{repo}/archive/{tag}.zip"
            try:
                req = Request(test_url)
                req.get_method = lambda: 'HEAD'
                response = urlopen(req)
                if response.getcode() == 200:
                    zip_url = test_url
                    break
            except URLError:
                continue

    if not zip_url:
        raise ValueError(f"Could not find archive URL for version {package_version} at {repo_url}")

    # Теперь скачиваем архив
    try:
        response = urlopen(zip_url)
        if response.getcode() != 200:
            raise ValueError(f"Failed to download archive from {zip_url}")
    except URLError as e:
        raise ValueError(f"Failed to download archive from {zip_url}: {e}")

    # Создаём временный файл
    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as temp_zip:
        temp_zip.write(response.read())
        temp_zip_path = temp_zip.name

    try:
        # Распаковываем
        with tempfile.TemporaryDirectory() as temp_dir:
            with zipfile.ZipFile(temp_zip_path, 'r') as zip_ref:
                zip_ref.extractall(temp_dir)

            # Находим директорию с исходниками (обычно это repo-name-version)
            extracted_dir = os.path.join(temp_dir, os.listdir(temp_dir)[0])

            # Ищем файлы зависимостей
            setup_py_path = os.path.join(extracted_dir, "setup.py")
            pyproject_toml_path = os.path.join(extracted_dir, "pyproject.toml")
            requirements_txt_path = os.path.join(extracted_dir, "requirements.txt")

            deps = []
            if os.path.exists(setup_py_path):
                with open(setup_py_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                deps = extract_dependencies_from_setup_py(content)
            elif os.path.exists(pyproject_toml_path):
                with open(pyproject_toml_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                deps = extract_dependencies_from_pyproject_toml(content)
            elif os.path.exists(requirements_txt_path):
                with open(requirements_txt_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                deps = extract_dependencies_from_requirements_txt(content)

            return deps

    finally:
        os.unlink(temp_zip_path)


def build_dependency_graph_bfs(start_package, config):
    """
    Строит граф зависимостей с учетом max_depth и циклов.
    Использует BFS (итеративно).
    """
    max_depth = config['max_depth']
    test_mode = config['test_repo_mode']
    graph_data = None
    get_deps_func = None

    if test_mode:
        graph_data = load_test_graph(config['test_repo_path'])
        get_deps_func = lambda pkg: get_dependencies_from_test_graph(graph_data, pkg)
    else:
        repo_url = config['repository_url']
        package_version = config['package_version']
        # ВАЖНО: Эта функция работает ТОЛЬКО для start_package в реальном режиме
        get_deps_func = lambda pkg: get_dependencies_from_repo_url(repo_url, package_version) if pkg == start_package else []

    graph = {}
    visited = set()
    # Очередь для BFS: (package, depth)
    queue = deque([(start_package, 0)])

    while queue:
        current, depth = queue.popleft()

        if depth > max_depth:
            continue

        if current in visited:
            continue

        visited.add(current)

        # Получаем зависимости текущего пакета
        try:
            # ВАЖНО: в тестовом режиме мы можем получить зависимости для любого пакета
            # В реальном режиме - только для start_package
            if test_mode:
                deps = get_deps_func(current)
            else:
                if depth == 0:
                    deps = get_deps_func(current)
                else:
                    deps = []
        except Exception as e:
            print(f"Error getting dependencies for {current}: {e}", file=sys.stderr)
            deps = []

        # Добавляем зависимости в граф
        # Теперь мы добавляем узел в граф, даже если depth > 0, если deps != []
        graph[current] = deps

        # Добавляем зависимости в очередь для следующего уровня (если не превышена глубина)
        if depth + 1 <= max_depth:
            for dep in deps:
                if dep not in visited:
                    queue.append((dep, depth + 1))

    return graph


def topological_sort(graph):
    """
    Выполняет топологическую сортировку графа зависимостей.
    graph: dict {pkg: [список пакетов, от которых pkg зависит]}
    """
    in_degree = {}
    all_nodes = set()

    # Собираем все узлы
    for pkg, deps in graph.items():
        all_nodes.add(pkg)
        for dep in deps:
            all_nodes.add(dep)

    # Инициализируем in_degree: сколько пакетов pkg зависит от других
    for node in all_nodes:
        in_degree[node] = len(graph.get(node, []))

    # Начинаем с узлов, не зависящих ни от кого (их in_degree = 0)
    queue = [node for node in all_nodes if in_degree[node] == 0]
    result = []

    while queue:
        current = queue.pop(0)
        result.append(current)

        # Уменьшаем in_degree узлов, от которых зависит current
        # Это означает: ищем pkg, где current в deps
        for pkg, deps in graph.items():
            if current in deps:
                in_degree[pkg] -= 1
                if in_degree[pkg] == 0:
                    queue.append(pkg)

    # Проверка на цикл
    if len(result) != len(all_nodes):
        print("[WARNING] Cycle detected in dependency graph, topological sort may be incomplete.", file=sys.stderr)

    return result


def graph_to_plantuml(graph):
    """
    Преобразует граф зависимостей в текст PlantUML.
    """
    lines = ["@startuml"]
    for pkg, deps in graph.items():
        for dep in deps:
            # Простая направленная стрелка: зависимость -> пакет
            # PlantUML: [зависимость] --> [пакет]
            lines.append(f'  "{dep}" --> "{pkg}"')
    lines.append("@enduml")
    return "\n".join(lines)


def save_png_from_plantuml(plantuml_content, output_path):
    """
    Сохраняет изображение PNG из PlantUML-описания.
    Требуется установленный Java и JAR-файл PlantUML.
    """
    plantuml_jar_path = os.environ.get("PLANTUML_JAR_PATH", "plantuml.jar")
    if not os.path.exists(plantuml_jar_path):
        print(f"[ERROR] PlantUML JAR file not found at {plantuml_jar_path}. Please install PlantUML or set PLANTUML_JAR_PATH.", file=sys.stderr)
        return

    with tempfile.NamedTemporaryFile(mode='w', suffix='.puml', delete=False, encoding='utf-8') as f:
        f.write(plantuml_content)
        puml_file = f.name

    try:
        # УБРАНЫ subprocess.DEVNULL, чтобы видеть ошибки
        result = subprocess.run([
            "java", "-jar", plantuml_jar_path, "-tpng", puml_file
        ], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if result.returncode != 0:
            print(f"[ERROR] PlantUML generation failed with return code {result.returncode}", file=sys.stderr)
            print(f"STDOUT: {result.stdout}", file=sys.stderr)
            print(f"STDERR: {result.stderr}", file=sys.stderr)
            return

        # PlantUML создает файл рядом с .puml
        generated_png = puml_file.replace('.puml', '.png')
        print(f"[DEBUG] Looking for generated PNG at: {generated_png}")  # <-- ДОБАВЛЕНО
        print(f"[DEBUG] Does it exist? {os.path.exists(generated_png)}")  # <-- ДОБАВЛЕНО
        print(f"[DEBUG] Target output path: {output_path}")  # <-- ДОБАВЛЕНО

        if os.path.exists(generated_png):
            print(f"[DEBUG] Attempting to move {generated_png} to {output_path}")  # <-- ДОБАВЛЕНО
            try:
                os.rename(generated_png, output_path)
                print(f"✅ PNG saved to {output_path}")
            except OSError as e:
                print(f"[ERROR] Could not move PNG file: {e}", file=sys.stderr)
        else:
            print(f"[ERROR] PNG file was not generated by PlantUML from {puml_file}", file=sys.stderr)

    except FileNotFoundError:
        print("[ERROR] Java is not installed or not in PATH.", file=sys.stderr)
    finally:
        if os.path.exists(puml_file):
            os.unlink(puml_file)
        # УДАЛЯТЬ generated_png НЕ НУЖНО, ЕСЛИ ОН БЫЛ ПЕРЕМЕЩЁН
        # if os.path.exists(generated_png):
        #     os.unlink(generated_png) # <-- ЗАКОММЕНТИРОВАНО


def print_ascii_tree(graph, start_package):
    """
    Выводит зависимости в виде ASCII-дерева.
    """
    def _print_tree(pkg, prefix="", visited=None, depth=0, max_depth=5):
        if visited is None:
            visited = set()
        if depth > max_depth:
            return
        if pkg in visited:
            print(f"{prefix}[circular -> {pkg}]")
            return
        visited.add(pkg)
        deps = graph.get(pkg, [])
        for i, dep in enumerate(deps):
            is_last = i == len(deps) - 1
            print(f"{prefix}{'└── ' if is_last else '├── '}{dep}")
            next_prefix = prefix + ("    " if is_last else "│   ")
            _print_tree(dep, next_prefix, visited.copy(), depth + 1, max_depth)

    print(f"Dependencies for {start_package}:")
    print(start_package)
    _print_tree(start_package)


def main():
    parser = argparse.ArgumentParser(description="Dependency Graph Visualizer")
    parser.add_argument('--package-name', type=str, required=True, help='Name of the package to analyze')
    parser.add_argument('--repository-url', type=str, required=True, help='URL to repository or path to test repo')
    parser.add_argument('--test-repo-mode', action='store_true', help='Enable test repository mode')
    parser.add_argument('--test-repo-path', type=str, required=False, help='Path to test repository graph file (required if test-repo-mode is True)')
    parser.add_argument('--package-version', type=str, required=True, help='Version of the package')
    parser.add_argument('--output-image', type=str, required=True, help='Name of the output image file')
    parser.add_argument('--ascii-tree-mode', action='store_true', help='Enable ASCII tree output mode')
    parser.add_argument('--max-depth', type=int, required=True, help='Maximum depth for dependency analysis')
    parser.add_argument('--show-load-order', action='store_true', help='Show the load order of dependencies (topological sort)')
    parser.add_argument('--visualize', action='store_true', help='Generate PlantUML diagram and save as PNG')

    args = parser.parse_args()

    try:
        validate_args(args)

        print("Configuration loaded from command line:")
        print(f"  package_name: {args.package_name}")
        print(f"  repository_url: {args.repository_url}")
        print(f"  test_repo_mode: {args.test_repo_mode}")
        if args.test_repo_mode:
            print(f"  test_repo_path: {args.test_repo_path}")
        print(f"  package_version: {args.package_version}")
        print(f"  output_image: {args.output_image}")
        print(f"  ascii_tree_mode: {args.ascii_tree_mode}")
        print(f"  max_depth: {args.max_depth}")
        print(f"  show_load_order: {args.show_load_order}")
        print(f"  visualize: {args.visualize}")

        # --- НОВОЕ: Этап 3 ---
        print("\n[STAGE 3] Building dependency graph using BFS...")

        config_dict = {
            'max_depth': args.max_depth,
            'test_repo_mode': args.test_repo_mode,
            'test_repo_path': args.test_repo_path,
            'repository_url': args.repository_url,
            'package_version': args.package_version
        }

        graph = build_dependency_graph_bfs(args.package_name, config_dict)

        print("\nDependency graph built:")
        print("{")
        items = list(graph.items())
        for i, (pkg, deps) in enumerate(items):
            comma = "," if i < len(items) - 1 else ""
            print(f'  "{pkg}": {deps}{comma}')
        print("}")

        # --- НОВОЕ: Этап 4 ---
        if args.show_load_order:
            print("\n[STAGE 4] Calculating load order (topological sort)...")
            load_order = topological_sort(graph)
            print("\nLoad order:")
            for pkg in load_order:
                print(f"  - {pkg}")

        # --- НОВОЕ: Этап 5 ---
        if args.ascii_tree_mode:
            print("\n[STAGE 5] Printing ASCII tree...")
            print_ascii_tree(graph, args.package_name)

        if args.visualize:
            print("\n[STAGE 5] Generating PlantUML diagram...")
            plantuml_code = graph_to_plantuml(graph)
            print("PlantUML representation:")
            print(plantuml_code)
            print("\nSaving PNG...")
            save_png_from_plantuml(plantuml_code, args.output_image)

    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()