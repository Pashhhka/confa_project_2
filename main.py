import argparse
import sys
import os
import re
import tempfile
import zipfile
from urllib.parse import urlparse
from urllib.request import urlopen, Request
from urllib.error import URLError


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
        if not args.repository_url or not args.repository_url.strip():
            errors.append("repository_url (path to test repo) must be a non-empty string when test_repo_mode is True")

    # test_repo_mode
    if not isinstance(args.test_repo_mode, bool):
        # argparse уже гарантирует bool, но на всякий случай
        pass

    # package_version
    if not args.package_version or not args.package_version.strip():
        errors.append("package_version must be a non-empty string")

    # output_image
    if not args.output_image or not args.output_image.strip():
        errors.append("output_image must be a non-empty string")

    # ascii_tree_mode
    if not isinstance(args.ascii_tree_mode, bool):
        # argparse уже гарантирует bool, но на всякий случай
        pass

    # max_depth
    if args.max_depth < 0:
        errors.append("max_depth must be a non-negative integer")

    if errors:
        raise ValueError("Validation errors:\n" + "\n".join(errors))


def extract_dependencies_from_setup_py(content):
    """
    Извлекает зависимости из install_requires в setup.py.
    Улучшенная версия, умеет работать с переменными.
    """
    # Найдём, что передаётся в install_requires
    # Ищем install_requires = ...
    # Это может быть переменная или список
    install_requires_match = re.search(r'install_requires\s*=\s*([^\n,]+)', content)
    if not install_requires_match:
        return []

    value = install_requires_match.group(1).strip()

    # Если это переменная (например, install_requires=requires)
    if not value.startswith('['):
        # Найдём определение этой переменной
        var_name = value
        # Ищем: var_name = [ ... ]
        var_pattern = rf'{var_name}\s*=\s*\[(.*?)\]'
        var_match = re.search(var_pattern, content, re.DOTALL)
        if not var_match:
            return []
        req_str = var_match.group(1)
    else:
        # Это прямой список
        req_str = value.strip().strip('[]')

    # Разбиваем по запятым, убираем кавычки/апострофы
    deps = [d.strip().strip('"\'') for d in req_str.split(',')]
    # Убираем пустые строки
    deps = [d for d in deps if d]
    return deps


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


def main():
    parser = argparse.ArgumentParser(description="Dependency Graph Visualizer")
    parser.add_argument('--package-name', type=str, required=True, help='Name of the package to analyze')
    parser.add_argument('--repository-url', type=str, required=True, help='URL to repository or path to test repo')
    parser.add_argument('--test-repo-mode', action='store_true', help='Enable test repository mode')
    parser.add_argument('--package-version', type=str, required=True, help='Version of the package')
    parser.add_argument('--output-image', type=str, required=True, help='Name of the output image file')
    parser.add_argument('--ascii-tree-mode', action='store_true', help='Enable ASCII tree output mode')
    parser.add_argument('--max-depth', type=int, required=True, help='Maximum depth for dependency analysis')

    args = parser.parse_args()

    try:
        validate_args(args)

        print("Configuration loaded from command line:")
        print(f"  package_name: {args.package_name}")
        print(f"  repository_url: {args.repository_url}")
        print(f"  test_repo_mode: {args.test_repo_mode}")
        print(f"  package_version: {args.package_version}")
        print(f"  output_image: {args.output_image}")
        print(f"  ascii_tree_mode: {args.ascii_tree_mode}")
        print(f"  max_depth: {args.max_depth}")

        # --- НОВОЕ: Этап 2 ---
        print("\n[STAGE 2] Collecting direct dependencies...")

        if args.test_repo_mode:
            # В тестовом режиме возвращаем фиктивные зависимости
            print("Test mode enabled. Using mock dependencies.")
            dependencies = ["requests>=2.25.0", "click>=8.0.0"]
        else:
            dependencies = get_dependencies_from_repo_url(args.repository_url, args.package_version)

        print("Direct dependencies found:")
        for dep in dependencies:
            print(f"  - {dep}")

    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()