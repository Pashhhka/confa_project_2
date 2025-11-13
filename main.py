import argparse
import sys
import os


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

    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()