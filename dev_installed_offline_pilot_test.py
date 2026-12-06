"""Native Windows synthetic-only Git payload -> installed Hub GUI acceptance."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from app import integrated_update as updater

ROOT = Path(__file__).resolve().parent
OLD = "4bd67c6c3d88b7afa8e935c7cd2e47b859e3a63a"


def git_blob(root, ref, name):
    return subprocess.check_output(["git","-C",str(root),"show",f"{ref}:{name}"])


@unittest.skipUnless(os.name=="nt","native isolated Windows only")
class InstalledOfflinePilot(unittest.TestCase):
    def test_git_update_then_gui_pause_reopen_and_resume(self):
        baseline = Path(os.environ["CHAPPY_HUB_REV37_CHECKOUT"]).resolve()
        lab_release = Path(os.environ["CHAPPY_LAB_OFFLINE_PAYLOAD"]).resolve()
        self.assertEqual(subprocess.check_output(["git","-C",str(baseline),"rev-parse","HEAD"],
                                                text=True).strip(),OLD)
        ref = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        blob = lambda name:git_blob(ROOT,ref,name)
        hashes = {name:hashlib.sha256(blob(name)).hexdigest() for name in updater.UPDATE_FILES}
        historic = json.loads(git_blob(baseline,OLD,"integrated-update-manifest.json"))
        self.assertEqual(historic["revision"],37)
        self.assertEqual(set(hashes),set(historic["files"]))
        self.assertEqual({name for name in hashes if hashes[name]!=historic["files"][name]},
                         {"app/integrated_ui.py","app/foundation_interfaces.py",
                          "app/github_project_write_tools.py","app/deepseek_provider.py",
                          "dev_siwc_desktop.py","app/foundation_ui.py","app/siwc_desktop_core.py",
                          "app/foundation_projects.py","app/ai_collaboration.py","app/foundation_python.py"})
        manifest = json.dumps(dict(channel=updater.CHANNEL,commit=ref,revision=38,files=hashes,
                                   notes="isolated test only; not a release")).encode()
        prefix = updater.BASE + ref + "/"
        def read(url, limit):
            self.assertTrue(url==updater.MANIFEST_URL or (url.startswith(prefix) and url[len(prefix):] in hashes))
            raw = manifest if url==updater.MANIFEST_URL else blob(url[len(prefix):])
            self.assertLessEqual(len(raw),limit)
            return raw
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); archive=root/"baseline.zip"; install=root/"hub"
            subprocess.check_call([sys.executable,str(baseline/"build_integrated_package.py"),str(archive)],cwd=baseline)
            with zipfile.ZipFile(archive) as z:z.extractall(install)
            # Model an already-updated Rev37 installation: source blobs, not
            # platform-specific checkout line-ending conversions.
            for name in historic["files"]:
                (install/name).write_bytes(git_blob(baseline,OLD,name))
            (install/updater.VERSION).write_bytes(b"37\n")
            self.assertEqual({n:hashlib.sha256((install/n).read_bytes()).hexdigest() for n in hashes},historic["files"])
            self.assertTrue(updater.apply(install,hashlib.sha256(manifest).hexdigest(),read))
            self.assertEqual((install/updater.VERSION).read_bytes(),b"38\n")
            self.assertEqual({n:hashlib.sha256((install/n).read_bytes()).hexdigest() for n in hashes},hashes)
            self.assertFalse((install/"dev_hlt_cycle_limit_candidate.py").exists())
            with zipfile.ZipFile(archive) as z:
                self.assertFalse(any(n.startswith("tests/") for n in z.namelist()))
            script=r"""
