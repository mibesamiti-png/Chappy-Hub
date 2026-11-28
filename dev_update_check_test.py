import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.update_check import check
from hub_update import sha, get_manifest

class UpdateCheckTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        (self.root/"app").mkdir()
        (self.root/"app/a.py").write_bytes(b"x=1\n")
        (self.root/"hub_version.txt").write_text("0.12.1")
        self.m = {"version":"0.12.2","commit":"a"*40,
                  "files":{"app/a.py":sha(b"x=2\n")}}

    def test_available_read_only(self):
        result = check(self.root, lambda:self.m)
        self.assertTrue(result["available"])
        self.assertEqual(result["files"],1)
        self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=1\n")

    def test_up_to_date(self):
        self.m["version"]="0.12.1"
        self.assertFalse(check(self.root,lambda:self.m)["available"])

    def test_no_manifest(self):
        self.assertIsNone(check(self.root,lambda:None)["published"])

    def test_manifest_cache_bypass(self):
        import json
        with patch("hub_update.read_url",return_value=json.dumps(self.m).encode()) as read:
            self.assertEqual(get_manifest(),self.m)
            self.assertIn("?check=",read.call_args.args[0])

if __name__ == "__main__":
    unittest.main()
