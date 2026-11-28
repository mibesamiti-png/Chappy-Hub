"""Build the initial source-only upgrade; never package runtime files."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse

ROOT = Path(__file__).resolve().parent
FILES = (
    "main.py",
    "run.bat",
    "hub_update.py",
    "hub_update_transaction.py",
    "hub_launch.py",
    "hub_version.txt",
    "update.bat",
    "app/main_window.py",
    "app/update_ui.py",
    "app/update_check.py",
    "BOOTSTRAP_README.md",
)

def build(root, output):
    root = Path(root).resolve()
    output = Path(output)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name in FILES:
            path = root / name
            if path.resolve() != path or not path.is_file():
                raise ValueError("Missing or unsafe source: " + name)
            archive.write(path, name)
    with ZipFile(output) as archive:
        if set(archive.namelist()) != set(FILES) or archive.testzip() is not None:
            raise ValueError("Invalid bootstrap archive")
    return output

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(build(ROOT, args.output))
