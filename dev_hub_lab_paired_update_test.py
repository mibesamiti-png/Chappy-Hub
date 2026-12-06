"""Ordinary Windows UI across signed Hub/Lab and an isolated successor pair."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from app import integrated_update as updater

ROOT = Path(__file__).resolve().parent
HUB = "da6f6e1faa99c9f2f3c6619862b0f1fc748e731a"
LAB = {
    "0.8.64": ("LAB_OFFLINE_SIGNED", "dbee286053f5db26b0af9b4fe13225b33be9425a",
               "1af8d6177a0884da5ffc49163e07bd216eb87589fb39b53761a233dad9801e1a"),
    "0.8.65": ("LAB_OFFLINE_CANDIDATE", "1d4075d67071543568c85c54ce0862e1caaed2da",
               "70a37bbffb1b4b8282ef2e14842f22058b3770b8332c0b709fddaac337d88657"),
}

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])

def blob(root, ref, name):
    return git(root, "show", ref + ":" + name)

def digest(data):
    return hashlib.sha256(data).hexdigest()

GUI = r"""
import json, os, re, subprocess, sys
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk
hub, lab, profile = map(Path, sys.argv[1:4])
phase = sys.argv[4]
assert Path(os.environ["LOCALAPPDATA"]) == profile
sys.path.insert(0,str(hub))
def audit(event,args):
    if event.startswith("socket.") or event=="os.startfile":
        raise AssertionError("No network or ambient launch")
    if event=="subprocess.Popen":
        exe, argv, cwd, env=args
        prefix=subprocess.list2cmdline([sys.executable,"-I","-B",str(Path(cwd)/"START_GUI.pyw"),"--offline-lab-json"])+" "
        assert exe==sys.executable and isinstance(argv,str) and argv.startswith(prefix)
        assert re.fullmatch(r"(start --trial-id [0-9a-f]{32} --max-cycles [25]|(status|tick|pause|resume) --trial-id [0-9a-f]{32})",argv[len(prefix):])
        assert set(env)<= {"SYSTEMROOT","WINDIR","LOCALAPPDATA","TEMP","TMP"} and Path(env["LOCALAPPDATA"])==profile
        assert phase not in {"wrong_in_place","old_fresh"}
sys.addaudithook(audit)
from dev_siwc_live_probe import WindowsVault
from hub_integrated import factory
from hub_launch import exclusive
from app.foundation_interfaces import OFFLINE_PILOT_KEY, offline_lab_pilot_path
from app.siwc_protocol import ProtocolError

v=WindowsVault();v.path.parent.mkdir(parents=True,exist_ok=True)
original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
if phase in {"first","old_fresh"}:original.save(dict(host_id="synthetic-paired",session=None))
original_before=original.path.read_bytes()
gui=tk.Tk();gui.withdraw()
errors=[];gui.report_callback_exception=lambda *a:errors.append(str(a[1]))
def children(w):
    for c in w.winfo_children():
        yield c
        yield from children(c)
def btn(w,text):
    return next(c for c in children(w) if isinstance(c,ttk.Button) and c.cget("text")==text)
def fail_show(*args,**kw):
    raise AssertionError(str(args))
