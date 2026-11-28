import tempfile
import unittest
from pathlib import Path
from hub_update import plan, stage, validate_manifest, sha, preflight

class TestUpdater(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "app").mkdir()
        (self.root / "app/a.py").write_bytes(b"x=1\n")
        (self.root / "data").mkdir()
        (self.root / "data/chats.json").write_text("private")
        self.data = b"x=2\n"
        self.m = {"version":"0.12.0","commit":"a"*40,
                  "files":{"app/a.py":sha(self.data)}}

    def test_stage_no_write(self):
        p = stage(self.root,self.m,lambda *_:self.data)
        self.assertEqual(p["app/a.py"], self.data)
        self.assertEqual(p["hub_version.txt"],b"0.12.0\n")
        self.assertEqual((self.root/"app/a.py").read_text(),"x=1\n")
        self.assertEqual((self.root/"data/chats.json").read_text(),"private")

    def test_unchanged(self):
        self.m["files"]["app/a.py"]=sha(b"x=1\n")
        self.assertEqual(plan(self.root,self.m),[])

    def test_older(self):
        self.m["version"]="0.10.0"
        self.assertEqual(stage(self.root,self.m),{})

    def test_forbidden(self):
        for path in ("data/chats.json",".venv/a.py","app/../main.py","app/a.py:bad"):
            self.m["files"]={path:"a"*64}
            with self.assertRaises(ValueError):
                validate_manifest(self.m)

    def test_wrong_digest(self):
        with self.assertRaises(ValueError):
            stage(self.root,self.m,lambda *_:b"x=3")
        self.assertEqual((self.root/"app/a.py").read_text(),"x=1\n")

    def test_bad_python(self):
        data=b"x="
        self.m["files"]["app/a.py"]=sha(data)
        with self.assertRaises(SyntaxError):
            stage(self.root,self.m,lambda *_:data)

    def test_duplicate_case(self):
        self.m["files"]["app/A.py"]="b"*64
        with self.assertRaises(ValueError):
            validate_manifest(self.m)

    def test_disk(self):
        self.assertEqual(len(preflight(self.root,self.root)),2)

if __name__ == "__main__":
    unittest.main()
