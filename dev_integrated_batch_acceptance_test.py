"""Reuse PR46 fixed H05/H07/H10 Tk acceptance on the exact combined Rev38 package.
No RCV overlay, network, real provider requests, or new execution authority.
Source: 1639ac739497aad571e3daa8e4c24e460afeb58f, dev_cq02_packaging_test.py.
"""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from build_integrated_package import build

class IntegratedBatchAcceptance(unittest.TestCase):
    @unittest.skipUnless(sys.platform=="win32","native Windows Tk/DPAPI")
    def test_integrated_batch_and_owner_boundary(self):
        import os
        from scripts.bundle_hlt import NAMES
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();archive=root/"baseline.zip";build(archive)
            dest=root/"isolated-review"
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            # Exercise exactly the integrated candidate's packaged GUI.
            # No unsigned RCV overlay, no external peer or provider requests.
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            env=dict(os.environ,LOCALAPPDATA=str(root/"private-appdata"))
            script=r"""
import sys,os,hashlib
from pathlib import Path
root=Path(sys.argv[1]);phase=sys.argv[2]
batch_phase=phase in ("clean","boundary","automatic")
automatic_case=phase=="automatic"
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
if not batch_phase:
    assert target.path.exists()
before=original.path.read_bytes()
ui=tk.Tk();ui.withdraw()
errors=[]
ui.report_callback_exception=lambda *a:errors.append(a[0].__name__)
with patch("tkinter.messagebox.showerror",side_effect=AssertionError("unexpected error dialog")):
    app=factory(ui,v,original)
    ui.update()
    modules=hlt_v2_modules()
    assert "v2_provider" in modules
    assert not (root/"app/hlt_v2_provider.py").exists()
    assert not app.hlt_link.busy() and app.update_idle()
    assert not app.scheduler.jobs and not app.busy and app.token is None
    from app.siwc_protocol import ProtocolError
    import copy
    manifest=dict(revision=39,notes="fixture",manifest_hash="a"*64)
    app.integrated_release=(38,manifest)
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
        app.refresh_acceptance_setup()
        setup=app.acceptance_setup_label.get()
        assert "1件取得済み" in setup and "DeepSeekキー：入力済み" in setup and "GitHub：有効" in setup and "対象一致" in setup
        assert "fixture-token" not in setup and "sk-fixture" not in setup
        assert "通信成功を保証しません" in setup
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
            # Verify the preparation path, not real Docker execution. The
            # executable is a non-executable fixture and network/process audit remains active.
            previous_cfg=app.store.read().get("sandbox_settings")
            fake_docker=root.parent/"docker.exe";fake_docker.write_bytes(b"fixture-not-executable")
            cfg={"docker":str(fake_docker),"image":"sha256:"+"a"*64}
            def save_cfg(value):
                def change(s):
                    if value is None:s.pop("sandbox_settings",None)
                    else:s["sandbox_settings"]=dict(value)
                app.store.change(change)
            try:
                with patch("tkinter.filedialog.askdirectory",side_effect=AssertionError("automatic Docker folder picker")), \
                        patch("app.ai_collaboration.create_development_acceptance_project",return_value="docker-fixture-project") as create, \
                        patch.object(app,"batch_dialog") as open_docker:
                    save_cfg(None)
                    with patch.object(app,"approve_dialog") as approve:
                        try:app.prepare_development_acceptance(docker_test=True,automatic=True)
                        except ProtocolError:pass
                        else:raise AssertionError("missing Docker configuration accepted")
                        approve.assert_not_called()
                    save_cfg(cfg)
                    with patch.object(app,"approve_dialog",return_value=False):app.prepare_docker_acceptance()
                    create.assert_not_called();open_docker.assert_not_called()
                    def changed_docker(name,args):
                        assert args["saved_isolation"]==cfg
                        save_cfg(dict(cfg,image="sha256:"+"b"*64))
                        return True
                    with patch.object(app,"approve_dialog",side_effect=changed_docker):
                        try:app.prepare_docker_acceptance()
                        except ProtocolError:pass
                        else:raise AssertionError("stale Docker configuration accepted")
                    create.assert_not_called();open_docker.assert_not_called()
                    save_cfg(cfg)
                    with patch.object(app,"approve_dialog",return_value=True) as approve:
                        app.prepare_docker_acceptance()
                    assert approve.call_args.args[1]["saved_isolation"]==cfg
                    create.assert_called_once_with(app.store,str(app.store.vault.path.parent))
                    open_docker.assert_called_once_with(acceptance="docker-fixture-project",docker_test=True,automatic=True)
                print("H12_AUTO_DOCKER_PREPARATION PASS missing/stale/refused config no project; fixed saved scope",flush=True)
            finally:
                from app.foundation_python import IsolatedPython
                runner=IsolatedPython(cfg["docker"],cfg["image"])
                q={"qualified":True,"image":runner.image,"backend":"docker-linux"}
                save_cfg(None)
                for receipt,stopped in ((dict(q,qualified=False),False),(q,True),(dict(q,image="sha256:"+"b"*64),False)):
                    try:app.save_qualified_docker(runner,receipt,stopped=lambda:stopped)
                    except ProtocolError:pass
                    else:raise AssertionError("unqualified setting persisted")
                    assert not app.store.read().get("sandbox_settings")
                app.save_qualified_docker(runner,q,stopped=lambda:False)
                from app.foundation_store import Store
                assert Store(app.store.vault).read()["sandbox_settings"]=={"docker":runner.docker,"image":runner.image}
                print("H06_QUALIFIED_SETTINGS_PERSISTENCE PASS readback refusal",flush=True)
                save_cfg(previous_cfg);fake_docker.unlink()
        elif not automatic_case:
            pid=create_development_acceptance_project(app.store,root.parent)
        with patch("app.github_project_write_tools.fetch_development_acceptance_plan",return_value=snap) as fetch:
            if automatic_case:
                app.fixed_diagnostic_config=lambda:("fixture-report-token","fixture-mcp")
                before_projects=app.store.read().get("projects",{})
                preparation=[]
                def prepare(name,args):
                    preparation.append(name)
                    assert name=="固定人工連続開発の準備"
                    assert args["target"]==DEVELOPMENT_ACCEPTANCE_TARGET
                    assert args["models"]==list(app.acceptance_models())
                    assert args["diagnostic_requested"] is True
                    assert "fixture-report-token" not in json.dumps(args)
                    assert Path(args["parent"])==target.path.parent
                    return True
                with patch("tkinter.filedialog.askdirectory",side_effect=AssertionError("automatic folder picker")), \
                        patch.object(app,"approve_dialog",return_value=False):
                    app.prepare_development_acceptance(automatic=True)
                assert app.store.read().get("projects",{})==before_projects
                fetch.assert_not_called()
                with patch("tkinter.filedialog.askdirectory",side_effect=AssertionError("automatic folder picker")), \
                        patch.object(app,"approve_dialog",side_effect=prepare):
                    app.prepare_development_acceptance(automatic=True)
                assert preparation==["固定人工連続開発の準備"]
                pids=set(app.store.read()["projects"])-set(before_projects)
                assert len(pids)==1
                pid=pids.pop()
            else:
                app.batch_dialog(acceptance=pid)
            project=app.store.read()["projects"][pid]
            if automatic_case:
                assert Path(project["root"]).parent==target.path.parent
                assert not app.store.read().get("runs")
            view=app.batch_window
            def descendants(w):
                for child in w.winfo_children():
                    yield child
                    yield from descendants(child)
            def button(label):
                return next(w for w in descendants(view) if isinstance(w,ttk.Button) and w.cget("text")==label)
            start=button("承認して連続実行");stop=button("停止")
            # Reproduce a short desktop viewport; measure actual mapped Tk controls.
            if phase=="clean":
                ui.deiconify();view.deiconify();view.geometry("940x600+0+0");ui.update()
                for w in (start,stop,button("閉じる")):
                    assert w.winfo_viewable() and w.winfo_height()>1
                    assert w.winfo_rooty()+w.winfo_height()<=view.winfo_rooty()+view.winfo_height()
                    assert w.winfo_rootx()+w.winfo_width()<=view.winfo_rootx()+view.winfo_width()
                print("H10_SHORT_BATCH_CONTROLS PASS 940x600",flush=True)
            if not automatic_case:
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
                if (jid,stage)==("data",0):
                    assert not req.get("tools"),"input-free design advertised tools"
                    assert "ツールは使用せず" in json.dumps(req["input"],ensure_ascii=False)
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
                    if (jid,stage)==("source",2):
                        # Real acceptance stopped at this grouped read reply.
                        # Both file reads are preapproved and counted separately.
                        return dict(status="completed",output=[item,dict(item,call_id="fixture-source-input",arguments=json.dumps({"path":"sample-data.json"}))],usage=dict(input_tokens=2,output_tokens=3))
                else:
                    assert step==(1 if op else 0)
                    if op:assert any(x.get("type")=="function_call_output" for x in req["input"])
                    if (jid,stage)==("source",2):assert sum(x.get("type")=="function_call_output" for x in req["input"])==2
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
                assert bool(args["fixed_diagnostic_delivery"])==automatic_case
                assert "fixture-report-token" not in json.dumps(args)
                if automatic_case:assert args["fixed_diagnostic_delivery"]["max_new_files"]==1
                return True
            sent=[]
            async def delivery(store,rid,token,exe,*,approved,stopped):
                assert automatic_case and approved is True and not stopped()
                assert (token,exe)==("fixture-report-token","fixture-mcp")
                run=store.read()["runs"][rid]
                assert run["batch_summary"]["state"]=="completed" and run["fixed_acceptance_diagnostic"]["completed_stages"]==6
                from app.github_project_write_tools import FIXED_DIAGNOSTIC_DELIVERY
                store.change(lambda s:s.setdefault(FIXED_DIAGNOSTIC_DELIVERY,{}).update({rid:{"state":"VERIFIED"}}))
                sent.append(rid)
            with patch("app.github_project_write_tools.publish_fixed_acceptance_diagnostic",side_effect=delivery), \
                    patch.object(app,"approve_dialog",side_effect=one_approval), \
                    patch("app.siwc_desktop_core.ensure_session",return_value=object()), \
                    patch("app.siwc_desktop_core.infer_once",side_effect=gpt), \
                    patch.object(DeepSeekClient,"_call_network",ds):
                if not automatic_case:start.invoke()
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
            assert len(sent)==(1 if automatic_case else 0),sent
            print("H12_DIAGNOSTIC_DELIVERY_GUI PASS",phase,flush=True)
            if automatic_case:
                fetch.assert_called_once_with("fixture-token")
                print("H12_AUTOMATIC_ACCEPTANCE PASS no folder picker or manual start one execution consent",flush=True)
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
                assert run["turns"]==6 and run["requests"]==11 and run["tools"]==6 and run["usage_missing"]==0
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
            notebook=next(w for w in descendants(view) if isinstance(w,ttk.Notebook))
            assert notebook.tab(notebook.select(),"text")=="今回の受入集約"
            summary_frame=view.nametowidget(notebook.select())
            summary_widget=next(w for w in descendants(summary_frame) if isinstance(w,tk.Text))
            report=json.loads(summary_widget.get("1.0","end-1c"))
            route=report["routes"]["fixed_development"]
            assert route["recorded"]==(0 if boundary_case else 1),report
            assert route["not_verified"]==(1 if boundary_case else 0),report
            assert report["current_installation_acceptance"]=="NOT_VERIFIED"
            assert str(project["root"]) not in json.dumps(report,ensure_ascii=False)
            labels=[str(w.cget("text")) for w in descendants(view) if isinstance(w,ttk.Label)]
            assert any(("完了工程：3 / 6（50%）" if boundary_case else "完了工程：6 / 6（100%）") in x for x in labels),labels
            assert any(("API要求：5" if boundary_case else "API要求：11") in x for x in labels),labels
            assert any(("停止：自動再実行なし" if boundary_case else "実行終了：測定完了") in x for x in labels),labels
            assert any("承認済み実行モデル：GPT fixture-gpt / DeepSeek "+MODELS[0] in x for x in labels),labels
            diagnostic=run["fixed_acceptance_diagnostic"]
            assert diagnostic["completed_stages"]==(3 if boundary_case else 6),diagnostic
            assert diagnostic["requests"]==(5 if boundary_case else 11),diagnostic
            assert diagnostic["measured_jobs"]==(1 if boundary_case else 2),diagnostic
            assert diagnostic["external_delivery"]=="NOT_REQUESTED"
            diagnostic_frame=next(view.nametowidget(t) for t in notebook.tabs() if notebook.tab(t,"text")=="共有用デバッグ報告")
            diagnostic_widget=next(w for w in descendants(diagnostic_frame) if isinstance(w,tk.Text))
            assert json.loads(diagnostic_widget.get("1.0","end-1c"))==diagnostic
            assert "fixture-token" not in json.dumps(diagnostic) and "sk-fixture" not in json.dumps(diagnostic)
            assert str(project["root"]) not in json.dumps(diagnostic,ensure_ascii=False)
            print("H12_SAFE_DIAGNOSTIC PASS",phase,flush=True)
            print("H12_ACCEPTANCE_SETUP PASS",phase,flush=True)
            print("H12_VISIBLE_PROGRESS PASS",phase,flush=True)
            print("H12_AUTO_SUMMARY PASS",phase,flush=True)
            view.tk.call(view.protocol("WM_DELETE_WINDOW"))
            assert not view.winfo_exists()
            if boundary_case:
                print("H10_BATCH_OWNER_BOUNDARY PASS one job saved five requests second job not started",flush=True)
            else:
                print("H05_BATCH_GUI_COMPLETE PASS two jobs six stages eleven requests six tools one initial approval",flush=True)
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
        assert phase in ("reopen","automatic-reopen")
        assert not app.enabled.get() and not app.write_enabled.get()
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
print("INTEGRATED_BATCH_LIFECYCLE PASS",phase)
"""
            # Avoid Windows CreateProcess command-line limits; fixture remains outside installed package.
            driver=root/"batch_fixture_driver.py"
            driver.write_text(script,encoding="utf-8")
            for phase in ("clean","reopen"):
                run=subprocess.run([sys.executable,"-I",str(driver),str(dest),phase],
                    cwd=dest,env=env,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn("INTEGRATED_BATCH_LIFECYCLE PASS "+phase,run.stdout)
                if phase=="clean":self.assertIn("H07_UPDATE_MODAL_RECHECK PASS",run.stdout)
                if phase=="clean":
                    self.assertIn("H05_PREPARATION_RECHECK PASS",run.stdout)
                    self.assertIn("H05_BATCH_APPROVAL_BUDGET PASS",run.stdout)
                    self.assertIn("H05_BATCH_RUNTIME_ADMISSION PASS",run.stdout)
                    self.assertIn("H05_BATCH_MODAL_RECHECK PASS",run.stdout)
                    self.assertIn("H05_BATCH_GUI_COMPLETE PASS",run.stdout)
                    self.assertIn("H12_AUTO_SUMMARY PASS clean",run.stdout)
                    self.assertIn("H12_VISIBLE_PROGRESS PASS clean",run.stdout)
                    self.assertIn("H12_ACCEPTANCE_SETUP PASS clean",run.stdout)
                    self.assertIn("H12_SAFE_DIAGNOSTIC PASS clean",run.stdout)
                    self.assertIn("H12_AUTO_DOCKER_PREPARATION PASS",run.stdout)
                    self.assertIn("H06_QUALIFIED_SETTINGS_PERSISTENCE PASS",run.stdout)
                    self.assertIn("H10_SHORT_BATCH_CONTROLS PASS",run.stdout)
                else:self.assertIn("H05_BATCH_REOPEN PASS saved run ledger outputs "+phase,run.stdout)
                print(run.stdout.strip())

            # Use a separate DPAPI store: the completed/held proof above must
            # not be confused with an owner-stopped run.
            env_boundary=dict(env,LOCALAPPDATA=str(root/"private-appdata-boundary"))
            for phase,marker in (("boundary","H10_BATCH_OWNER_BOUNDARY PASS"),
                                 ("boundary-reopen","H10_BATCH_OWNER_BOUNDARY_REOPEN PASS")):
                run=subprocess.run([sys.executable,"-I",str(driver),str(dest),phase],
                    cwd=dest,env=env_boundary,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn("INTEGRATED_BATCH_LIFECYCLE PASS "+phase,run.stdout)
                self.assertIn(marker,run.stdout)
                if phase=="boundary":
                    self.assertIn("H12_AUTO_SUMMARY PASS boundary",run.stdout)
                    self.assertIn("H12_VISIBLE_PROGRESS PASS boundary",run.stdout)
                    self.assertIn("H12_SAFE_DIAGNOSTIC PASS boundary",run.stdout)
                print(run.stdout.strip())

            # Same fixed flow, new private profile; no manual start or folder selection.
            env_auto=dict(env,LOCALAPPDATA=str(root/"private-appdata-automatic"))
            for phase,marker in (("automatic","H12_AUTOMATIC_ACCEPTANCE PASS"),
                                 ("automatic-reopen","H05_BATCH_REOPEN PASS")):
                run=subprocess.run([sys.executable,"-I",str(driver),str(dest),phase],
                    cwd=dest,env=env_auto,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn("INTEGRATED_BATCH_LIFECYCLE PASS "+phase,run.stdout)
                self.assertIn(marker,run.stdout)
                if phase=="automatic":
                    self.assertIn("H12_AUTO_SUMMARY PASS automatic",run.stdout)
                    self.assertIn("H12_VISIBLE_PROGRESS PASS automatic",run.stdout)
                    self.assertIn("H12_ACCEPTANCE_SETUP PASS automatic",run.stdout)
                    self.assertIn("H12_SAFE_DIAGNOSTIC PASS automatic",run.stdout)
                    self.assertIn("H12_DIAGNOSTIC_DELIVERY_GUI PASS automatic",run.stdout)
                print(run.stdout.strip())