with exclusive(hub), patch("tkinter.messagebox.showerror",side_effect=fail_show):
    app=factory(gui,v,original);gui.update()
    assert not app.scheduler.jobs and app.token is None
    btn(gui,"人工サイクル検証").invoke()
    d=app.offline_pilot_window
    path,cap,pause=[c for c in children(d) if isinstance(c,ttk.Entry)]
    saved=lambda:app.store.read().get(OFFLINE_PILOT_KEY)
    approve=lambda f:patch.object(app,"approve_dialog",side_effect=f)
    active=profile/"CTL_Runner_v2"/"active.json"
    if phase not in {"first"}:assert json.loads(active.read_bytes())["version"]=="0.8.65"
    if phase=="first":
        assert not saved() and cap.get()=="2" and path.get()==""
        path.insert(0,str(lab/"START_GUI.pyw"));cap.delete(0,"end");cap.insert(0,"5")
        pause.insert(0,"2")
        def ok(name,args):
            assert args["max_cycles"]==5 and args["pause_after"]==2
            return True
        with approve(ok):btn(d,"人工試験を承認して開始").invoke()
        row=saved()
        assert "lab_version" not in row and row["result"]["state"]=="PAUSED"
        assert row["result"]["completed_cycles"]==2 and row["result"]["fixed_computations"]==1
        (profile/"before.json").write_text(json.dumps(row),encoding="utf-8")
    elif phase=="old_fresh":
        assert not saved()
        try:offline_lab_pilot_path(lab/"START_GUI.pyw")
        except ProtocolError:pass
        else:raise AssertionError("Old Hub accepted the changed Lab binary")
    elif phase=="new":
        assert not saved() and cap.get()=="2" and path.get()==str(lab/"START_GUI.pyw")
        mix=lab.with_name("0.8.65-cccccccccccccccc")
        mix.mkdir()
        for p in lab.iterdir():(mix/p.name).write_bytes(p.read_bytes())
        (mix/"app_version.py").write_bytes((lab.with_name("0.8.64-aaaaaaaaaaaaaaaa")/"app_version.py").read_bytes())
        try:offline_lab_pilot_path(mix/"START_GUI.pyw")
        except ProtocolError:pass
        else:raise AssertionError("Accepted a mixture of releases")
        def ok(name,args):
            assert args["max_cycles"]==2 and args["lab_version"]=="0.8.65"
            return True
        with approve(ok):btn(d,"人工試験を承認して開始").invoke()
        row=saved()
        assert row["lab_version"]=="0.8.65" and row["result"]["state"]=="COMPLETE"
        assert row["result"]["completed_cycles"]==2 and row["result"]["fixed_computations"]==1
    else:
        before=json.loads((profile/"before.json").read_text(encoding="utf-8"))
        assert saved()==before and path.get()==before["lab_path"] and cap.get()=="5"
        if phase=="wrong_in_place":
            with patch("tkinter.messagebox.showerror") as blocked:
                btn(d,"保存済み試験を再開").invoke()
                blocked.assert_called_once()
            assert saved()==before
        else:
            btn(d,"保存状態を確認").invoke()
            assert saved()==before
            if phase=="second":
                cap.delete(0,"end");cap.insert(0,"1")
                with approve(lambda *a: (_ for _ in ()).throw(AssertionError("No reapproval"))):
                    btn(d,"保存済み試験を再開").invoke()
                final=saved()
                assert final["trial_id"]==before["trial_id"] and final["lab_path"]==before["lab_path"]
                assert final["max_cycles"]==5 and final["result"]["state"]=="COMPLETE"
                assert final["result"]["completed_cycles"]==5 and final["result"]["fixed_computations"]==1
                assert final["result"]["cycle_sha256"][:2]==before["result"]["cycle_sha256"]
                btn(d,"保存済み試験を再開").invoke()
                assert saved()==final
            else:
                assert phase=="old_status"
    assert not app.scheduler.jobs and not app.store.read().get("runs") and not app.store.read().get("hlt_v2_execution_consents")
    btn(d,"閉じる").invoke()
    gui.tk.call(gui.protocol("WM_DELETE_WINDOW"))
    assert not errors, errors
