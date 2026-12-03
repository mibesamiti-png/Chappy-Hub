"""Test delivered v2 bundle without optional source files; never start v2."""
import ast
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

ROOT=Path(__file__).resolve().parent


class Packaging(unittest.TestCase):
    def test_existing_allowlist_and_explicit_lazy_bundle(self):
        from scripts.bundle_hlt import NAMES,block,START,END
        raw=(ROOT/"app/integrated_ui.py").read_text(encoding="utf-8")
        self.assertEqual(raw[raw.index(START):raw.index(END)+len(END)],block())
        self.assertIn("app/integrated_ui.py",integrated_update.UPDATE_FILES)
        for name in NAMES.values():
            self.assertNotIn(name,integrated_update.UPDATE_FILES)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/"candidate.zip";build(archive)
            dest=root/"installed"
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            # Simulate existing updater target without standalone HLT files.
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            script=r"""
import ast,sys,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import app
root=Path(sys.argv[1])
raw=(root/'app/integrated_ui.py').read_text(encoding='utf-8')
tree=ast.parse(raw)
selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('hlt_modules','hlt_v2_modules')
          or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HLT_SOURCES' for t in n.targets)]
ns={}
exec(compile(ast.Module(body=selected,type_ignores=[]),'<delivered GUI>','exec'),ns)
assert 'app.hlt_v2_codec' not in sys.modules
old=ns['hlt_modules']()
assert 'app.hlt_v2_codec' not in sys.modules
assert set(old)=={'local','desktop'}
# Explicit load, no provider or authority activation.
new=ns['hlt_v2_modules']()
assert new['v2_codec'].PROFILE_SHA256==new['v2_contract'].PROFILE['sha256']
assert new['v2_client'].legacy is new['local']
assert new['v2_provider'].old is new['local']
assert old['local'] is not new['local']
assert all(ns['hlt_v2_modules']()[k] is v for k,v in new.items())
try:new['v2_provider'].installed_provider_bound('GPT','gpt-6-sol',b'{}')
except new['v2_provider'].BudgetError as e:assert str(e).startswith('UNSUPPORTED_CAPABILITY')
else:raise AssertionError('unexpected activation')
assert not any((root/'app'/name).exists() for name in ('hlt_local.py','hlt_v2_codec.py','hlt_v2_provider.py'))
print('CQ02_PACKAGED_BUNDLE PASS legacy_lazy v2_explicit no_optional_files no_activation')
"""
            result=subprocess.run([sys.executable,"-I","-c",script,str(dest)],
                                  cwd=dest,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            print(result.stdout.strip())
            conflict=script.split("# Explicit load")[0]+"""
import types
sentinel=types.ModuleType('app.hlt_local')
sys.modules['app.hlt_local']=sentinel
app.hlt_local=sentinel
try:ns['hlt_v2_modules']()
except RuntimeError as e:assert str(e)=='HLT_V2_BUNDLE_PARTIAL_MODULES'
else:raise AssertionError('unexpected overwrite')
assert sys.modules['app.hlt_local'] is sentinel and app.hlt_local is sentinel
assert 'app.hlt_v2_codec' not in sys.modules
"""
            result=subprocess.run([sys.executable,"-I","-c",conflict,str(dest)],
                                  cwd=dest,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)


    @unittest.skipUnless(sys.platform=="win32","actual Windows integrated GUI and DPAPI")
    def test_rcv01_isolated_installed_gui_lifecycle(self):
        import os
        if not os.environ.get("CHAPPY_HLT_V2_LAB"):self.skipTest("dedicated Windows DPAPI acceptance step")
        from scripts.bundle_hlt import NAMES,unsigned_rcv01_review_source
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();archive=root/"baseline.zip";build(archive)
            dest=root/"isolated-review"
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            # Exercise the complete application, not AST fragments or an
            # injected DesktopLink. This is a disposable hosted installation.
            candidate=unsigned_rcv01_review_source()
            (dest/"app/integrated_ui.py").write_text(candidate,encoding="utf-8")
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            env=dict(os.environ,LOCALAPPDATA=str(root/"private-appdata"))
            script=r"""
import sys,os,hashlib
from pathlib import Path
root=Path(sys.argv[1]);phase=sys.argv[2]
held_phase=phase in ("seed","reopen")
batch_phase=phase in ("clean","boundary")
boundary_case=phase=="boundary"
sys.path.insert(0,str(root))
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(root.parent)
# Permit only asyncio's stdlib Windows self-pipe, not application networking.
import socket
from asyncio.proactor_events import BaseProactorEventLoop
socketpair_fallback = getattr(getattr(socket, "_fallback_socketpair", None), "__code__", None)
proactor_self_pipe = BaseProactorEventLoop._make_self_pipe.__code__
def audit(event,args):
    if event == "socket.connect" and socketpair_fallback is not None:
        frame = sys._getframe(1)
        sock, addr = args
        if (frame.f_code is socketpair_fallback and frame.f_back is not None
                and frame.f_back.f_code is proactor_self_pipe
                and sock.family in (socket.AF_INET, socket.AF_INET6)
                and isinstance(addr, tuple) and addr[0] in ("127.0.0.1", "::1")):
            return
    if event in ("socket.connect","socket.getaddrinfo","subprocess.Popen","os.startfile"):
        raise AssertionError("unexpected egress or child process")
sys.addaudithook(audit)
import tkinter as tk
from unittest.mock import patch
from dev_siwc_live_probe import WindowsVault
from hub_integrated import factory
from app.integrated_ui import hlt_v2_modules
v=WindowsVault();v.path.parent.mkdir(parents=True,exist_ok=True)
original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
original.save(dict(host_id="fixture-original",session=None))
target=WindowsVault();target.path=v.path.parent/"integrated-conversations.dpapi"
key="rcv01_local_close_hold_review_v1"
hold=dict(schema=1,parent_use_sha256="a"*64,child=dict(session_id="b"*32),
    state="HOLD_REVIEW",authority="NOT_ESTABLISHED",remote_stop="UNVERIFIED",automatic_retry=False)
if phase=="seed":
    state=target.load();state[key]=hold;target.save(state)
elif phase=="reopen":
    assert target.load()[key]==hold
before=original.path.read_bytes()
ui=tk.Tk();ui.withdraw()
errors=[]
ui.report_callback_exception=lambda *a:errors.append(a[0].__name__)
with patch("tkinter.messagebox.showerror",side_effect=AssertionError("unexpected error dialog")):
    app=factory(ui,v,original)
    ui.update()
    modules=hlt_v2_modules()
    assert "v2_rcv_manifest" in modules
    assert not (root/"app/hlt_v2_rcv_manifest.py").exists()
    assert app.hlt_link.busy()==held_phase
    assert app.update_idle()==(not held_phase)
    if held_phase:
        assert "HOLD_REVIEW" in app.hlt_link.poll(force=True)
        assert app.store.read()[key]==hold
    assert not app.scheduler.jobs and not app.busy and app.token is None
    from app.siwc_protocol import ProtocolError
    import copy
    manifest=dict(revision=38,notes="fixture",manifest_hash="a"*64)
    app.integrated_release=(37,manifest)
    if batch_phase:
        def change_while_confirming(*args,**kwargs):
            assert app.integrated_update_confirming and not app.update_idle()
            app.check_updates()
            assert not app.integrated_checking
            app.auto_check()
            assert not app.scheduler.updating
            app.integrated_release[1]["manifest_hash"]="b"*64
            return True
        with patch("tkinter.messagebox.askyesno",side_effect=change_while_confirming):
            try:app.install_update()
            except ProtocolError:pass
            else:raise AssertionError("stale manifest accepted")
        assert not app.integrated_update_confirming and app.update_idle()
        def busy_while_confirming(*args,**kwargs):
            app.busy=True
            return True
        try:
            with patch("tkinter.messagebox.askyesno",side_effect=busy_while_confirming):
                try:app.install_update()
                except ProtocolError:pass
                else:raise AssertionError("busy update accepted")
        finally:app.busy=False
        with patch("tkinter.messagebox.askyesno",return_value=False):
            app.install_update()
        assert app.update_idle()
        print("H07_UPDATE_MODAL_RECHECK PASS stale candidate busy refusal")
        # Exercise the normal batch GUI's actual start and stop callbacks,
        # using the existing fixed plan and no external provider transport.
        from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET,create_development_acceptance_project
        from tkinter import ttk
        import time
        from threading import Event
        import json,hashlib
        raw="{\n  \"schema\": \"chappy-jobs-v2\",\n  \"id\": \"development-fixture-02\",\n  \"jobs\": [\n    {\n      \"id\": \"data\",\n      \"task\": \"人工開発試験。GPTは要件を整理し、DeepSeekは local_write で sample-data.json を新規作成。JSONオブジェクト {\\\"values\\\":[2,3,5],\\\"total\\\":10} と一致するデータを保存し、GPTは読み戻し結果を確認。指定外のファイル操作は禁止。\",\n      \"objective_path\": \"sample-data.json\",\n      \"before_sha256\": null,\n      \"read_files\": [],\n      \"objective\": {\n        \"kind\": \"json_equals\",\n        \"value\": {\n          \"values\": [\n            2,\n            3,\n            5\n          ],\n          \"total\": 10\n        }\n      }\n    },\n    {\n      \"id\": \"source\",\n      \"task\": \"人工開発試験。前ジョブの sample-data.json を local_read で確認して、Pythonの関数 sum_values(values) と短い使用例を含む sample-code.py を新規作成。設計GPT、実装DeepSeek、レビューGPTの役割を守る。実装の正しさは主張せず、今回は構文判定のみ。指定外のファイル操作は禁止。\",\n      \"objective_path\": \"sample-code.py\",\n      \"before_sha256\": null,\n      \"read_files\": [],\n      \"objective\": {\n        \"kind\": \"python_syntax\"\n      }\n    }\n  ]\n}\n".encode("utf-8")
        assert hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==DEVELOPMENT_ACCEPTANCE_TARGET["blob_sha"]
        plan=json.loads(raw)
        snap=dict(DEVELOPMENT_ACCEPTANCE_TARGET,plan=plan)
        app.repo.set(DEVELOPMENT_ACCEPTANCE_TARGET["repository"])
        app.token="fixture-token";app.enabled.set(True)
        app.catalog=[dict(slug="fixture-gpt",display_name="Fixture GPT")]
        app.deepseek_key="sk-fixture-only-test"
        if phase=="clean":
            from copy import deepcopy
            before_projects=deepcopy(app.store.read().get("projects",{}))
            before_files=set(root.parent.iterdir())
            def picker_changes_model(**kwargs):
                app.catalog[0]["slug"]="fixture-changed"
                return str(root.parent)
            def approval_changes_key(*args):
                app.deepseek_key="sk-rotated-fixture"
                return True
            def approval_starts_update(*args):
                app.scheduler.updating=True
                return True
            def reject_stale():
                try:app.prepare_development_acceptance()
                except ProtocolError:pass
                else:raise AssertionError("stale fixture preparation accepted")
            with patch.object(app,"batch_dialog") as open_batch:
                with patch("tkinter.filedialog.askdirectory",side_effect=picker_changes_model), \
                        patch.object(app,"approve_dialog") as approve:
                    reject_stale()
                    approve.assert_not_called()
                app.catalog[0]["slug"]="fixture-gpt"
                with patch("tkinter.filedialog.askdirectory",return_value=str(root.parent)), \
                        patch.object(app,"approve_dialog",side_effect=approval_changes_key):
                    reject_stale()
                app.deepseek_key="sk-fixture-only-test"
                try:
                    with patch("tkinter.filedialog.askdirectory",return_value=str(root.parent)), \
                            patch.object(app,"approve_dialog",side_effect=approval_starts_update):
                        reject_stale()
                finally:app.scheduler.updating=False
                open_batch.assert_not_called()
                assert app.store.read().get("projects",{})==before_projects
                assert set(root.parent.iterdir())==before_files
                with patch("tkinter.filedialog.askdirectory",return_value=str(root.parent)), \
                        patch.object(app,"approve_dialog",return_value=True):
                    app.prepare_development_acceptance()
                pid=open_batch.call_args.kwargs["acceptance"]
                open_batch.assert_called_once_with(acceptance=pid,docker_test=False)
                assert set(app.store.read()["projects"])==set(before_projects)|{pid}
                assert not app.store.read().get("runs")
                print("H05_PREPARATION_RECHECK PASS stale model key busy no orphan project",flush=True)
        else:
            pid=create_development_acceptance_project(app.store,root.parent)
        project=app.store.read()["projects"][pid]
        with patch("app.github_project_write_tools.fetch_development_acceptance_plan",return_value=snap):
            app.batch_dialog(acceptance=pid)
            view=app.batch_window
            def descendants(w):
                for child in w.winfo_children():
                    yield child
                    yield from descendants(child)
            def button(label):
                return next(w for w in descendants(view) if isinstance(w,ttk.Button) and w.cget("text")==label)
            start=button("承認して連続実行");stop=button("停止")
            deadline=time.monotonic()+4
            while start.instate(("disabled",)) and time.monotonic()<deadline:
                ui.update();time.sleep(.02)
            assert not start.instate(("disabled",))
            def cancel_during_approval(*args):
                stop.invoke();return True
            with patch.object(app,"approve_dialog",side_effect=cancel_during_approval):
                start.invoke()
            assert not app.scheduler.jobs and not app.store.read().get("runs")
            def revoke_during_approval(*args):
                app.store.change(lambda s:s["projects"][pid]["permissions"].update(write=False))
                return True
            with patch.object(app,"approve_dialog",side_effect=revoke_during_approval), \
                    patch("tkinter.messagebox.showerror") as error:
                start.invoke()
                assert error.call_count==1
            assert not app.scheduler.jobs and not app.store.read().get("runs")
            assert not list(Path(project["root"]).iterdir())
            app.store.change(lambda s:s["projects"][pid]["permissions"].update(write=True))
            with patch.object(app,"approve_dialog",return_value=False):start.invoke()
            assert not app.scheduler.jobs and not app.store.read().get("runs")
            print("H05_BATCH_MODAL_RECHECK PASS stop revoke refusal no runtime")
            if phase=="clean":
                from app.ai_collaboration import validate_development_inputs
                admission=[False]
                def admit_for_test(*args):
                    admission[0]=True
                    return True
                def revoke_after_modal_checks(workspace,job):
                    result=validate_development_inputs(workspace,job)
                    if admission[0] and job["id"]=="source":
                        app.store.change(lambda s:s["projects"][pid]["permissions"].update(write=False))
                    return result
                with patch.object(app,"approve_dialog",side_effect=admit_for_test), \
                        patch("app.ai_collaboration.validate_development_inputs",side_effect=revoke_after_modal_checks), \
                        patch("tkinter.messagebox.showerror") as error:
                    start.invoke()
                    assert error.call_count==1 and "実行の直前" in str(error.call_args)
                assert not app.scheduler.jobs and not app.store.read().get("runs")
                assert not list(Path(project["root"]).iterdir())
                app.store.change(lambda s:s["projects"][pid]["permissions"].update(write=True))
                print("H05_BATCH_RUNTIME_ADMISSION PASS late permission change no run or file",flush=True)
            # Only the provider network boundary is simulated; the existing
            # GPT/DeepSeek adapters, scoped tools and ledger actually run.
            from app.deepseek_provider import DeepSeekClient,MODELS
            calls=[]
            final_response_ready=Event()
            finish_response=Event()
            data_text=json.dumps({"values":[2,3,5],"total":10})
            code_text="def sum_values(values): return sum(values)\nexample=sum_values([2,3,5])\n"
            def respond(provider,req):
                runs=app.store.read()["runs"]
                assert len(runs)==1
                run=next(iter(runs.values()))
                jid,stage=run["batch_job"],run["batch_stage"]
                assert provider==("DeepSeek" if stage==1 else "GPT")
                assert req["model"]==(MODELS[0] if provider=="DeepSeek" else "fixture-gpt")
                step=sum(x[:2]==(jid,stage) for x in calls)
                calls.append((jid,stage,provider))
                if jid=="source":
                    assert not boundary_case,"job two started after owner boundary stop"
                    assert run["development_acceptance_checkpoint"]["state"]=="RELOADED"
                    assert run["development_acceptance_checkpoint"]["completed"]==1
                op=None
                if stage==1:op=("local_write",dict(path="sample-data.json" if jid=="data" else "sample-code.py",
                    content=data_text if jid=="data" else code_text))
                elif stage==2:op=("local_read",dict(path="sample-data.json" if jid=="data" else "sample-code.py"))
                elif jid=="source":op=("local_read",dict(path="sample-data.json"))
                if op and step==0:
                    item=dict(type="function_call",status="completed",name=op[0],call_id="fixture-"+jid+str(stage),
                        arguments=json.dumps(op[1]))
                    if provider=="GPT":item["namespace"]="local"
                else:
                    assert step==(1 if op else 0)
                    if op:assert any(x.get("type")=="function_call_output" for x in req["input"])
                    if boundary_case and (jid,stage,step)==("data",2,1):
                        final_response_ready.set()
                        assert finish_response.wait(8),"GUI did not release held fixture response"
                    item=dict(type="message",status="completed",role="assistant",content=[dict(type="output_text",text="fixture result")])
                return dict(status="completed",output=[item],usage=dict(input_tokens=2,output_tokens=3))
            def gpt(session,req,**kw):return respond("GPT",req)
            def ds(client,path,body,**kw):
                assert path=="/responses";return respond("DeepSeek",body)
            approvals=[]
            def one_approval(name,args):
                approvals.append(name)
                assert name=="固定ジョブ列の実行"
                assert {k:args[k] for k in ("max_requests","max_seconds","max_turns","max_tools",
                    "reported_token_stop_threshold")}==dict(max_requests=24,max_seconds=900,
                    max_turns=6,max_tools=20,reported_token_stop_threshold=100000)
                assert args["already_used"]==dict(turns=0,requests=0,seconds=0,tools=0,
                    input_tokens=0,output_tokens=0,usage_missing=0)
                assert "料金上限ではありません" in args["note"]
                return True
            with patch.object(app,"approve_dialog",side_effect=one_approval), \
                    patch("app.siwc_desktop_core.ensure_session",return_value=object()), \
                    patch("app.siwc_desktop_core.infer_once",side_effect=gpt), \
                    patch.object(DeepSeekClient,"_call_network",ds):
                start.invoke()
                try:
                    if boundary_case:
                        deadline=time.monotonic()+5
                        while not final_response_ready.is_set() and time.monotonic()<deadline:
                            ui.update();time.sleep(.02)
                        assert final_response_ready.is_set(),"first job never reached final response"
                        button("次ジョブ前に停止(v2)").invoke()
                finally:
                    finish_response.set()
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    ui.update()
                    rows=app.store.read().get("runs",{})
                    if rows and next(iter(rows.values())).get("batch_summary") and not app.scheduler.jobs:
                        ui.update();break
                    time.sleep(.02)
                else:raise AssertionError("batch did not finish")
            assert approvals==["固定ジョブ列の実行"],approvals
            run=next(iter(app.store.read()["runs"].values()))
            receipt=run["development_acceptance"]
            assert {k:run["budget"][k] for k in ("turns","requests","seconds","tools","tokens")}==dict(
                turns=6,requests=24,seconds=900,tools=20,tokens=100000)
            print("H05_BATCH_APPROVAL_BUDGET PASS shown limits match Runtime, tokens are not a price cap",flush=True)
            if boundary_case:
                assert run["state"]=="stopped" and run["phase"]=="checkpoint",run.get("batch_summary")
                assert (run["turns"],run["requests"],run["tools"],run["usage_missing"])==(3,5,2,0)
                assert not run.get("development_acceptance_checkpoint"),run
                assert receipt["status"]=="NOT_VERIFIED" and receipt["checkpoint_reload_verified"] is False,receipt
                assert run["batch_summary"]["completed"]==1 and run["batch_summary"]["total"]==2
                assert [(r["id"],r["status"]) for r in run["batch_results"]]==[("data","PASS")]
                assert [(j,s) for j,s,_ in calls]==[("data",0),("data",1),("data",1),("data",2),("data",2)]
                assert not (Path(project["root"])/"sample-code.py").exists()
                assert hashlib.sha256((Path(project["root"])/"sample-data.json").read_bytes()).hexdigest()==run["batch_results"][0]["measured_sha256"]
                (root.parent/"owner-boundary-run.json").write_text(json.dumps(run),encoding="utf-8")
            else:
                assert run["state"]=="completed",run.get("batch_summary")
                assert run["turns"]==6 and run["requests"]==11 and run["tools"]==5 and run["usage_missing"]==0
                assert receipt["status"]=="PASS_LIMITED" and receipt["checkpoint_reload_verified"] is True,receipt
                assert receipt["ledger"]["state"]=="LOCAL_LEDGER_MATCHED",receipt
                assert receipt["ledger"]["provider_requests"]=={"GPT":7,"DeepSeek":4}
                assert receipt["ledger"]["input_tokens"]==22 and receipt["ledger"]["output_tokens"]==33
                assert [(j,s) for j,s,_ in calls]==[(j,s) for j,counts in (("data",(1,2,2)),("source",(2,2,2))) for s,n in enumerate(counts) for _ in range(n)]
            assert (Path(project["root"])/"sample-data.json").read_text()==data_text
            if not boundary_case:assert (Path(project["root"])/"sample-code.py").read_text()==code_text
            # Wait for the owner-loop completion event, not only the worker.
            deadline=time.monotonic()+2
            while button("指示書取得").instate(("disabled",)) and time.monotonic()<deadline:
                ui.update();time.sleep(.02)
            assert not button("指示書取得").instate(("disabled",))
            view.tk.call(view.protocol("WM_DELETE_WINDOW"))
            assert not view.winfo_exists()
            if boundary_case:
                print("H10_BATCH_OWNER_BOUNDARY PASS one job saved five requests second job not started",flush=True)
            else:
                print("H05_BATCH_GUI_COMPLETE PASS two jobs six stages eleven requests five tools one initial approval",flush=True)
        app.token=None;app.enabled.set(False);app.deepseek_key=None
    elif phase=="boundary-reopen":
        import json
        rows=app.store.read()["runs"]
        assert len(rows)==1
        run=next(iter(rows.values()))
        assert run==json.loads((root.parent/"owner-boundary-run.json").read_text(encoding="utf-8"))
        project=Path(run["batch_root"])
        assert hashlib.sha256((project/"sample-data.json").read_bytes()).hexdigest()==run["batch_results"][0]["measured_sha256"]
        assert not (project/"sample-code.py").exists()
        print("H10_BATCH_OWNER_BOUNDARY_REOPEN PASS stopped run preserved no reexecution",flush=True)
    else:
        for automatic in (False,True):
            try:app.install_update(automatic=automatic)
            except ProtocolError:pass
            else:raise AssertionError("held update accepted")
        print("H07_HELD_UPDATE_REFUSAL PASS",phase)
        from app.ai_collaboration import development_usage_evidence
        rows=app.store.read()["runs"]
        assert len(rows)==1
        run=next(iter(rows.values()))
        assert run["state"]=="completed" and run["development_acceptance"]["checkpoint_reload_verified"] is True
        assert development_usage_evidence(run,app.usagevault.load()["requests"])==run["development_acceptance"]["ledger"]
        for result in run["batch_results"]:
            assert hashlib.sha256((Path(run["batch_root"])/result["objective_path"]).read_bytes()).hexdigest()==result["measured_sha256"]
        print("H05_BATCH_REOPEN PASS saved run ledger outputs",phase)
    assert not app.store.read().get("integrated_update_intent")
    assert not app.scheduler.updating
    # Invoke the same registered WM_DELETE_WINDOW command as the real GUI.
    ui.tk.call(ui.protocol("WM_DELETE_WINDOW"))
    try:ui.winfo_exists()
    except tk.TclError:pass
    else:raise AssertionError("GUI did not close synchronously")
assert not errors,errors
assert original.path.read_bytes()==before
assert not target.load().get("hlt_v2_execution_consents")
if held_phase:assert target.load()[key]==hold
print("RCV01_ISOLATED_INSTALLED_GUI PASS",phase)
"""
            for phase in ("clean","seed","reopen"):
                run=subprocess.run([sys.executable,"-I","-c",script,str(dest),phase],
                    cwd=dest,env=env,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn("RCV01_ISOLATED_INSTALLED_GUI PASS "+phase,run.stdout)
                self.assertIn("H07_UPDATE_MODAL_RECHECK PASS" if phase=="clean" else
                    "H07_HELD_UPDATE_REFUSAL PASS "+phase,run.stdout)
                if phase=="clean":
                    self.assertIn("H05_PREPARATION_RECHECK PASS",run.stdout)
                    self.assertIn("H05_BATCH_APPROVAL_BUDGET PASS",run.stdout)
                    self.assertIn("H05_BATCH_RUNTIME_ADMISSION PASS",run.stdout)
                    self.assertIn("H05_BATCH_MODAL_RECHECK PASS",run.stdout)
                    self.assertIn("H05_BATCH_GUI_COMPLETE PASS",run.stdout)
                else:self.assertIn("H05_BATCH_REOPEN PASS saved run ledger outputs "+phase,run.stdout)
                print(run.stdout.strip())

            # Use a separate DPAPI store: the completed/held proof above must
            # not be confused with an owner-stopped run.
            env_boundary=dict(env,LOCALAPPDATA=str(root/"private-appdata-boundary"))
            for phase,marker in (("boundary","H10_BATCH_OWNER_BOUNDARY PASS"),
                                 ("boundary-reopen","H10_BATCH_OWNER_BOUNDARY_REOPEN PASS")):
                run=subprocess.run([sys.executable,"-I","-c",script,str(dest),phase],
                    cwd=dest,env=env_boundary,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn("RCV01_ISOLATED_INSTALLED_GUI PASS "+phase,run.stdout)
                self.assertIn(marker,run.stdout)
                print(run.stdout.strip())


    @unittest.skipUnless(sys.platform=="win32","actual Windows GUI/update/DPAPI")
    def test_h07_automatic_update_helper_relaunch(self):
        import os
        if not os.environ.get("CHAPPY_HLT_V2_LAB"):self.skipTest("dedicated Windows DPAPI acceptance step")
        for outcome in ("success","rollback"):
            with self.subTest(outcome=outcome):
                self._assert_h07_update_helper_lifecycle(outcome)

    def _assert_h07_update_helper_lifecycle(self,outcome):
        import os
        from scripts.bundle_hlt import NAMES,unsigned_rcv01_review_source
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();dest=root/"installed";archive=root/"baseline.zip"
            build(archive)
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            (dest/integrated_update.VERSION).write_bytes(b"37\n")
            payload=root/"payload";payload.mkdir()
            original_files={name:hashlib.sha256((dest/name).read_bytes()).hexdigest()
                for name in integrated_update.UPDATE_FILES}
            files={}
            for name in integrated_update.UPDATE_FILES:
                target=payload/name;target.parent.mkdir(parents=True,exist_ok=True)
                raw=(unsigned_rcv01_review_source().encode("utf-8") if name=="app/integrated_ui.py"
                    else (dest/name).read_bytes())
                target.write_bytes(raw);files[name]=hashlib.sha256(raw).hexdigest()
            self.assertNotEqual((dest/"app/integrated_ui.py").read_bytes(),
                (payload/"app/integrated_ui.py").read_bytes())
            manifest=dict(channel=integrated_update.CHANNEL,revision=38,commit="a"*40,
                notes="isolated fixture only, not a release",files=files)
            (root/"fixture-manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
            driver=root/"driver.py"
            driver.write_text(r"""
import sys,os,json,hashlib,subprocess
from pathlib import Path
root=Path(sys.argv[1]);phase=sys.argv[2];base=root.parent
mode=sys.argv[3];rollback=mode=="rollback"
sys.path.insert(0,str(root))
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(base)
real_popen=subprocess.Popen
def audit(event,args):
    if event in ("socket.connect","socket.getaddrinfo","os.startfile"):
        raise AssertionError("unexpected network or launch")
sys.addaudithook(audit)
from unittest.mock import patch
from app import integrated_update as u
from hub_launch import exclusive
manifest_raw=(base/"fixture-manifest.json").read_bytes()
expected=hashlib.sha256(manifest_raw).hexdigest()
def reader(url,limit):
    if url==u.MANIFEST_URL:return manifest_raw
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
    assert (root/u.VERSION).read_text().strip()=="37"
    children=[]
    def relaunch(args,**kwargs):
        assert not rollback,"helper must not relaunch after rollback"
        assert args==[sys.executable,str(root/"hub_integrated.py")]
        assert Path(kwargs["cwd"])==root
        children.append(spawn_phase("reopen",kwargs))
        return children[-1]
    calls=[]
    changed=root/"app/integrated_ui.py";old=changed.read_bytes()
    def fixture_apply(p,h):
        def fail_after_replace(path,data):
            u.atomic_write(path,data)
            calls.append(path)
            assert path==changed and path.read_bytes()!=old
            assert (root/u.PENDING).is_file()
            raise OSError("fixture replacement failure")
        return u.apply(p,h,reader,fail_after_replace) if rollback else u.apply(p,h,reader)
    original_argv=sys.argv
    sys.argv=[str(root/"integrated_update_helper.py"),"--manifest-hash",expected]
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
        assert (root/u.VERSION).read_text().strip()=="37" and changed.read_bytes()==old
        assert not (root/u.BACKUP).exists()
        print("H07_HELPER_ROLLBACK PASS post-write fault restored baseline no helper relaunch",flush=True)
    else:
        assert len(children)==1 and children[0].wait(timeout=25)==0
        assert (root/u.VERSION).read_text().strip()=="38" and (root/u.BACKUP).is_file()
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
            app=factory(ui,v,original);ui.update()
            if phase=="gui":
                app.store.change(lambda s:s.update(drafts={"fixture":{"id":"draft"}},
                    usage_daily={"fixture":{"requests":2}},
                    integrated_update_settings={"automatic":True,"minutes":10,"last_check":0}))
                app.integrated_release=u.check(root,reader)
                assert app.update_idle()
                def launch_helper(args,**kwargs):
                    assert args==[sys.executable,str(root/"integrated_update_helper.py"),
                        "--manifest-hash",expected]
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
                assert receipt["observed_revision"]==(37 if rollback else 38)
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
                assert all(receipt["continuity"].values())
                assert receipt["automatic_requested"] is True
                assert receipt["manifest_hash"]==expected
                assert state["drafts"]=={"fixture":{"id":"draft"}}
                assert state["usage_daily"]=={"fixture":{"requests":2}}
                assert not state.get("hlt_v2_execution_consents")
                assert not app.scheduler.jobs and not app.busy
                assert receipt["helper_restart_verified"] is False
                if not rollback:
                    from app.integrated_ui import hlt_v2_modules
                    assert "v2_rcv_manifest" in hlt_v2_modules()
                ui.tk.call(ui.protocol("WM_DELETE_WINDOW"))
                marker=("H07_ROLLBACK_REOPEN PASS manual baseline opener private continuity no auto retry"
                    if rollback else "H07_AUTO_REOPEN PASS 21 files private continuity zero owner prompts")
                print(marker,flush=True)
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
            self.assertEqual((dest/integrated_update.VERSION).read_text().strip(),"37" if rollback else "38")
            self.assertFalse((dest/integrated_update.PENDING).exists())
            self.assertEqual((dest/integrated_update.BACKUP).is_file(),not rollback)
            for name,sha in (original_files if rollback else files).items():
                self.assertEqual(hashlib.sha256((dest/name).read_bytes()).hexdigest(),sha,name)
            print(diagnostic.strip())


    def test_versioned_setup_is_read_only_and_never_downgrades(self):
        from app import hlt_local as legacy
        from app import hlt_v2_client as v2
        from app import hlt_v2_codec as codec
        from app.foundation_store import Store
        from dev_cq02_g3_test import FileFixtureVault
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            p=root/v2.PAIRING_FILENAME
            record=dict(schema=2,app="Chappy-Trading-Lab",scope=legacy.SCOPE,
                port=47831,pairing_id="a"*32,session_id="b"*32,key_hex="c"*64,
                profile_sha256=codec.PROFILE_SHA256)
            p.write_bytes(codec.canonical(record))
            pairing=v2.import_protected_pairing(p,unprotect=lambda raw:raw)
            self.assertEqual(pairing.session_id,record["session_id"])
            store=Store(FileFixtureVault(root/"store.json"))
            store.change(lambda s:s.setdefault("projects",{}).update(p={"root":str(root)}))
            before=store.read()
            out=v2.check_initial_pairing(store,pairing,"p")
            self.assertEqual(out["authority"],"NOT_ESTABLISHED")
            self.assertFalse(out["production_execution"])
            self.assertEqual(store.read(),before)
            with self.assertRaises(legacy.HLTError):
                legacy.import_pairing_record(codec.canonical(record).decode())
            old={k:v for k,v in record.items() if k!="profile_sha256"};old["schema"]=1
            for bad in (old,dict(record,schema=True),dict(record,profile_sha256="0"*64)):
                with self.assertRaises(codec.CodecError):
                    v2.import_pairing_record(codec.canonical(bad).decode())
            with self.assertRaises(codec.CodecError):
                v2.import_protected_pairing(root/"hlt_pairing.dpapi",unprotect=lambda raw:raw)
            for namespace in ("hlt_project_bindings","hlt_sessions","hlt_v2_sessions","cq02_v2_contract_pins"):
                store.change(lambda s:s.setdefault(namespace,{}).update({pairing.session_id:{}}))
                prior=store.read()
                with self.assertRaisesRegex(codec.CodecError,"SESSION_ALREADY_BOUND"):
                    v2.check_initial_pairing(store,pairing,"p")
                self.assertEqual(store.read(),prior)
                store.change(lambda s:s[namespace].pop(pairing.session_id))
            # The explicit desktop diagnostic calls only the v2 import/eligibility
            # helper, not the normal v1 approval or probe.
            from types import SimpleNamespace as NS
            src=ast.parse((ROOT/"app/integrated_ui.py").read_text(encoding="utf-8"))
            cls=next(n for n in src.body if isinstance(n,ast.ClassDef) and n.name=="IntegratedApp")
            method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=="hlt_v2_setup_diagnose")
            calls=[]
            def load():
                calls.append("v2")
                return {"v2_client":NS(import_protected_pairing=lambda filename:pairing,
                                        check_initial_pairing=v2.check_initial_pairing)}
            ns={"hlt_v2_modules":load,"ProtocolError":legacy.HLTError}
            exec(compile(ast.Module(body=[method],type_ignores=[]),"<setup>","exec"),ns)
            owner=NS(scheduler=NS(jobs={},updating=False),busy=False,lab_open=False,
                     hlt_link=NS(active=lambda:False),store=store)
            self.assertEqual(ns["hlt_v2_setup_diagnose"](owner,str(p),"p"),out)
            owner.scheduler.updating=True
            with self.assertRaises(legacy.HLTError):
                ns["hlt_v2_setup_diagnose"](owner,str(p),"p")
            self.assertEqual(calls,["v2"])


    def test_real_v2_dpapi_cross_process(self):
        import os
        if os.name!="nt":self.skipTest("Windows DPAPI only")
        lab=os.environ.get("CHAPPY_HLT_V2_LAB")
        if not lab:self.skipTest("requires pinned Lab source")
        from app import hlt_v2_codec as codec
        from app import hlt_local as legacy
        from scripts.bundle_hlt import NAMES
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            pairing_root=root/"pairing";pairing_root.mkdir()
            archive=root/"candidate.zip";build(archive)
            dest=root/"installed"
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            # Independent Lab process writes genuine current-user DPAPI.
            writer=r"""
import sys
from pathlib import Path
lab=Path(sys.argv[1]);root=Path(sys.argv[2])
sys.path[:0]=[str(lab/'operations'),str(lab/'operations/runner_dist')]
import runner_hlt_v2_pairing as p
import runner_hlt_v2_wire as w
record=dict(schema=2,app='Chappy-Trading-Lab',scope='LOCAL_FIXED_SYNTHETIC_CYCLES_ONLY',
    port=47831,pairing_id='a'*32,session_id='b'*32,key_hex='78'*32,profile_sha256=w.PROFILE)
path=p.provision(root,record,approved=True)
assert p.load(root)==record
assert b'78'*32 not in path.read_bytes()
assert list(root.iterdir())==[path]
"""
            run=subprocess.run([sys.executable,"-I","-c",writer,lab,str(pairing_root)],
                cwd=root,capture_output=True,text=True,timeout=30)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            # Separate process using only delivered Hub bundle and actual pywin32.
            reader=r"""
import sys,ast
from pathlib import Path
sys.path.insert(0,sys.argv[1])
root=Path(sys.argv[1]);path=Path(sys.argv[2])/'hlt_v2_pairing.dpapi'
tree=ast.parse((root/'app/integrated_ui.py').read_text(encoding='utf-8'))
selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='hlt_v2_modules'
    or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HLT_SOURCES' for t in n.targets)]
ns={};exec(compile(ast.Module(body=selected,type_ignores=[]),'<delivered>','exec'),ns)
m=ns['hlt_v2_modules']();c=m['v2_client']
p=c.import_protected_pairing(path)
assert (p.pairing_id,p.session_id,p.key,p.port)==('a'*32,'b'*32,b'x'*32,47831)
assert not (root/'app/hlt_v2_client.py').exists()
path.write_bytes(b'corrupt fixture')
try:c.import_protected_pairing(path)
except m['v2_codec'].CodecError:pass
else:raise AssertionError('corrupt DPAPI accepted')
print('CQ02_REAL_DPAPI PASS independent_processes installed_bundle no_plaintext no_grant')
"""
            run=subprocess.run([sys.executable,"-I","-c",reader,str(dest),str(pairing_root)],
                cwd=root,capture_output=True,text=True,timeout=30)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            print(run.stdout.strip())
