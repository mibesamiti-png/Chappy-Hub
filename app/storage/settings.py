from app.storage.atomic import guarded_text
import json
from pathlib import Path

DEFAULT_SETTINGS = {
    "max_repeat": 3,
    "last_prompt": "続けてー！",
    "window_width": 1400,
    "window_height": 900,
    "panel_width": 360,
    "stable_seconds": 3.0,
    "cooldown_seconds": 2.0,
    "timeout_minutes": 30,
    "sequence_text": "",
}

class SettingsManager:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self):
        if not self.path.exists():
            return dict(DEFAULT_SETTINGS)
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            result = dict(DEFAULT_SETTINGS)
            if isinstance(loaded, dict):
                result.update(loaded)
            return result
        except Exception:
            return dict(DEFAULT_SETTINGS)

    def save(self, settings: dict):
        guarded_text(self.path, 
            json.dumps(settings, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