import json,os,re,subprocess,sys
from pathlib import Path
root,lab,profile=map(Path,sys.argv[1:4]);phase=sys.argv[4]
assert Path(os.environ["LOCALAPPDATA"]).resolve()==profile
sys.path.insert(0,str(root))
def audit(event,args):
    if event.startswith("socket.") or event=="os.startfile":
        raise AssertionError("network and ambient launch forbidden")
    if event=="subprocess.Popen":
        exe, argv, cwd, env=args
        # CPython/Windows audits the quoted command line, not a list.
        prefix=subprocess.list2cmdline([sys.executable,"-I","-B",str(Path(cwd)/"START_GUI.pyw"),
                                        "--offline-lab-json"])+" "
        assert exe==sys.executable and isinstance(argv,str) and argv.startswith(prefix)
        command=argv[len(prefix):]
        assert (re.fullmatch(r"start --trial-id [0-9a-f]{32} --max-cycles 5",command)
                or re.fullmatch(r"(status|tick|pause|resume) --trial-id [0-9a-f]{32}",command))
        assert set(env)<= {"SYSTEMROOT","WINDIR","LOCALAPPDATA","TEMP","TMP"} and Path(env["LOCALAPPDATA"])==profile
sys.addaudithook(audit)
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from dev_siwc_live_probe import WindowsVault
from hub_integrated import factory
from hub_launch import exclusive
from app.foundation_interfaces import OFFLINE_PILOT_KEY
v=WindowsVault();v.path.parent.mkdir(parents=True,exist_ok=True)
original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
if phase=="first":original.save(dict(host_id="installed-offline-fixture",session=None))
original_before=original.path.read_bytes()
root_gui=tk.Tk();root_gui.withdraw()
errors=[];root_gui.report_callback_exception=lambda *args:errors.append((args[0].__name__,str(args[1])))
def children(w):
    for c in w.winfo_children():
        yield c
        yield from children(c)
def button(w,text):
    return next(c for c in children(w) if isinstance(c,ttk.Button) and c.cget("text")==text)
def unexpected_gui_error(title, message, *args, **kwargs):
    raise AssertionError("unexpected GUI error: "+str(message))
