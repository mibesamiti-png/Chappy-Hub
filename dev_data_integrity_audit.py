"""Synthetic, read-only audit reproductions; never open user data."""
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.backup_manager import BackupManager
from app.storage.atomic import atomic_bytes

class DataIntegrityAudit(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_chat_corruption_must_not_overwrite(self):
        path = self.root/"chats.json"
        manager = ChatManager(path)
        original = b'[{"name":"old"},'
        path.write_bytes(original)
        try:
            manager.add("new","https://chatgpt.com/c/test")
        except Exception:
            pass
        self.assertEqual(path.read_bytes(),original)

    def test_project_corruption_must_not_overwrite(self):
        path = self.root/"projects.json"
        manager = ProjectManager(path)
        original = b'[{"name":"old"},'
        path.write_bytes(original)
        try:
            manager.add({"name":"new"})
        except Exception:
            pass
        self.assertEqual(path.read_bytes(),original)

    def test_restore_write_failure_must_not_partially_replace(self):
        settings = self.root/"settings.json"
        chats = self.root/"chats.json"
        settings.write_bytes(b'{"old":true}')
        chats.write_bytes(b'[{"name":"old"}]')
        archive = self.root/"test.zip"
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("manifest.json",'{"format":"chappy_hub_backup"}')
            z.writestr("data/settings.json",'{"new":true}')
            z.writestr("data/chats.json",'[{"name":"new"}]')
        def fail_second(path,data):
            if path == chats:
                raise OSError("simulated disk write failure")
            atomic_bytes(path,data)
        with patch("app.library.backup_manager.atomic_bytes",side_effect=fail_second):
            with self.assertRaises(OSError):
                BackupManager(self.root).import_zip(archive)
        self.assertEqual(settings.read_bytes(),b'{"old":true}')
        self.assertEqual(chats.read_bytes(),b'[{"name":"old"}]')

if __name__ == "__main__":
    unittest.main()
