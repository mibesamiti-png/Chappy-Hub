"""Read-only update status, usable from an isolated GUI subprocess."""
import json
from pathlib import Path
from hub_update import current, get_manifest, plan, version

ROOT = Path(__file__).resolve().parents[1]

def check(root, fetch=get_manifest):
    root = Path(root).resolve()
    installed = current(root)
    manifest = fetch()
    if manifest is None:
        return {"installed": installed, "available": False, "published": None, "files": 0}
    published = manifest["version"]
    available = version(published) > version(installed)
    return {"installed": installed, "available": available, "published": published,
            "files": len(plan(root, manifest)) if available else 0}

if __name__ == "__main__":
    try:
        print(json.dumps(check(ROOT), ensure_ascii=True), flush=True)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), flush=True)
        raise SystemExit(1)
