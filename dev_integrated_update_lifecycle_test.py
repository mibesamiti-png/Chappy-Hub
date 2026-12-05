"""H12: reuse PR46 Windows helper and rollback acceptance on exact integrated payload.
Disposable same-schema predecessor; no real update server, providers, owner profile or release.
Source: 1639ac739497aad571e3daa8e4c24e460afeb58f, dev_cq02_packaging_test.py.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from build_integrated_package import build
from app import integrated_update

class IntegratedUpdateLifecycle(unittest.TestCase):
    @unittest.skipUnless(sys.platform=="win32","actual Windows helper/Tk/DPAPI")
    def test_h07_automatic_update_helper_relaunch(self):
        for outcome in ("success","rollback","candidate"):
            with self.subTest(outcome=outcome):
                self._assert_h07_update_helper_lifecycle(outcome)

    def _assert_h07_update_helper_lifecycle(self,outcome):
        import os
        from scripts.bundle_hlt import NAMES
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();dest=root/"installed";archive=root/"baseline.zip"
            from build_integrated_package import ROOT
            candidate_manifest=(dict(channel=integrated_update.ACCEPTANCE_CHANNEL,revision=38,commit="b"*40,
                files={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in integrated_update.UPDATE_FILES})
                if outcome=="candidate" else None)
            build(archive,acceptance_updates=outcome=="candidate",acceptance_manifest=candidate_manifest)
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            # Exact candidate package is the target. The disposable predecessor
            # has identical behavior and a marked UI byte difference only.
            # This is a same-schema continuity test, not a released upgrade.
            (dest/integrated_update.VERSION).write_bytes(b"38\n")
            payload=root/"payload";payload.mkdir()
            files={}
            for name in integrated_update.UPDATE_FILES:
                target=payload/name;target.parent.mkdir(parents=True,exist_ok=True)
                raw=(dest/name).read_bytes()
                target.write_bytes(raw);files[name]=hashlib.sha256(raw).hexdigest()
            marked=dest/"app/integrated_ui.py"
            marked.write_bytes(marked.read_bytes()+b"\n# disposable predecessor fixture only\n")
            original_files={name:hashlib.sha256((dest/name).read_bytes()).hexdigest()
                for name in integrated_update.UPDATE_FILES}
            self.assertNotEqual((dest/"app/integrated_ui.py").read_bytes(),
                (payload/"app/integrated_ui.py").read_bytes())
            manifest=dict(channel=integrated_update.ACCEPTANCE_CHANNEL if outcome=="candidate" else integrated_update.CHANNEL,revision=39,commit="a"*40,
                notes="isolated fixture only, not a release",files=files)
            (root/"fixture-manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
            driver=root/"driver.py"
            driver.write_text(r"""
import sys,os,json,hashlib,subprocess
from pathlib import Path
root=Path(sys.argv[1]);phase=sys.argv[2];base=root.parent
mode=sys.argv[3];rollback=mode=="rollback";candidate=mode=="candidate"
sys.path.insert(0,str(root))
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(base)
real_popen=subprocess.Popen
def audit(event,args):
    if event in ("socket.connect","socket.getaddrinfo","os.startfile"):
        raise AssertionError("unexpected network or launch")
sys.addaudithook(audit)
from unittest.mock import patch
from app import integrated_update as u
appdata=str(base/"private-appdata")
assert os.environ["LOCALAPPDATA"]==appdata
if candidate and phase!="helper":
    from hub_integrated import prepare_acceptance_profile
    Path(appdata).mkdir(exist_ok=True)
    os.environ["LOCALAPPDATA"]=str(prepare_acceptance_profile(appdata,root))
from app.foundation_interfaces import UPDATE_CONTINUITY_KEYS
from hub_launch import exclusive
safety={
    "github_project_write_holds_v1":{"owner/repo:chappy-work/fixture":{
        "schema":1,"state":"OUTCOME_UNVERIFIED","id":"a"*32}},
    "github_project_write_reviews_v1":[{"scope":"other/repo:chappy-work/fixture","state":"CURRENT_RESULT_MATCHED_OWNER_RELEASED","automatic_retry":False}],
    "file_backups":{"b"*32:{"project":"fixture","path":"fixture.txt","before":"b2xk","before_hash":hashlib.sha256(b"old").hexdigest(),"after":hashlib.sha256(b"new").hexdigest()}},
    "installed_offline_cycle_pilot_v1":{"fixture":"opaque preservation only","pending":None}
}
assert set(safety)<=set(UPDATE_CONTINUITY_KEYS)
manifest_raw=(base/"fixture-manifest.json").read_bytes()
expected=hashlib.sha256(manifest_raw).hexdigest()
def reader(url,limit):
    if url==(u.ACCEPTANCE_MANIFEST_URL if candidate else u.MANIFEST_URL):return manifest_raw
    prefix=u.BASE+"a"*40+"/"
    assert url.startswith(prefix) and url[len(prefix):] in u.UPDATE_FILES
    raw=(base/"payload"/url[len(prefix):]).read_bytes()
    assert len(raw)<=limit
    return raw
