"""Small, opt-in updater for source-only Chappy Hub releases.
No browser interaction, external dependencies, or changes to user data.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import urlopen

BASE = "https://raw.githubusercontent.com/mibesamiti-png/Chappy-Hub/"
MANIFEST = BASE + "recovered-update-channel/recovered-update-manifest.json"
VERSION_FILE = "hub_version.txt"
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024
ROOT = Path(__file__).resolve().parent


def read_url(url, limit=MAX_FILE):
    with urlopen(url, timeout=5) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeds size limit")
    return data


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", value):
        raise ValueError("Invalid version")
    return tuple(map(int, value.split(".")))


def allowed(path):
    return isinstance(path, str) and (path == "main.py" or bool(
        re.fullmatch(r"app/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py", path)))


def validate_manifest(m):
    if not isinstance(m, dict):
        raise ValueError("Invalid manifest")
    version(m.get("version"))
    if not isinstance(m.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", m["commit"]):
        raise ValueError("Invalid commit")
    entries = m.get("files")
    if not isinstance(entries, dict) or not entries or len(entries) > 100:
        raise ValueError("Invalid file list")
    seen = set()
    for path, digest in entries.items():
        if not allowed(path) or path.lower() in seen:
            raise ValueError("Disallowed or duplicate update path")
        seen.add(path.lower())
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid file hash")
    return m


def target(root, path):
    if not allowed(path) and path != VERSION_FILE:
        raise ValueError("Disallowed target")
    p = root.joinpath(*PurePosixPath(path).parts)
    if p.resolve() != p or not p.parent.is_dir():
        raise ValueError("Unsafe or missing target directory")
    if p.exists() and not p.is_file():
        raise ValueError("Target is not a file")
    return p


def sha(data):
    return hashlib.sha256(data).hexdigest()


def current(root):
    p = target(root, VERSION_FILE)
    return p.read_text(encoding="utf-8").strip() if p.exists() else "0.11.0"


def get_manifest():
    try:
        data = read_url(MANIFEST + '?check=' + str(time.time_ns()), 128 * 1024)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return validate_manifest(json.loads(data))


def plan(root, manifest):
    root = root.resolve()
    validate_manifest(manifest)
    if version(manifest["version"]) <= version(current(root)):
        return []
    changes = []
    for path, digest in manifest["files"].items():
        p = target(root, path)
        if not p.exists() or sha(p.read_bytes()) != digest:
            changes.append(path)
    return changes


def stage(root, manifest, fetch=read_url):
    """Read and validate all changed files before any installed file is touched."""
    root = root.resolve()
    changes = plan(root, manifest)
    if version(manifest["version"]) <= version(current(root)):
        return {}
    payload = {}
    total = 0
    for path in changes:
        data = fetch(BASE + manifest["commit"] + "/" + path, MAX_FILE)
        total += len(data)
        if len(data) > MAX_FILE or total > MAX_TOTAL or sha(data) != manifest["files"][path]:
            raise ValueError("Update integrity or size check failed: " + path)
        compile(data, path, "exec")
        payload[path] = data
    payload[VERSION_FILE] = (manifest["version"] + "\n").encode()
    return payload


def preflight(root, temp=None):
    """Conservative installation guidance; does not delete files."""
    paths = [Path(root), Path(temp or tempfile.gettempdir())]
    return [(str(p), shutil.disk_usage(p).free) for p in paths]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "disk", "stage"])
    args = parser.parse_args()
    if args.action == "disk":
        for path, free in preflight(ROOT):
            print(f"{path}: {free // (1024 * 1024)} MiB free")
            if free < 2 * 1024**3:
                print("WARNING: less than 2 GiB free; initial Qt installation may fail.")
        return 0
    try:
        m = get_manifest()
        if m is None:
            print("No published update manifest.")
            return 0
        changed = plan(ROOT, m)
        print("Installed:", current(ROOT), "Published:", m["version"])
        print("Changed source files:", len(changed))
        if args.action == "stage":
            payload = stage(ROOT, m)
            print("Verified files:", len(payload), "(no files installed)")
        return 0
    except Exception as exc:
        print("Update check failed:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
