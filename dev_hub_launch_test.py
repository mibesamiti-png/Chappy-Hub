import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hub_launch
from hub_update import sha
from hub_update_transaction import apply_verified, atomic_write

class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "app").mkdir()
        (self.root / "app/a.py").write_bytes(b"x=1\n")
        self.module_dir = Path(hub_launch.__file__).resolve().parent
        self.data = b"x=2\n"
        self.manifest = {"version":"0.12.0","commit":"a"*40,
                         "files":{"app/a.py":sha(self.data)}}

    def test_cross_process_lock(self):
        script = ("import sys; from pathlib import Path; "
                  "from hub_launch import exclusive; "
                  "root=Path(sys.argv[1]); "
                  "exec('with exclusive(root): pass')")
        with hub_launch.exclusive(self.root):
            p = subprocess.run([sys.executable,"-c",script,str(self.root)],
                               cwd=self.module_dir,capture_output=True,timeout=10)
            self.assertNotEqual(p.returncode,0)
            self.assertIn(b"BusyError",p.stderr)
        p = subprocess.run([sys.executable,"-c",script,str(self.root)],
                           cwd=self.module_dir,capture_output=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)

    def test_recover_before_app(self):
        def interrupt(path,data):
            atomic_write(path,data)
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            apply_verified(self.root,{"app/a.py":self.data,
                                      "hub_version.txt":b"0.12.0\n"},interrupt)
        def pretend_app(*args,**kwargs):
            self.assertTrue(hub_launch.launch_active())
            self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=1\n")
        with patch("hub_launch.runpy.run_path",side_effect=pretend_app):
            self.assertEqual(hub_launch.run_app(self.root),0)
        self.assertFalse(hub_launch.launch_active())

    def test_update_requires_approval(self):
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage") as stage:
            self.assertFalse(hub_launch.check_or_update(self.root,update=True,
                                                         confirm=lambda _: "n"))
            stage.assert_not_called()

    def test_check_read_only(self):
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage") as stage:
            self.assertFalse(hub_launch.check_or_update(self.root))
            stage.assert_not_called()

    def test_update_approved(self):
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage",return_value={"app/a.py":self.data,
                                                   "hub_version.txt":b"0.12.0\n"}):
            self.assertTrue(hub_launch.check_or_update(self.root,update=True,
                                                        confirm=lambda _: "y"))
        self.assertEqual((self.root/"app/a.py").read_bytes(),self.data)

    def test_startup_auto_update(self):
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage",return_value={"app/a.py":self.data,
                                                   "hub_version.txt":b"0.12.0\n"}), \
             patch("hub_launch.runpy.run_path") as app:
            self.assertEqual(hub_launch.run_app(self.root),0)
            app.assert_called_once()
        self.assertEqual((self.root/"app/a.py").read_bytes(),self.data)

    def test_startup_offline(self):
        with patch("hub_launch.get_manifest") as manifest, \
             patch("hub_launch.runpy.run_path"):
            hub_launch.run_app(self.root,auto_update=False)
            manifest.assert_not_called()

    def test_startup_disabled_marker(self):
        (self.root/".hub-auto-update-disabled").touch()
        with patch("hub_launch.get_manifest") as manifest, \
             patch("hub_launch.runpy.run_path"):
            hub_launch.run_app(self.root)
            manifest.assert_not_called()

    def test_startup_network_failure(self):
        with patch("hub_launch.get_manifest",side_effect=OSError("offline")), \
             patch("hub_launch.runpy.run_path") as app:
            self.assertEqual(hub_launch.run_app(self.root),0)
            app.assert_called_once()
        self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=1\n")

    def test_startup_apply_failure(self):
        from hub_update_transaction import apply_verified
        payload={"app/a.py":self.data,"hub_version.txt":b"0.12.0\n"}
        def fail(path,data):
            if path.name=="hub_version.txt":
                raise OSError("simulated write failure")
            atomic_write(path,data)
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage",return_value=payload), \
             patch("hub_launch.apply_verified",side_effect=lambda root,p:apply_verified(root,p,fail)), \
             patch("hub_launch.runpy.run_path") as app:
            self.assertEqual(hub_launch.run_app(self.root),0)
            app.assert_called_once()
        self.assertEqual((self.root/"app/a.py").read_bytes(),b"x=1\n")
        self.assertFalse((self.root/"hub_version.txt").exists())

    def test_startup_unrecoverable_does_not_launch(self):
        with patch("hub_launch.recover",side_effect=[False,OSError("restore failed")]), \
             patch("hub_launch.get_manifest",side_effect=OSError("offline")), \
             patch("hub_launch.runpy.run_path") as app:
            with self.assertRaises(OSError):
                hub_launch.run_app(self.root)
            app.assert_not_called()

    def test_gui_force_update_overrides_offline_marker(self):
        (self.root/".hub-auto-update-disabled").touch()
        with patch("hub_launch.get_manifest",return_value=self.manifest), \
             patch("hub_launch.stage",return_value={"app/a.py":self.data,
                                                   "hub_version.txt":b"0.12.0\n"}), \
             patch("hub_launch.runpy.run_path"):
            hub_launch.run_app(self.root,auto_update=False,force_update=True)
        self.assertEqual((self.root/"app/a.py").read_bytes(),self.data)

    def test_restart_bat_contract(self):
        script = (self.module_dir/"run.bat").read_text()
        self.assertIn('if "!APP_EXIT!"=="42"',script)
        self.assertIn("launch --force-update",script)
        self.assertIn("goto :launch_app",script)

if __name__=="__main__":
    unittest.main()
