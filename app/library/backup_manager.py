from app.storage.atomic import atomic_bytes
import json
import shutil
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

        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as zf:
            for filename in DATA_FILES:
                src = self.data_dir / filename
                if src.exists() and src.is_file():
                    zf.write(src, f"data/{filename}")
                    manifest["files"].append(filename)

            zf.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2),
            )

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

        restored = []
        pending = []
        with zipfile.ZipFile(source, "r") as zf:
            for filename in DATA_FILES:
                archive_name = f"data/{filename}"
                if archive_name not in zf.namelist():
                    continue

                raw = zf.read(archive_name)

                # JSON破損チェック
                value = json.loads(raw.decode("utf-8"))
                expected = dict if filename in ("settings.json", "download_folders.json", "manual_queue.json") else list
                if not isinstance(value, expected):
                    raise ValueError(f"不正なJSON形式: {filename}")
                pending.append((filename, raw))

        for filename, raw in pending:
            atomic_bytes(self.data_dir / filename, raw)
            restored.append(filename)

        return {
            "manifest": manifest,
            "restored": restored,
        }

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
