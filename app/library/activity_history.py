from app.storage.atomic import guarded_text
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4


class ActivityHistoryManager:
    def __init__(self, path: Path, max_items=1200):
        self.path = Path(path)
        self.max_items = max(100, int(max_items))
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if not self.path.exists():
            self.save([])

    @staticmethod
    def normalize_url(url):
        value = (url or "").strip().rstrip("/")
        value = value.split("?")[0].split("#")[0]
        return value

    @classmethod
    def project_key(cls, chat_url="", project_name=""):
        normalized = cls.normalize_url(chat_url)
        if normalized:
            return "url:" + normalized

        name = (project_name or "").strip().lower()
        if name:
            return "name:" + name

        return "unassigned"

    def all(self):
        try:
            data = json.loads(
                self.path.read_text(
                    encoding="utf-8"
                )
            )
            return data if isinstance(data, list) and all(isinstance(x, dict) for x in data) else []
        except Exception:
            return []

    def save(self, items):
        items = list(items)[-self.max_items:]
        guarded_text(self.path, 
            json.dumps(
                items,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def append(
        self,
        *,
        event_type,
        title,
        status="",
        detail="",
        project_name="",
        chat_url="",
        path="",
        metadata=None,
    ):
        items = self.all()

        entry = {
            "id": uuid4().hex,
            "timestamp": datetime.now().isoformat(
                timespec="seconds"
            ),
            "type": event_type,
            "title": title,
            "status": status,
            "detail": detail,
            "project_name": project_name,
            "chat_url": chat_url,
            "project_key": self.project_key(
                chat_url,
                project_name,
            ),
            "path": path,
            "metadata": metadata or {},
        }

        items.append(entry)
        self.save(items)
        return entry["id"]

    def update(self, event_id, **changes):
        items = self.all()

        for item in items:
            if item.get("id") == event_id:
                item.update(changes)
                item["updated_at"] = (
                    datetime.now().isoformat(
                        timespec="seconds"
                    )
                )
                self.save(items)
                return True

        return False

    def recent_for_project(
        self,
        project,
        limit=100,
    ):
        project = project or {}

        urls = []
        primary = project.get("chat_url", "")
        if primary:
            urls.append(
                self.normalize_url(primary)
            )

        for url in project.get(
            "chat_urls",
            [],
        ):
            normalized = self.normalize_url(url)
            if normalized and normalized not in urls:
                urls.append(normalized)

        name = (
            project.get("name", "")
            or ""
        ).strip().lower()

        results = []
        for item in reversed(self.all()):
            item_url = self.normalize_url(
                item.get("chat_url", "")
            )
            item_name = (
                item.get(
                    "project_name",
                    "",
                )
                or ""
            ).strip().lower()

            if (
                (item_url and item_url in urls)
                or (name and item_name == name)
            ):
                results.append(item)

            if len(results) >= limit:
                break

        return results
