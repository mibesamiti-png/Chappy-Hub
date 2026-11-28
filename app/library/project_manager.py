from app.storage.atomic import guarded_text
import json
from datetime import datetime
from pathlib import Path


VALID_STATUSES = ["Active", "Paused", "Done", "Idea"]
STATUS_LABELS = {
    "Active": "作業中",
    "Paused": "一時停止",
    "Done": "完了",
    "Idea": "アイデア",
}


class ProjectManager:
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

            changed = False
            for item in data:
                defaults = {
                    "status": "Active",
                    "next_action": "",
                    "favorite": False,
                    "tags": [],
                    "progress": 0,
                    "prompt_sequence": [],
                    "automation_mode": (
                        "sequence"
                        if item.get("prompt_sequence")
                        else "repeat"
                    ),
                    "repeat_count": 3,
                    "stable_seconds": 3.0,
                    "cooldown_seconds": 2.0,
                    "timeout_minutes": 30,
                    "auto_recover": True,
                    "max_retries": 3,
                    "retry_delay_seconds": 8.0,
                    "no_activity_seconds": 180,
                    "workspace_path": item.get("local_path", ""),
                    "chat_urls": (
                        [item.get("chat_url", "")]
                        if item.get("chat_url")
                        else []
                    ),
                }
                for key, value in defaults.items():
                    if key not in item:
                        item[key] = value
                        changed = True

                if not isinstance(item.get("tags"), list):
                    item["tags"] = []
                    changed = True

                if not isinstance(item.get("prompt_sequence"), list):
                    item["prompt_sequence"] = []
                    changed = True

                try:
                    progress = int(item.get("progress", 0))
                except Exception:
                    progress = 0
                progress = max(0, min(100, progress))
                if item.get("progress") != progress:
                    item["progress"] = progress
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
        item = self._normalize(item)
        item.setdefault(
            "created_at",
            datetime.now().isoformat(timespec="seconds"),
        )
        item["updated_at"] = datetime.now().isoformat(timespec="seconds")
        items.append(item)
        self.save(items)

    def update(self, index, item):
        items = self.all()
        if 0 <= index < len(items):
            old = items[index]
            merged = dict(old)
            merged.update(item)
            merged = self._normalize(merged)
            merged["updated_at"] = datetime.now().isoformat(timespec="seconds")
            items[index] = merged
            self.save(items)

    def delete(self, index):
        items = self.all()
        if 0 <= index < len(items):
            del items[index]
            self.save(items)

    def find_by_chat_url(self, url):
        """Return (index, project) matching any related ChatGPT URL."""
        def normalize(value):
            value = (value or "").strip().rstrip("/")
            value = value.split("?")[0].split("#")[0]
            return value

        needle = normalize(url)
        if not needle:
            return -1, None

        items = self.all()

        def project_urls(item):
            values = []

            primary = normalize(
                item.get(
                    "chat_url",
                    "",
                )
            )
            if primary:
                values.append(primary)

            for value in item.get(
                "chat_urls",
                [],
            ):
                value = normalize(value)
                if value and value not in values:
                    values.append(value)

            return values

        # Exact match first.
        for index, item in enumerate(items):
            if needle in project_urls(item):
                return index, item

        # Conservative path-prefix fallback.
        for index, item in enumerate(items):
            for candidate in project_urls(item):
                if (
                    needle.startswith(
                        candidate + "/"
                    )
                    or candidate.startswith(
                        needle + "/"
                    )
                ):
                    return index, item

        return -1, None

    def set_workspace_path(self, index, path):
        self.update(
            index,
            {
                "workspace_path": path,
                "local_path": path,
            },
        )

    @staticmethod
    def _normalize(item):
        result = dict(item)

        if result.get("status") not in VALID_STATUSES:
            result["status"] = "Active"

        result.setdefault("next_action", "")
        result.setdefault("favorite", False)
        result.setdefault("tags", [])
        result.setdefault("prompt_sequence", [])
        result.setdefault(
            "workspace_path",
            result.get("local_path", ""),
        )
        if not result.get("local_path") and result.get("workspace_path"):
            result["local_path"] = result["workspace_path"]

        raw_chat_urls = result.get(
            "chat_urls",
            [],
        )

        if not isinstance(
            raw_chat_urls,
            list,
        ):
            raw_chat_urls = []

        chat_urls = []

        primary_url = (
            result.get(
                "chat_url",
                "",
            )
            or ""
        ).strip()

        if primary_url:
            chat_urls.append(
                primary_url
            )

        for url in raw_chat_urls:
            if isinstance(url, dict):
                url = url.get(
                    "url",
                    "",
                )

            url = (
                str(url)
                if url is not None
                else ""
            ).strip()

            if (
                url
                and url not in chat_urls
            ):
                chat_urls.append(
                    url
                )

        result["chat_urls"] = chat_urls

        if chat_urls:
            result["chat_url"] = chat_urls[0]
        else:
            result["chat_url"] = ""

        raw_chat_titles = result.get(
            "chat_titles",
            {},
        )

        if not isinstance(
            raw_chat_titles,
            dict,
        ):
            raw_chat_titles = {}

        result["chat_titles"] = {
            str(url): str(title).strip()
            for url, title in raw_chat_titles.items()
            if (
                str(url).strip() in chat_urls
                and str(title).strip()
            )
        }

        mode = result.get(
            "automation_mode",
            "repeat",
        )
        if mode not in (
            "repeat",
            "sequence",
        ):
            mode = (
                "sequence"
                if result.get("prompt_sequence")
                else "repeat"
            )
        result["automation_mode"] = mode

        try:
            result["repeat_count"] = max(
                1,
                min(
                    50,
                    int(
                        result.get(
                            "repeat_count",
                            3,
                        )
                    ),
                ),
            )
        except Exception:
            result["repeat_count"] = 3

        try:
            result["stable_seconds"] = max(
                0.5,
                min(
                    30.0,
                    float(
                        result.get(
                            "stable_seconds",
                            3.0,
                        )
                    ),
                ),
            )
        except Exception:
            result["stable_seconds"] = 3.0

        try:
            result["cooldown_seconds"] = max(
                0.5,
                min(
                    30.0,
                    float(
                        result.get(
                            "cooldown_seconds",
                            2.0,
                        )
                    ),
                ),
            )
        except Exception:
            result["cooldown_seconds"] = 2.0

        try:
            result["timeout_minutes"] = max(
                1,
                min(
                    180,
                    int(
                        result.get(
                            "timeout_minutes",
                            30,
                        )
                    ),
                ),
            )
        except Exception:
            result["timeout_minutes"] = 30

        result["auto_recover"] = bool(
            result.get(
                "auto_recover",
                True,
            )
        )

        try:
            result["max_retries"] = max(
                0,
                min(
                    10,
                    int(
                        result.get(
                            "max_retries",
                            3,
                        )
                    ),
                ),
            )
        except Exception:
            result["max_retries"] = 3

        try:
            result["retry_delay_seconds"] = max(
                1.0,
                min(
                    120.0,
                    float(
                        result.get(
                            "retry_delay_seconds",
                            8.0,
                        )
                    ),
                ),
            )
        except Exception:
            result["retry_delay_seconds"] = 8.0

        try:
            result["no_activity_seconds"] = max(
                30,
                min(
                    1800,
                    int(
                        result.get(
                            "no_activity_seconds",
                            180,
                        )
                    ),
                ),
            )
        except Exception:
            result["no_activity_seconds"] = 180

        try:
            result["progress"] = max(
                0,
                min(100, int(result.get("progress", 0))),
            )
        except Exception:
            result["progress"] = 0

        if not isinstance(result.get("prompt_sequence"), list):
            result["prompt_sequence"] = []

        return result
