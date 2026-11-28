from app.storage.atomic import guarded_text
import json
from pathlib import Path


DEFAULT_PRESETS = [
    {
        "name": "続けて",
        "prompt": "続けてー！",
    },
    {
        "name": "開発",
        "prompt": (
            "そのまま開発を続けて。現在の最新版を起点に、"
            "問題点を確認しながら次の工程へ進めて。"
        ),
    },
    {
        "name": "深掘り",
        "prompt": "今の内容を踏まえて、さらに一段深く考えて。",
    },
    {
        "name": "デバッグ",
        "prompt": "現在の問題点を整理し、原因を切り分けて修正案を進めて。",
    },
]


class PresetManager:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._save(DEFAULT_PRESETS)

    def all(self):
        return self._load()

    def get(self, name: str):
        for item in self._load():
            if item.get("name") == name:
                return item
        return None

    def upsert(self, name: str, prompt: str):
        items = self._load()
        for item in items:
            if item.get("name") == name:
                item["prompt"] = prompt
                self._save(items)
                return
        items.append({"name": name, "prompt": prompt})
        self._save(items)

    def delete(self, name: str):
        items = [x for x in self._load() if x.get("name") != name]
        self._save(items)

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) and all(isinstance(x, dict) for x in data) else list(DEFAULT_PRESETS)
        except Exception:
            return list(DEFAULT_PRESETS)

    def _save(self, items):
        guarded_text(self.path, 
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
