import json
import tempfile
import os
from app.storage.atomic import atomic_bytes, validate_library_json
import zipfile
from datetime import datetime
from pathlib import Path


DATA_FILES = [
    "settings.json",
    "presets.json",
    "chats.json",
    "projects.json",
    "memos.json",
    "people.json",
    "activity_history.json",
    "download_folders.json",
    "chat_folders.json",
    "manual_queue.json",
]


class BackupManager:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)

    def export_zip(self, destination: Path):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)

        manifest = {
            "format": "chappy_hub_backup",
            "version": 1,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "files": [],
        }

        fd, name = tempfile.mkstemp(prefix=".hub-backup-", suffix=".tmp", dir=destination.parent)
        os.close(fd)
        try:
            with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as zf:
                for filename in DATA_FILES:
                    src = self.data_dir / filename
                    if src.exists() and src.is_file():
                        zf.write(src, f"data/{filename}")
                        manifest["files"].append(filename)
    
                zf.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
    
            with open(name, "rb+") as stream:
                os.fsync(stream.fileno())
            os.replace(name, destination)
        finally:
            Path(name).unlink(missing_ok=True)

        return manifest

    def inspect_zip(self, source: Path):
        source = Path(source)
        with zipfile.ZipFile(source, "r") as zf:
            names = set(zf.namelist())
            if "manifest.json" not in names:
                raise ValueError("Chappy Hubのバックアップ形式ではありません。")

            manifest = json.loads(
                zf.read("manifest.json").decode("utf-8")
            )

            if manifest.get("format") != "chappy_hub_backup":
                raise ValueError("未対応のバックアップ形式です。")

            return manifest

    def import_zip(self, source: Path):
        source = Path(source)
        manifest = self.inspect_zip(source)

        pending = []
        with zipfile.ZipFile(source, "r") as zf:
            for filename in DATA_FILES:
                archive_name = f"data/{filename}"
                matches = [entry for entry in zf.infolist() if entry.filename == archive_name]
                if not matches:
                    continue
                if len(matches) != 1 or matches[0].file_size > 32 * 1024 * 1024:
                    raise ValueError(f"Invalid archive entry: {filename}")
                raw = zf.read(matches[0])
                destination = self.data_dir / filename
                validate_library_json(destination, raw)
                pending.append((destination, raw))
        # Snapshot every target before writing any. Only restore completed writes.
        before = {p: p.read_bytes() if p.exists() else None for p, _ in pending}
        restored = []
        try:
            for destination, raw in pending:
                atomic_bytes(destination, raw)
                restored.append(destination)
        except Exception as original:
            failures = []
            for p in reversed(restored):
                try:
                    if before[p] is None:
                        p.unlink(missing_ok=True)
                    else:
                        atomic_bytes(p, before[p])
                except Exception as exc:
                    failures.append(f"{p.name}: {exc}")
            if failures:
                raise RuntimeError("復元失敗・ロールバック不完全。復元前のバックアップを確認してください: " + "; ".join(failures)) from original
            raise
        return {"manifest": manifest, "restored": [p.name for p in restored]}

    def create_automatic_backup(self, backup_dir: Path):
        backup_dir = Path(backup_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        path = backup_dir / f"chappy_hub_auto_{timestamp}.zip"
        self.export_zip(path)
        return path

    @staticmethod
    def prune_backups(backup_dir: Path, keep=10):
        backup_dir = Path(backup_dir)
        files = sorted(
            backup_dir.glob("chappy_hub_auto_*.zip"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in files[keep:]:
            try:
                old.unlink()
            except OSError:
                pass