with exclusive(root),patch("tkinter.messagebox.showerror",side_effect=unexpected_gui_error):
    app=factory(root_gui,v,original);root_gui.update()
    assert not app.scheduler.jobs and app.token is None
    button(root_gui,"人工サイクル検証").invoke()
    dialog=app.offline_pilot_window
    entries=[c for c in children(dialog) if isinstance(c,ttk.Entry)]
    assert entries[1].get()=="2" if phase=="first" else entries[1].get()=="5"
    pointer=profile/"CTL_Runner_v2"/"active.json"
    if phase=="first":
        assert entries[0].get()==str(lab/"START_GUI.pyw")
        assert not app.store.read().get(OFFLINE_PILOT_KEY)
        button(dialog,"閉じる").invoke()
        raw=pointer.read_bytes()
        bad={"version":"0.8.64","folder":"../wrong"}
        pointer.write_text(json.dumps(bad), encoding="utf-8")
        button(root_gui,"人工サイクル検証").invoke()
        bad_dialog=app.offline_pilot_window
        assert next(c for c in children(bad_dialog) if isinstance(c,ttk.Entry)).get()==""
        button(bad_dialog,"閉じる").invoke()
        pointer.write_bytes(raw)
        stale={"version":"0.8.63","folder":"0.8.63-0123456789abcdef"}
        wrong=lab.parent/stale["folder"]
        wrong.mkdir()
        for item in lab.iterdir():
            (wrong/item.name).write_bytes(item.read_bytes())
        (wrong/"START_GUI.pyw").write_bytes(b"invalid artificial fixture")
        pointer.write_text(json.dumps(stale), encoding="utf-8")
        button(root_gui,"人工サイクル検証").invoke()
        bad_dialog=app.offline_pilot_window
        assert next(c for c in children(bad_dialog) if isinstance(c,ttk.Entry)).get()==""
        button(bad_dialog,"閉じる").invoke()
        pointer.write_bytes(raw)
        button(root_gui,"人工サイクル検証").invoke()
        dialog=app.offline_pilot_window
        entries=[c for c in children(dialog) if isinstance(c,ttk.Entry)]
        assert entries[0].get()==str(lab/"START_GUI.pyw")
        print("HUB_INSTALLED_LAB_DISCOVERY PASS detected exact bytes, invalid/modified rejected, no manual path selection")
        entries[1].delete(0,"end");entries[1].insert(0,"5")
        entries[2].insert(0,"2")
        def approve(name,args):
            assert name=="インストール済みの人工サイクル検証"
            assert args["max_cycles"]==5 and args["pause_after"]==2
            return True
        with patch.object(app,"approve_dialog",side_effect=approve):
            button(dialog,"人工試験を承認して開始").invoke()
        saved=app.store.read()[OFFLINE_PILOT_KEY]
        assert saved["max_cycles"]==5 and saved["pending"] is None,(saved["pending"],errors)
        assert saved["result"]["state"]=="PAUSED" and saved["result"]["completed_cycles"]==2
        assert saved["result"]["fixed_computations"]==1
        (profile/"before.json").write_text(json.dumps(saved),encoding="utf-8")
        print("HUB_INSTALLED_OFFLINE_PAUSE PASS default_2 override_5 two_saved one_compute",flush=True)
    else:
        before=json.loads((profile/"before.json").read_text(encoding="utf-8"))
        assert app.store.read()[OFFLINE_PILOT_KEY]==before
        assert not pointer.exists() and entries[0].get()==before["lab_path"]
        button(dialog,"保存状態を確認").invoke()
        assert app.store.read()[OFFLINE_PILOT_KEY]==before
        entries[1].delete(0,"end");entries[1].insert(0,"1") # cannot alter approved saved cap
        with patch.object(app,"approve_dialog",side_effect=AssertionError("unexpected reapproval")):
            button(dialog,"保存済み試験を再開").invoke()
        after=app.store.read()[OFFLINE_PILOT_KEY]
        assert after["trial_id"]==before["trial_id"] and after["max_cycles"]==5 and after["pending"] is None
        assert after["result"]["state"]=="COMPLETE" and after["result"]["completed_cycles"]==5
        assert after["result"]["remaining_cycles"]==0 and after["result"]["fixed_computations"]==1
        assert after["result"]["cycle_sha256"][:2]==before["result"]["cycle_sha256"]
        button(dialog,"保存済み試験を再開").invoke()
        assert app.store.read()[OFFLINE_PILOT_KEY]==after
        print("HUB_INSTALLED_OFFLINE_RESUME PASS exact prefix preserved no sixth cycle no extra compute",flush=True)
    assert not app.scheduler.jobs and not app.store.read().get("hlt_v2_execution_consents")
    assert not app.store.read().get("runs")
    button(dialog,"閉じる").invoke()
    root_gui.tk.call(root_gui.protocol("WM_DELETE_WINDOW"))
    assert not errors, errors
assert original.path.read_bytes()==original_before
"""
            profile=root/"profile";profile.mkdir()
            runner=profile/"CTL_Runner_v2"
            folder="0.8.64-0123456789abcdef"
            lab=runner/"versions"/folder
            shutil.copytree(lab_release,lab)
            pointer=runner/"active.json"
            pointer.write_text(json.dumps({"version":"0.8.64","folder":folder}),encoding="utf-8")
            env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
            env.update(LOCALAPPDATA=str(profile),TEMP=str(root),TMP=str(root))
            for phase,marker in (("first","HUB_INSTALLED_OFFLINE_PAUSE PASS"),
                                 ("second","HUB_INSTALLED_OFFLINE_RESUME PASS")):
                if phase=="second":
                    pointer.unlink() # a saved trial stays pinned, it does not follow a changed pointer
                r=subprocess.run([sys.executable,"-I","-B","-c",script,str(install),str(lab),
                                  str(profile),phase],cwd=root,env=env,capture_output=True,timeout=100)
                out=(r.stdout+r.stderr).decode("utf-8",errors="replace")
                self.assertEqual(r.returncode,0,out)
                self.assertIn(marker,out)
                if phase=="first":
                    self.assertIn("HUB_INSTALLED_LAB_DISCOVERY PASS",out)
                print(out.strip())
