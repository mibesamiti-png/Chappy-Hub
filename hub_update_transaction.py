"""Offline transaction core. Caller must hold an exclusive app/update lock.
Not wired to the production launcher until that lock is implemented.
"""
import base64
import json
import os
import shutil
import tempfile
from pathlib import Path

from hub_update import MAX_FILE, MAX_TOTAL, VERSION_FILE, allowed, target, version

JOURNAL = ".hub-update-pending.json"
LAST = ".hub-update-last.json"
MAX_JOURNAL = 2 * MAX_TOTAL + 65536


def atomic_write(path, data):
    fd, name = tempfile.mkstemp(prefix=".hub-tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def journal_path(root, name):
    path = root / name
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe journal path")
    return path


def validate_payload(root, payload):
    if not isinstance(payload, dict) or VERSION_FILE not in payload or len(payload) > 101:
        raise ValueError("Invalid transaction")
    seen = set()
    total = 0
    for path, data in payload.items():
        if not isinstance(path, str) or (not allowed(path) and path != VERSION_FILE):
            raise ValueError("Forbidden update path")
        if path.lower() in seen or not isinstance(data, bytes) or len(data) > MAX_FILE:
            raise ValueError("Invalid update file")
        seen.add(path.lower())
        target(root, path)
        total += len(data)
        if path == VERSION_FILE:
            version(data.decode("ascii").strip())
        else:
            compile(data, path, "exec")
    if total > MAX_TOTAL:
        raise ValueError("Update too large")


def snapshot(root, payload):
    entries = {}
    total = 0
    for path in payload:
        p = target(root, path)
        if p.exists():
            if p.stat().st_size > MAX_FILE:
                raise ValueError("Existing file exceeds backup limit")
            data = p.read_bytes()
            total += len(data)
            if total > MAX_TOTAL:
                raise ValueError("Backup too large")
            entries[path] = base64.b64encode(data).decode("ascii")
        else:
            entries[path] = None
    return json.dumps({"schema": 1, "before": entries}, sort_keys=True).encode("utf-8")


def read_snapshot(root, path):
    if path.stat().st_size > MAX_JOURNAL:
        raise ValueError("Journal too large")
    record = json.loads(path.read_bytes())
    if record.get("schema") != 1 or not isinstance(record.get("before"), dict):
        raise ValueError("Invalid journal")
    entries = record["before"]
    if VERSION_FILE not in entries or len(entries) > 101:
        raise ValueError("Invalid journal entries")
    decoded = {}
    seen = set()
    total = 0
    for key, encoded in entries.items():
        target(root, key)
        if key.lower() in seen:
            raise ValueError("Duplicate journal path")
        seen.add(key.lower())
        data = None if encoded is None else base64.b64decode(encoded, validate=True)
        if data is not None:
            total += len(data)
            if len(data) > MAX_FILE or total > MAX_TOTAL:
                raise ValueError("Journal backup too large")
        decoded[key] = data
    return decoded


def recover(root):
    """Repeatable recovery. Pending journal is retained if any restore fails."""
    root = Path(root).resolve()
    pending = journal_path(root, JOURNAL)
    if not pending.exists():
        return False
    before = read_snapshot(root, pending)
    for path, data in before.items():
        p = target(root, path)
        if data is None:
            p.unlink(missing_ok=True)
        else:
            atomic_write(p, data)
    pending.unlink()
    return True


def apply_verified(root, payload, writer=atomic_write):
    """Apply a staged payload; retain last backup; revert on ordinary errors.
    Must run only with exclusive access and the application closed.
    """
    root = Path(root).resolve()
    if not payload:
        return False
    pending = journal_path(root, JOURNAL)
    last = journal_path(root, LAST)
    if pending.exists():
        raise RuntimeError("Pending update must be recovered first")
    validate_payload(root, payload)
    journal = snapshot(root, payload)
    required = 2 * len(journal) + 2 * sum(map(len, payload.values())) + 1024 * 1024
    if shutil.disk_usage(root).free < required:
        raise OSError("Insufficient free space for update and recovery")
    atomic_write(pending, journal)
    try:
        for path, data in payload.items():
            if path != VERSION_FILE:
                writer(target(root, path), data)
        writer(target(root, VERSION_FILE), payload[VERSION_FILE])
        os.replace(pending, last)
    except Exception:
        recover(root)
        raise
    return True
