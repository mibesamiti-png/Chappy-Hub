"""Atomic JSON writes; never overwrite unreadable existing library data."""
import json
import os
import tempfile
from pathlib import Path


def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def atomic_text(path, text, encoding='utf-8'):
    atomic_bytes(path, text.encode(encoding))


def validate_library_json(path, raw):
    value = json.loads(raw.decode('utf-8'))
    if path.name in {'settings.json', 'download_folders.json', 'manual_queue.json'}:
        valid = isinstance(value, dict)
    elif path.name == 'chat_folders.json':
        valid = isinstance(value, list) and all(isinstance(x, str) for x in value)
    else:
        valid = isinstance(value, list) and all(isinstance(x, dict) for x in value)
    if not valid:
        raise ValueError(f'不正なデータ形式: {path.name}')
    return value


def guarded_text(path, text, encoding='utf-8'):
    path = Path(path)
    data = text.encode(encoding)
    validate_library_json(path, data)
    if path.exists():
        try:
            validate_library_json(path, path.read_bytes())
        except Exception as exc:
            raise ValueError(f'{path.name} の既存データを保護しました。バックアップから復元してください。') from exc
    atomic_bytes(path, data)
