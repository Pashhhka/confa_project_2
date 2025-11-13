import subprocess
import tempfile
import os

def test_plantuml():
    plantuml_jar_path = "plantuml.jar"  # Убедись, что путь правильный
    if not os.path.exists(plantuml_jar_path):
        print(f"[ERROR] PlantUML JAR file not found at {plantuml_jar_path}.")
        return

    plantuml_content = """
@startuml
A -> B
B -> C
@enduml
"""

    with tempfile.NamedTemporaryFile(mode='w', suffix='.puml', delete=False, encoding='utf-8') as f:
        f.write(plantuml_content)
        puml_file = f.name

    try:
        print(f"Executing: java -jar {plantuml_jar_path} -tpng {puml_file}")
        result = subprocess.run([
            "java", "-jar", plantuml_jar_path, "-tpng", puml_file
        ], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        print(f"Return code: {result.returncode}")
        if result.stdout:
            print(f"STDOUT:\n{result.stdout.decode()}")
        if result.stderr:
            print(f"STDERR:\n{result.stderr.decode()}")

        # Проверь, создан ли PNG
        generated_png = puml_file.replace('.puml', '.png')
        if os.path.exists(generated_png):
            print(f"✅ PNG file was generated: {generated_png}")
        else:
            print(f"❌ PNG file was NOT generated from {puml_file}")

    except FileNotFoundError:
        print("[ERROR] Java is not installed or not in PATH.")
    finally:
        if os.path.exists(puml_file):
            os.unlink(puml_file)

if __name__ == "__main__":
    test_plantuml()