assert original.path.read_bytes()==original_before
print("PAIR_GATE PASS "+phase,flush=True)
"""

@unittest.skipUnless(os.name == "nt", "requires the shipped DPAPI/Tk entry on Windows")
class PairedUpdateTests(unittest.TestCase):
    def test_staggered_installs_and_immutable_saved_binding(self):
        baseline=Path(os.environ["HUB_OFFLINE_BASE"]).resolve()
        self.assertEqual(git(baseline,"rev-parse","HEAD").decode().strip(),HUB)
        ref=git(ROOT,"rev-parse","HEAD").decode().strip()
        official=json.loads(blob(baseline,HUB,"integrated-update-manifest.json"))
        self.assertEqual(official["revision"],38)
        files={n:blob(ROOT,ref,n) for n in updater.UPDATE_FILES}
        hashes={n:digest(raw) for n,raw in files.items()}
        self.assertEqual(set(hashes),set(official["files"]))
        self.assertEqual({n for n in hashes if hashes[n]!=official["files"][n]},
                         {"app/integrated_ui.py","app/foundation_interfaces.py",
                          "app/github_project_write_tools.py","app/deepseek_provider.py",
                          "dev_siwc_desktop.py","app/foundation_ui.py","app/siwc_desktop_core.py",
                          "app/foundation_projects.py","app/ai_collaboration.py","app/foundation_python.py"})
        manifest=json.dumps(dict(channel=updater.CHANNEL,revision=39,commit=ref,files=hashes,
                                 notes="isolated paired acceptance only")).encode()
        prefix=updater.BASE+ref+"/"
        def read(url,limit):
            if url==updater.MANIFEST_URL:raw=manifest
            else:
                self.assertTrue(url.startswith(prefix))
                raw=files[url[len(prefix):]]
            self.assertLessEqual(len(raw),limit)
            return raw
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            archive=root/"baseline.zip";old_hub=root/"hub38";next_hub=root/"hub39"
            subprocess.check_call([sys.executable,str(baseline/"build_integrated_package.py"),str(archive)],cwd=baseline)
            with zipfile.ZipFile(archive) as z:z.extractall(old_hub)
            for name,value in official["files"].items():
                raw=blob(baseline,HUB,name);self.assertEqual(digest(raw),value)
                (old_hub/name).write_bytes(raw)
            (old_hub/updater.VERSION).write_bytes(b"38\n")
            shutil.copytree(old_hub,next_hub)
            self.assertTrue(updater.apply(next_hub,digest(manifest),read))
            self.assertEqual((next_hub/updater.VERSION).read_bytes(),b"39\n")
            self.assertEqual({n:digest((next_hub/n).read_bytes()) for n in hashes},hashes)
            def stage(profile):
                result={}
                for version,(env_key,rev,sig) in LAB.items():
                    source=Path(os.environ[env_key]).resolve()
                    self.assertEqual(git(source,"rev-parse","HEAD").decode().strip(),rev)
                    raw=blob(source,rev,"operations/runner_release.json")
                    self.assertEqual(digest(raw),sig)
                    release=json.loads(raw)
                    self.assertEqual((release["version"],release["scope"]),(version,"SYNTHETIC_ONLY"))
                    self.assertEqual(set(release["files"]),{"START_GUI.pyw","api_bridge.py","app_version.py","desktop.py","synthetic_mailbox.py","vault.py"})
                    letter="a" if version=="0.8.64" else "b"
                    dest=profile/"CTL_Runner_v2"/"versions"/(version+"-"+letter*16)
                    dest.mkdir(parents=True)
                    for name,value in release["files"].items():
                        raw=blob(source,rev,"operations/runner_dist/"+name);self.assertEqual(digest(raw),value)
                        (dest/name).write_bytes(raw)
                    result[version]=dest
                return result["0.8.64"], result["0.8.65"]
            def activate(profile,folder,version):
                (profile/"CTL_Runner_v2"/"active.json").write_text(
                    json.dumps(dict(version=version,folder=folder.name)),encoding="utf-8")
            def run(profile,hub,lab,phase):
                env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
                env.update(LOCALAPPDATA=str(profile),TEMP=str(root),TMP=str(root))
                r=subprocess.run([sys.executable,"-I","-B","-c",GUI,str(hub),str(lab),str(profile),phase],
                                 cwd=root,env=env,capture_output=True,timeout=100)
                out=(r.stdout+r.stderr).decode("utf-8",errors="replace")
                self.assertEqual(r.returncode,0,out)
                self.assertIn("PAIR_GATE PASS "+phase,out)
                print(out.strip())
            profile=root/"saved"
            old,new=stage(profile)
            activate(profile,old,"0.8.64")
            run(profile,old_hub,old,"first")
            activate(profile,new,"0.8.65")
            run(profile,old_hub,old,"old_status")
            backup=old.with_name("fixture-backup")
            old.rename(backup);shutil.copytree(new,old)
            try:run(profile,next_hub,old,"wrong_in_place")
            finally:
                shutil.rmtree(old);backup.rename(old)
            run(profile,next_hub,old,"second")
            fresh=root/"fresh"
            _,new=stage(fresh)
            activate(fresh,new,"0.8.65")
            run(fresh,old_hub,new,"old_fresh")
            run(fresh,next_hub,new,"new")
