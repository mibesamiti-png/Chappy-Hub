from app.storage.atomic import guarded_text
import json
from datetime import datetime
from pathlib import Path
import uuid


class PeopleManager:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.save([])

    def all(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []

            # Backward-compatible defaults
            changed = False
            for item in data:
                if "events" not in item or not isinstance(item.get("events"), list):
                    item["events"] = []
                    changed = True
                if "favorite" not in item:
                    item["favorite"] = False
                    changed = True

            if changed:
                self.save(data)

            return data
        except Exception:
            return []

    def save(self, items):
        guarded_text(self.path, 
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add(self, item):
        items = self.all()
        now = datetime.now().isoformat(timespec="seconds")
        item = dict(item)
        item.setdefault("id", str(uuid.uuid4()))
        item.setdefault("created_at", now)
        item["updated_at"] = now
        item.setdefault("favorite", False)
        item.setdefault("events", [])
        items.append(item)
        self.save(items)
        return item["id"]

    def update_by_id(self, person_id, new_item):
        items = self.all()
        now = datetime.now().isoformat(timespec="seconds")
        for idx, item in enumerate(items):
            if item.get("id") == person_id:
                merged = dict(item)
                merged.update(new_item)
                merged.setdefault("events", item.get("events", []))
                merged["updated_at"] = now
                items[idx] = merged
                self.save(items)
                return True
        return False

    def delete_by_id(self, person_id):
        items = [x for x in self.all() if x.get("id") != person_id]
        self.save(items)

    def toggle_favorite(self, person_id):
        items = self.all()
        for item in items:
            if item.get("id") == person_id:
                item["favorite"] = not bool(item.get("favorite"))
                item["updated_at"] = datetime.now().isoformat(timespec="seconds")
                self.save(items)
                return item["favorite"]
        return False

    def get(self, person_id):
        for item in self.all():
            if item.get("id") == person_id:
                return item
        return None

    def add_event(self, person_id, date_text, title, details, impression_change=""):
        items = self.all()
        now = datetime.now().isoformat(timespec="seconds")

        for item in items:
            if item.get("id") == person_id:
                item.setdefault("events", [])
                item["events"].insert(0, {
                    "id": str(uuid.uuid4()),
                    "date": date_text.strip(),
                    "title": title.strip(),
                    "details": details.strip(),
                    "impression_change": impression_change.strip(),
                    "created_at": now,
                })
                item["updated_at"] = now
                self.save(items)
                return True

        return False

    def update_event(self, person_id, event_id, event_data):
        items = self.all()
        for item in items:
            if item.get("id") != person_id:
                continue

            for event in item.setdefault("events", []):
                if event.get("id") == event_id:
                    created_at = event.get("created_at")
                    event.clear()
                    event.update(event_data)
                    event["id"] = event_id
                    if created_at:
                        event["created_at"] = created_at
                    event["updated_at"] = datetime.now().isoformat(timespec="seconds")
                    item["updated_at"] = datetime.now().isoformat(timespec="seconds")
                    self.save(items)
                    return True

        return False

    def delete_event(self, person_id, event_id):
        items = self.all()
        for item in items:
            if item.get("id") != person_id:
                continue

            before = len(item.setdefault("events", []))
            item["events"] = [
                x for x in item["events"]
                if x.get("id") != event_id
            ]

            if len(item["events"]) != before:
                item["updated_at"] = datetime.now().isoformat(timespec="seconds")
                self.save(items)
                return True

        return False
