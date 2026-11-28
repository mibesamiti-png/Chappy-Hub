from pathlib import Path
import tempfile

from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.search_index import build_search_results


def run():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)

        chats = ChatManager(
            td / "chats.json"
        )
        chats.save([])
        chats.add(
            "テスト会話",
            "https://chatgpt.com/c/test",
            "開発",
            True,
        )
        chat = chats.all()[0]
        assert chat["category"] == "開発"
        assert chat["favorite"] is True

        projects = ProjectManager(
            td / "projects.json"
        )
        projects.add({
            "name": "Chappy Hub",
            "status": "Active",
            "next_action": "Dashboard",
            "progress": 65,
            "prompt_sequence": [
                "問題点を整理して",
                "実装して",
                "テストして",
            ],
            "automation_mode": "sequence",
            "repeat_count": 6,
            "stable_seconds": 4.5,
            "cooldown_seconds": 2.5,
            "timeout_minutes": 45,
            "chat_url": "https://chatgpt.com/c/test",
            "local_path": "",
            "default_prompt": "続けて",
            "notes": "テスト",
            "tags": ["Python"],
            "favorite": True,
        })

        item = projects.all()[0]
        assert item["progress"] == 65
        assert len(item["prompt_sequence"]) == 3
        assert item["automation_mode"] == "sequence"
        assert item["repeat_count"] == 6
        assert item["stable_seconds"] == 4.5
        assert item["cooldown_seconds"] == 2.5
        assert item["timeout_minutes"] == 45

        projects.update(
            0,
            {
                "progress": 120,
                "repeat_count": 999,
                "timeout_minutes": 999,
            },
        )
        item = projects.all()[0]
        assert item["progress"] == 100
        assert item["repeat_count"] == 50
        assert item["timeout_minutes"] == 180

        results = build_search_results(
            "テストして",
            chats=chats.all(),
            projects=projects.all(),
            memos=[],
            people=[],
        )
        assert len(results) == 1
        assert results[0]["type"] == "project"

    print("Smoke test: PASS")


if __name__ == "__main__":
    run()
