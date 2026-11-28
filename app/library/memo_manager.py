from app.storage.atomic import guarded_text
import json
from datetime import datetime
from pathlib import Path
import uuid


DEFAULT_CATEGORIES = [
    "未整理BOX",
    "アイデア",
    "TODO",
    "あとで調べる",
    "重要",
    "人",
    "プロジェクト",
]


class MemoManager:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.save([])

    def all(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) and all(isinstance(x, dict) for x in data) else []
        except Exception:
            return []

    def save(self, items):
        guarded_text(self.path, 
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add(self, category, text):
        items = self.all()
        items.insert(0, {
            "id": str(uuid.uuid4()),
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "category": category,
            "text": text,
        })
        self.save(items)

    def delete_by_id(self, memo_id):
        items = [x for x in self.all() if x.get("id") != memo_id]
        self.save(items)

    def update_by_id(self, memo_id, category, text):
        items = self.all()
        for item in items:
            if item.get("id") == memo_id:
                item["category"] = category
                item["text"] = text
                item["updated_at"] = datetime.now().isoformat(timespec="seconds")
                break
        self.save(items)
