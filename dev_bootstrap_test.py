import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from build_bootstrap import build, FILES, ROOT

class BootstrapTests(unittest.TestCase):
    def test_real_source_package(self):
        with tempfile.TemporaryDirectory() as temp:
            path = build(ROOT, Path(temp) / "patch.zip")
            with ZipFile(path) as z:
                self.assertEqual(set(z.namelist()), set(FILES))
                self.assertEqual(z.read("hub_version.txt"), (ROOT / "hub_version.txt").read_bytes())
                for name in z.namelist():
                    self.assertFalse(name.startswith((".venv/", "data/", "logs/", "backups/")))
                    if name.endswith(".py"):
                        compile(z.read(name), name, "exec")
                self.assertIsNone(z.testzip())

if __name__ == "__main__":
    unittest.main()

