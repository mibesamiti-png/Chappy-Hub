from app.storage.atomic import guarded_text
import json
from pathlib import Path


DEFAULT_CHATS = [
    {
        "name": "チャッピー活用研究所",
        "url": "https://chatgpt.com/",
        "category": "固定",
        "favorite": False,
    },
]


class ChatManager:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        self.folders_path = self.path.with_name(
            "chat_folders.json"
        )
        if not self.folders_path.exists():
            guarded_text(self.folders_path, 
                "[]",
                encoding="utf-8",
            )
        if not self.path.exists():
            self.save(
                DEFAULT_CHATS
            )

    def all(self):
        try:
            data = json.loads(
                self.path.read_text(
                    encoding="utf-8"
                )
            )
            if not isinstance(
                data,
                list,
            ):
                return []

            changed = False
            for item in data:
                if "category" not in item:
                    item["category"] = "固定"
                    changed = True
                if "favorite" not in item:
                    item["favorite"] = False
                    changed = True

            if changed:
                self.save(
                    data
                )

            return data
        except Exception:
            return []

    def save(
        self,
        items,
    ):
        guarded_text(self.path, 
            json.dumps(
                items,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def add(
        self,
        name,
        url,
        category="固定",
        favorite=False,
    ):
        items = self.all()
        items.append({
            "name": name,
            "url": url,
            "category": (
                category
                or "固定"
            ),
            "favorite": bool(
                favorite
            ),
        })
        self.save(
            items
        )

    def update(
        self,
        index,
        item,
    ):
        items = self.all()
        if 0 <= index < len(
            items
        ):
            merged = dict(
                items[index]
            )
            merged.update(
                item
            )
            merged.setdefault(
                "category",
                "固定",
            )
            merged.setdefault(
                "favorite",
                False,
            )
            items[index] = merged
            self.save(
                items
            )

    def delete(
        self,
        index,
    ):
        items = self.all()
        if 0 <= index < len(
            items
        ):
            del items[index]
            self.save(
                items
            )

    def folders(self):
        try:
            data = json.loads(
                self.folders_path.read_text(
                    encoding="utf-8"
                )
            )
            if not isinstance(data, list):
                data = []
        except Exception:
            data = []

        # Categories already used by chats are also folders.
        for item in self.all():
            category = (
                item.get("category", "固定")
                or "固定"
            )
            if category not in data:
                data.append(category)

        if "固定" not in data:
            data.insert(0, "固定")

        return data

    def save_folders(self, folders):
        clean = []
        for folder in folders:
            folder = (folder or "").strip()
            if folder and folder not in clean:
                clean.append(folder)

        guarded_text(self.folders_path, 
            json.dumps(
                clean,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def add_folder(self, name):
        name = (name or "").strip()
        if not name:
            return False

        folders = self.folders()
        if name in folders:
            return False

        folders.append(name)
        self.save_folders(folders)
        return True

    def move_to_folder(self, index, folder):
        items = self.all()
        if not (0 <= index < len(items)):
            return False

        folder = (folder or "").strip() or "固定"
        items[index]["category"] = folder
        self.save(items)

        folders = self.folders()
        if folder not in folders:
            folders.append(folder)
            self.save_folders(folders)
        return True
