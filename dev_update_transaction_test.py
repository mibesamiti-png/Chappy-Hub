import tempfile
import unittest
from pathlib import Path
from hub_update_transaction import apply_verified, atomic_write, recover, JOURNAL, LAST
from hub_update import VERSION_FILE

class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "app").mkdir()
        (self.root / "app/a.py").write_bytes(b"x=1\n")
        (self.root / "data").mkdir()
        (self.root / "data/chats.json").write_bytes(b"private")
        (self.root / ".venv").mkdir()
        (self.root / ".venv/keep").write_bytes(b"keep")
        self.payload = {"app/a.py":b"x=2\n","app/b.py":b"y=1\n",
                        VERSION_FILE:b"0.12.0\n"}

    def check_private(self):
        self.assertEqual((self.root/"data/chats.json").read_bytes(),b"private")
        self.assertEqual((self.root/".venv/keep").read_bytes(),b"keep")

    def check_old(self):
        self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=1\n")
        self.assertFalse((self.root/"app/b.py").exists())
        self.assertFalse((self.root/VERSION_FILE).exists())
        self.check_private()

    def test_apply(self):
        self.assertTrue(apply_verified(self.root,self.payload))
        self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=2\n")
        self.assertEqual((self.root/VERSION_FILE).read_bytes(),b"0.12.0\n")
        self.assertTrue((self.root/LAST).is_file())
        self.assertFalse((self.root/JOURNAL).exists())
        self.check_private()

    def test_failure_rollback(self):
        def fail(path,data):
            if path.name=="b.py":
                raise OSError("simulated failure")
            atomic_write(path,data)
        with self.assertRaises(OSError):
            apply_verified(self.root,self.payload,fail)
        self.check_old()
        self.assertFalse((self.root/JOURNAL).exists())

    def test_interrupted_recovery(self):
        def interrupt(path,data):
            atomic_write(path,data)
            if path.name=="b.py":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            apply_verified(self.root,self.payload,interrupt)
        self.assertTrue((self.root/JOURNAL).exists())
        with self.assertRaises(RuntimeError):
            apply_verified(self.root,self.payload)
        self.assertTrue(recover(self.root))
        self.check_old()
        self.assertFalse(recover(self.root))

    def test_forbidden(self):
        self.payload["data/chats.json"]=b"x"
        with self.assertRaises(ValueError):
            apply_verified(self.root,self.payload)
        self.check_old()

    def test_invalid_python(self):
        self.payload["app/a.py"]=b"x="
        with self.assertRaises(SyntaxError):
            apply_verified(self.root,self.payload)
        self.check_old()

    def test_empty(self):
        self.assertFalse(apply_verified(self.root,{}))
        self.check_old()

if __name__=="__main__":
    unittest.main()
