"""Explicit local connection probe. Install Codex using official instructions."""
import argparse
import json
import pathlib
import shutil
import sys

from app.codex_probe import CodexProbe, ProbeError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", help="Path to the installed official Codex executable")
    args = parser.parse_args()
    found = args.codex or shutil.which("codex")
    if not found:
        print("Codex executable not found. Install the official CLI first.")
        return 1
    path = pathlib.Path(found).resolve()
    # Do not execute a shell or an npm .cmd wrapper.
    if not path.is_file() or path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        print("Specify the official native Codex executable with --codex.")
        return 1
    try:
        with CodexProbe([str(path), "app-server", "--listen", "stdio://"]) as client:
            client.initialize()
            print(json.dumps(client.summary(), indent=2))
    except (OSError, ProbeError):
        print("Connection probe failed; no inference was started.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