def spawn_phase(name,kwargs):
    # Real processes, but fixture adapters replace the remote transport and
    # instrument the exact application/helper entry points.
    assert name in ("helper","reopen")
    # CREATE_NO_WINDOW on Windows does not guarantee inherited stdout.
    # Retain explicit per-process streams without changing the launch flags.
    with (base/(name+".log")).open("xb") as log:
        return real_popen([sys.executable,"-I",str(base/"driver.py"),str(root),name,mode],
            stdout=log,stderr=subprocess.STDOUT,**kwargs)
if phase=="helper":
    import integrated_update_helper as helper
    assert (root/u.VERSION).read_text().strip()=="38"
    children=[]
    def relaunch(args,**kwargs):
        assert not rollback,"helper must not relaunch after rollback"
        assert args==[sys.executable,str(root/"hub_integrated.py")]+(["--isolated-acceptance"] if candidate else [])
        assert Path(kwargs["cwd"])==root
        children.append(spawn_phase("reopen",kwargs))
        return children[-1]
    calls=[]
    changed=root/"app/integrated_ui.py";old=changed.read_bytes()
    def fixture_apply(p,h,**kwargs):
        assert kwargs==({"channel":u.ACCEPTANCE_CHANNEL} if candidate else {})
        def fail_after_replace(path,data):
            u.atomic_write(path,data)
            calls.append(path)
            assert path==changed and path.read_bytes()!=old
            assert (root/u.PENDING).is_file()
            raise OSError("fixture replacement failure")
        return u.apply(p,h,reader,fail_after_replace,**kwargs) if rollback else u.apply(p,h,reader,**kwargs)
    original_argv=sys.argv
    sys.argv=[str(root/"integrated_update_helper.py"),"--manifest-hash",expected]+(["--isolated-acceptance"] if candidate else [])
    with patch.object(helper,"apply",side_effect=fixture_apply), \
            patch.object(helper.subprocess,"Popen",side_effect=relaunch):
        try:
            helper.main()
        except OSError as exc:
            assert rollback and str(exc)=="fixture replacement failure",exc
        else:
            assert not rollback,"expected injected post-write failure"
        finally:
            sys.argv=original_argv
    assert not (root/u.PENDING).exists()
    if rollback:
        assert calls==[changed] and not children
        assert (root/u.VERSION).read_text().strip()=="38" and changed.read_bytes()==old
        assert not (root/u.BACKUP).exists()
        print("H07_HELPER_ROLLBACK PASS post-write fault restored baseline no helper relaunch",flush=True)
    else:
        assert len(children)==1 and children[0].wait(timeout=25)==0
        assert (root/u.VERSION).read_text().strip()=="39" and (root/u.BACKUP).is_file()
        print("H07_HELPER_RELAUNCH PASS actual helper apply and child process",flush=True)
