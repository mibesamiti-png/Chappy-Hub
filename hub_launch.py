"""Exclusive launch and explicitly approved source update entry point."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import runpy
import sys

from hub_update import current, get_manifest, plan, stage, version
from hub_update_transaction import apply_verified, recover

ROOT = Path(__file__).resolve().parent
LOCK_FILE = ".hub-update.lock"
_launch_active = False


class BusyError(RuntimeError):
    pass


@contextmanager
def exclusive(root):
    root = Path(root).resolve()
    path = root / LOCK_FILE
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe lock path")
    # Never delete this file: the operating system owns the lock, not its name.
    with path.open("a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BusyError("Chappy Hub is already running or updating.") from exc
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise BusyError("Chappy Hub is already running or updating.") from exc
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def launch_active():
    return _launch_active


def run_app(root):
    global _launch_active
    root = Path(root).resolve()
    with exclusive(root):
        if recover(root):
            print("Interrupted update recovered.", flush=True)
        _launch_active = True
        try:
            runpy.run_path(str(root / "main.py"), run_name="__main__")
        finally:
            _launch_active = False
    return 0


def check_or_update(root, update=False, confirm=input):
    root = Path(root).resolve()
    with exclusive(root):
        if recover(root):
            print("Interrupted update recovered.", flush=True)
        manifest = get_manifest()
        if manifest is None:
            print("No published update available.")
            return False
        installed = current(root)
        remote = manifest["version"]
        print("Installed:", installed, "Published:", remote)
        if version(remote) <= version(installed):
            print("Already up to date.")
            return False
        changed = plan(root, manifest)
        print("Changed Python files:", len(changed))
        if not update:
            print("Close Chappy Hub and run update.bat to install.")
            return False
        if confirm("Install this update? [y/N] ").strip().lower() != "y":
            print("Update cancelled.")
            return False
        payload = stage(root, manifest)
        if apply_verified(root, payload):
            print("Update installed:", current(root))
            return True
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["launch", "check", "update"])
    args = parser.parse_args(argv)
    try:
        if args.action == "launch":
            return run_app(ROOT)
        check_or_update(ROOT, update=args.action == "update")
        return 0
    except Exception as exc:
        print("Chappy Hub:", exc, file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    # Canonical module identity is shared with the direct main.py guard.
    import hub_launch
    raise SystemExit(hub_launch.main())