else:
    import tkinter as tk
    from dev_siwc_live_probe import WindowsVault
    from hub_integrated import factory
    v=WindowsVault();v.path.parent.mkdir(parents=True,exist_ok=True)
    original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
    if phase=="gui":
        original.save(dict(host_id="fixture-original",session=None))
        (base/"original.sha").write_text(hashlib.sha256(original.path.read_bytes()).hexdigest())
    before=hashlib.sha256(original.path.read_bytes()).hexdigest()
    assert before==(base/"original.sha").read_text()
    children=[];errors=[]
    with exclusive(root):
        ui=tk.Tk();ui.withdraw()
        ui.report_callback_exception=lambda *a:errors.append(a[0].__name__)
        with patch("tkinter.messagebox.showerror",side_effect=AssertionError("unexpected GUI error")):
            app=factory(ui,v,original,acceptance_profile=candidate,acceptance_base=appdata if candidate else None);ui.update()
            assert app.update_channel_available()
            if phase=="gui":
                app.store.change(lambda s:s.update(**safety,drafts={"fixture":{"id":"draft"}},
                    usage_daily={"fixture":{"requests":2}},
                    integrated_update_settings={"automatic":True,"minutes":10,"last_check":0}))
                app.integrated_release=u.check(root,reader)
                assert app.update_idle()
                def launch_helper(args,**kwargs):
                    assert args==[sys.executable,str(root/"integrated_update_helper.py"),
                        "--manifest-hash",expected]+(["--isolated-acceptance"] if candidate else [])
                    if candidate:assert kwargs["env"]["LOCALAPPDATA"]==appdata
                    assert Path(kwargs["cwd"])==root
                    intent=app.store.read()["integrated_update_intent"]
                    assert intent["automatic"] is True and intent["manifest_hash"]==expected
                    assert app.scheduler.updating
                    children.append(spawn_phase("helper",kwargs))
                    return children[-1]
                with patch("app.integrated_ui.subprocess.Popen",side_effect=launch_helper), \
                        patch("tkinter.messagebox.askyesno",side_effect=AssertionError("automatic path asked owner")):
                    app.auto_check()
                assert len(children)==1
            else:
                assert phase=="reopen"
                state=app.store.read()
                assert not state.get("integrated_update_intent")
                receipt=state["integrated_update_receipts"][-1]
                assert receipt["state"]==("NEEDS_REVIEW" if rollback else "MATCHED_AT_GUI_LAUNCH"),receipt
                assert receipt["observed_revision"]==(38 if rollback else 39)
                assert receipt["files_matched"]==(20 if rollback else 21) and receipt["files_total"]==21
                assert receipt["mismatched_files"]==(["app/integrated_ui.py"] if rollback else [])
                if rollback:
                    from app.foundation_interfaces import update_retry_allowed
                    app.integrated_release=u.check(root,reader)
                    assert not update_retry_allowed(state,app.integrated_release[1])
                    with patch("app.integrated_ui.subprocess.Popen",side_effect=AssertionError("automatic replay")), \
                            patch("tkinter.messagebox.askyesno",side_effect=AssertionError("automatic prompt")):
                        app.auto_check()
                    assert app.integrated_release is None and not app.scheduler.updating
                    assert not app.store.read().get("integrated_update_intent")
                assert set(receipt["continuity"])==set(UPDATE_CONTINUITY_KEYS)
                assert all(v is True for v in receipt["continuity"].values())
                assert receipt["continuity_unmeasured"]==[]
                assert all(state[k]==v for k,v in safety.items())
                assert not app.enabled.get() and not app.write_enabled.get()
                assert receipt["automatic_requested"] is True
                assert receipt["manifest_hash"]==expected
                assert state["drafts"]=={"fixture":{"id":"draft"}}
                assert state["usage_daily"]=={"fixture":{"requests":2}}
                if candidate:
                    assert Path(os.environ["LOCALAPPDATA"]).parent.name=="ChappyHubAcceptance"
                    assert not (Path(appdata)/"ChappyHub").exists()
                    print("H07_CANDIDATE_PROFILE_CONTINUITY PASS same isolated profile",flush=True)
                assert not state.get("hlt_v2_execution_consents")
                assert not app.scheduler.jobs and not app.busy
                assert receipt["helper_restart_verified"] is False
                if not rollback:
                    from app.integrated_ui import hlt_v2_modules
                    assert "v2_provider" in hlt_v2_modules()
                ui.tk.call(ui.protocol("WM_DELETE_WINDOW"))
                marker=("H07_ROLLBACK_REOPEN PASS manual baseline opener private continuity no auto retry"
                    if rollback else "H07_AUTO_REOPEN PASS 21 files private continuity zero owner prompts")
                print(marker,flush=True)
                print("H12_UPDATE_SAFETY_CONTINUITY PASS "+mode+" four safety records unchanged",flush=True)
            try:ui.winfo_exists()
            except tk.TclError:pass
            else:raise AssertionError("GUI did not close")
        assert not errors,errors
    # Release installation lock before the helper can apply.
    if phase=="gui":
        assert children[0].wait(timeout=55)==0
        if rollback:
            # Independent fixture launch after helper exit, not a production relaunch.
            assert not (base/"reopen.log").exists()
            assert spawn_phase("reopen",dict(cwd=root)).wait(timeout=25)==0
    assert hashlib.sha256(original.path.read_bytes()).hexdigest()==before
""",encoding="utf-8")
            env=dict(os.environ,LOCALAPPDATA=str(root/"private-appdata"))
            run=subprocess.run([sys.executable,"-I",str(driver),str(dest),"gui",outcome],
                cwd=dest,env=env,capture_output=True,text=True,timeout=100)
            logs={name:(root/(name+".log")).read_text(encoding="utf-8",errors="replace")
                if (root/(name+".log")).is_file() else "<missing>" for name in ("helper","reopen")}
            diagnostic=run.stdout+run.stderr+"\n"+"\n".join(name+": "+log for name,log in logs.items())
            self.assertEqual(run.returncode,0,diagnostic)
            rollback=outcome=="rollback"
            self.assertIn("H07_HELPER_ROLLBACK PASS" if rollback else "H07_HELPER_RELAUNCH PASS",
                logs["helper"],diagnostic)
            self.assertIn("H07_ROLLBACK_REOPEN PASS" if rollback else "H07_AUTO_REOPEN PASS",
                logs["reopen"],diagnostic)
            self.assertIn("H12_UPDATE_SAFETY_CONTINUITY PASS "+outcome,logs["reopen"],diagnostic)
            if outcome=="candidate":self.assertIn("H07_CANDIDATE_PROFILE_CONTINUITY PASS",logs["reopen"],diagnostic)
            self.assertEqual((dest/integrated_update.VERSION).read_text().strip(),"38" if rollback else "39")
            self.assertFalse((dest/integrated_update.PENDING).exists())
            self.assertEqual((dest/integrated_update.BACKUP).is_file(),not rollback)
            for name,sha in (original_files if rollback else files).items():
                self.assertEqual(hashlib.sha256((dest/name).read_bytes()).hexdigest(),sha,name)
            print(diagnostic.strip())


