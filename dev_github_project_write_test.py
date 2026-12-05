import json
import unittest
from app.github_project_write_tools import ProjectWriteTools,blob_sha,FILE_KEYS,PR_KEYS
from app.siwc_protocol import ProtocolError

def bridge(store=None,owner="owner",repo="repo",branch="chappy-work/test"):
    b=ProjectWriteTools(owner,repo,branch,"main",store=store)
    b.bind([{"name":n,"inputSchema":{"type":"object","properties":{k:{} for k in keys},"required":[]}}
        for n,keys in [("create_or_update_file",FILE_KEYS),("create_pull_request",PR_KEYS)]])
    return b

def call(name,args,cid="1"):
    return {"type":"function_call","namespace":"github","status":"completed","call_id":cid,"name":name,"arguments":json.dumps(args)}

class ProjectWriteTests(unittest.IsolatedAsyncioTestCase):
    async def test_file(self):
        b=bridge();state=None;actual=[]
        async def invoke(name,args):
            nonlocal state
            if name=="read_before":return state
            actual.append(args);state={"content":args["content"],"sha":blob_sha(args["content"])}
            return {}
        for i,content in enumerate(("first","second")):
            r=await b.execute(call("write_project_file",{"path":"test.txt","content":content,"message":"test"},str(i)),invoke,lambda *_:True)
            self.assertTrue(json.loads(r["output"])["verified"])
        self.assertNotIn("sha",actual[0]);self.assertEqual(actual[1]["sha"],blob_sha("first"))
    async def test_pr(self):
        b=bridge();rows=[]
        async def invoke(name,args):
            if name=="find_pr":return rows
            self.assertTrue(args["draft"]);rows.append({"number":1,"draft":True,"title":args["title"],"body":args["body"],"head":{"ref":args["head"]},"base":{"ref":args["base"]}})
            return {}
        r=await b.execute(call("create_draft_pr",{"title":"test","body":"body"}),invoke,lambda *_:True)
        self.assertEqual(json.loads(r["output"])["number"],1)
    async def test_refuse(self):
        with self.assertRaises(ProtocolError):ProjectWriteTools("owner","repo","main")
        async def invoke(name,args):
            if name=="read_before":return None
            self.fail("unexpected write")
        for path in ("../x",".github/workflows/a.yml","normal"):
            with self.assertRaises(ProtocolError):
                await bridge().execute(call("write_project_file",{"path":path,"content":"x","message":"x"}),invoke,lambda *_:False)

    async def test_stale_file_approval_no_dispatch(self):
        b=bridge();state={"content":"original","sha":blob_sha("original")}
        async def invoke(name,args):
            if name=="read_before":return state
            self.fail("stale write dispatched")
        def approve(*_):
            state.update(content="concurrent",sha=blob_sha("concurrent"))
            return True
        with self.assertRaisesRegex(ProtocolError,"changed during approval"):
            await b.execute(call("write_project_file",{"path":"test.txt","content":"new","message":"test"}),invoke,approve)
        self.assertFalse(b._write_uncertain)
        self.assertEqual(state["content"],"concurrent")

    async def test_pr_appears_during_approval(self):
        b=bridge();rows=[]
        async def invoke(name,args):
            if name=="find_pr":return rows
            self.fail("duplicate PR dispatched")
        def approve(*_):
            rows.append({"number":1})
            return True
        with self.assertRaisesRegex(ProtocolError,"appeared during approval"):
            await b.execute(call("create_draft_pr",{"title":"test","body":"body"}),invoke,approve)
        self.assertFalse(b._write_uncertain)

    async def test_unknown_write_blocks_new_ids_and_pr(self):
        for failure in ("transport","server","readback"):
            b=bridge();writes=[];state=None
            async def invoke(name,args):
                if name=="read_before":return state
                writes.append(name)
                if failure=="transport":raise OSError("fixture lost reply")
                if failure=="server":return {"isError":True}
                return {}
            with self.assertRaises((ProtocolError,OSError)):
                await b.execute(call("write_project_file",{"path":"test.txt","content":"x","message":"test"}),invoke,lambda *_:True)
            async def blocked(*_):self.fail("uncertain bridge called transport")
            for name,args in (("write_project_file",{"path":"other.txt","content":"x","message":"test"}),
                    ("create_draft_pr",{"title":"test","body":"body"})):
                with self.assertRaisesRegex(ProtocolError,"outcome uncertain"):
                    await b.execute(call(name,args,"fresh-"+name),blocked,lambda *_:True)
            self.assertEqual(writes,["create_or_update_file"])

    async def test_unknown_pr_blocks_later_mutation(self):
        b=bridge();writes=[]
        async def invoke(name,args):
            if name=="find_pr":return []
            writes.append(name);return {}
        with self.assertRaisesRegex(ProtocolError,"PR readback mismatch"):
            await b.execute(call("create_draft_pr",{"title":"test","body":"body"}),invoke,lambda *_:True)
        async def blocked(*_):self.fail("uncertain PR allowed another write")
        with self.assertRaisesRegex(ProtocolError,"outcome uncertain"):
            await b.execute(call("write_project_file",{"path":"test.txt","content":"x","message":"test"},"new"),blocked,lambda *_:True)
        self.assertEqual(writes,["create_pull_request"])

    async def test_parallel_admission_refused(self):
        import asyncio
        b=bridge();entered=asyncio.Event();release=asyncio.Event();state=None
        async def invoke(name,args):
            nonlocal state
            if name=="read_before":return state
            entered.set();await release.wait()
            state={"content":args["content"],"sha":blob_sha(args["content"])}
            return {}
        args={"path":"test.txt","content":"x","message":"test"}
        task=asyncio.create_task(b.execute(call("write_project_file",args),invoke,lambda *_:True))
        try:
            await asyncio.wait_for(entered.wait(),2)
            with self.assertRaisesRegex(ProtocolError,"outcome uncertain|already in progress"):
                await b.execute(call("write_project_file",args,"2"),invoke,lambda *_:True)
        finally:
            release.set()
            result=await task
        self.assertTrue(json.loads(result["output"])["verified"])
        self.assertFalse(b._write_uncertain)

    async def test_durable_uncertain_write_survives_reopen(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from os import replace
        class FileFixtureVault:
            def __init__(self,path):self.path=path
            def load(self):return json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
            def save(self,state):
                tmp=self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(state),encoding='utf-8')
                replace(tmp,self.path)
        from app.foundation_store import Store
        from app.github_project_write_tools import WRITE_HOLDS
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"fixture.json"
            store=Store(FileFixtureVault(path));b=bridge(store)
            args={"path":"test.txt","content":"fixture private text","message":"test"}
            async def lost(name,actual):
                if name=="read_before":return None
                row=store.read()[WRITE_HOLDS][b.scope]
                self.assertEqual(row["state"],"OUTCOME_UNVERIFIED")
                self.assertNotIn(args["content"],json.dumps(row))
                raise OSError("lost reply")
            with self.assertRaises(OSError):
                await b.execute(call("write_project_file",args),lost,lambda *_:True)
            reopened=Store(FileFixtureVault(path))
            async def blocked(*_):self.fail("reopened hold reached transport")
            b2=bridge(reopened,owner="OWNER",repo="REPO")
            with self.assertRaisesRegex(ProtocolError,"saved GitHub write outcome uncertain"):
                await b2.execute(call("create_draft_pr",{"title":"x","body":"x"},"fresh"),blocked,lambda *_:True)
            other=bridge(reopened,branch="chappy-work/other")
            state=None
            async def success(name,actual):
                nonlocal state
                if name=="read_before":return state
                self.assertIn(other.scope,reopened.read()[WRITE_HOLDS])
                state={"content":actual["content"],"sha":blob_sha(actual["content"])}
                return {}
            self.assertTrue(json.loads((await other.execute(call("write_project_file",args),success,lambda *_:True))["output"])["verified"])
            self.assertEqual(set(reopened.read()[WRITE_HOLDS]),{b.scope})

    async def test_durable_reservation_failure_never_dispatches(self):
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        class BrokenVault(Vault):
            def save(self,state):raise OSError("fixture disk failure")
        b=bridge(Store(BrokenVault()))
        async def invoke(name,args):
            if name=="read_before":return None
            self.fail("write without saved intent")
        with self.assertRaises(OSError):
            await b.execute(call("write_project_file",{"path":"test.txt","content":"x","message":"x"}),invoke,lambda *_:True)

    async def test_durable_reservation_serializes_two_bridges(self):
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        import asyncio
        store=Store(Vault());a=bridge(store);b=bridge(store)
        entered=asyncio.Event();release=asyncio.Event();state=None
        async def invoke(name,args):
            nonlocal state
            if name=="read_before":return state
            entered.set();await release.wait()
            state={"content":args["content"],"sha":blob_sha(args["content"])}
            return {}
        args={"path":"test.txt","content":"x","message":"test"}
        task=asyncio.create_task(a.execute(call("write_project_file",args),invoke,lambda *_:True))
        try:
            await asyncio.wait_for(entered.wait(),2)
            with self.assertRaisesRegex(ProtocolError,"saved GitHub write outcome uncertain"):
                await b.execute(call("write_project_file",args,"2"),invoke,lambda *_:True)
        finally:
            release.set()
            await task
        self.assertEqual(store.read().get("github_project_write_holds_v1"),{})

    async def test_review_current_file_match_explicit_release_only(self):
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        from app.github_project_write_tools import review_write_hold,release_reviewed_write_hold,WRITE_HOLDS,WRITE_REVIEWS
        import base64
        store=Store(Vault());b=bridge(store)
        args={"path":"test.txt","content":"expected","message":"fixture"}
        async def lost(name,actual):
            if name=="read_before":return None
            raise OSError("lost response")
        with self.assertRaises(OSError):
            await b.execute(call("write_project_file",args),lost,lambda *_:True)
        state=["different"];commit=["a"*40];reads=[]
        def reader(token,url,missing=False):
            reads.append(url)
            if "/branches/" in url:return {"name":"chappy-work/test","commit":{"sha":commit[0]}}
            self.assertIn("ref="+commit[0],url)
            raw=state[0].encode()
            return {"type":"file","path":"test.txt","encoding":"base64","size":len(raw),
                "sha":blob_sha(state[0]),"content":base64.b64encode(raw).decode()}
        def review():return review_write_hold(store,"owner","repo","chappy-work/test","fixture",reader=reader)
        before=store.read()
        self.assertEqual(review()["state"],"HOLD_RETAINED")
        self.assertEqual(before,store.read())
        state[0]="expected";first=review()
        self.assertEqual(first["state"],"CURRENT_RESULT_MATCHED")
        self.assertFalse(first["original_dispatch_verified"])
        with self.assertRaises(ProtocolError):release_reviewed_write_hold(store,first,first,approved=False,idle=lambda:True)
        commit[0]="b"*40
        with self.assertRaises(ProtocolError):release_reviewed_write_hold(store,first,review(),approved=True,idle=lambda:True)
        commit[0]="a"*40
        with self.assertRaises(ProtocolError):release_reviewed_write_hold(store,first,review(),approved=True,idle=lambda:False)
        self.assertIn(b.scope,store.read()[WRITE_HOLDS])
        receipt=release_reviewed_write_hold(store,first,review(),approved=True,idle=lambda:True)
        self.assertEqual(receipt["state"],"CURRENT_RESULT_MATCHED_OWNER_RELEASED")
        self.assertFalse(receipt["automatic_retry"]);self.assertFalse(receipt["original_dispatch_verified"])
        self.assertEqual(store.read()[WRITE_HOLDS],{})
        self.assertEqual(store.read()[WRITE_REVIEWS], [receipt])

    async def test_review_draft_pr_mismatch_and_legacy_hold(self):
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        from app.github_project_write_tools import review_write_hold,WRITE_HOLDS
        store=Store(Vault());b=bridge(store)
        async def lost(name,args):
            if name=="find_pr":return []
            raise OSError("unknown PR")
        with self.assertRaises(OSError):
            await b.execute(call("create_draft_pr",{"title":"title","body":"body"}),lost,lambda *_:True)
        row={"state":"open","draft":True,"number":42,"title":"title","body":"body",
            "head":{"ref":"chappy-work/test","sha":"a"*40,"repo":{"full_name":"owner/repo"}},
            "base":{"ref":"main","repo":{"full_name":"owner/repo"}}}
        def reader(token,url,missing=False):
            if "/branches/" in url:return {"name":"chappy-work/test","commit":{"sha":"a"*40}}
            return [row]
        def review():return review_write_hold(store,"owner","repo","chappy-work/test","fixture",reader=reader)
        self.assertEqual(review()["state"],"CURRENT_RESULT_MATCHED")
        row["head"]["repo"]["full_name"]="foreign/repo"
        self.assertEqual(review()["state"],"HOLD_RETAINED")
        store.change(lambda s:s[WRITE_HOLDS][b.scope].update(schema=1))
        self.assertEqual(review()["state"],"MANUAL_REVIEW_REQUIRED")


class InstalledWriteHoldTests(unittest.TestCase):
    def test_windows_dpapi_gui_recovery(self):
        import os,sys,tempfile,subprocess,zipfile
        from pathlib import Path
        if sys.platform!="win32" or os.environ.get("CHAPPY_H02_WINDOWS")!="1":
            self.skipTest("dedicated native Windows acceptance")
        from build_integrated_package import build
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();archive=base/"candidate.zip";dest=base/"installed"
            build(archive)
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            env=dict(os.environ,LOCALAPPDATA=str(base/"private-appdata"))
            script=r"""
import os,sys,asyncio,base64,time,json
from pathlib import Path
root=Path(sys.argv[1]);phase=sys.argv[2]
sys.path.insert(0,str(root))
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(root.parent)
def audit(event,args):
    if event=="socket.connect":
        address=args[1]
        # Windows asyncio self-pipe only; no external endpoint or DNS.
        if isinstance(address,tuple) and address[0] in ("127.0.0.1","::1"):return
        raise AssertionError("unexpected socket destination")
    if event in ("socket.getaddrinfo","subprocess.Popen","os.startfile"):
        raise AssertionError("unexpected external operation")
sys.addaudithook(audit)
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from app.foundation_store import Store
from app.github_project_write_tools import ProjectWriteTools,WRITE_HOLDS,WRITE_REVIEWS,blob_sha,review_write_hold
from app.siwc_protocol import ProtocolError
from dev_siwc_live_probe import WindowsVault
from hub_integrated import factory
from hub_launch import exclusive
v=WindowsVault();original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
target=WindowsVault();target.path=v.path.parent/"integrated-conversations.dpapi"
scope="owner/repo:chappy-work/test"
content="H02_fixture_private_body_only"
if phase=="seed":
    original.save({"host_id":"original","session":None})
    target.save({"host_id":"isolated","session":None})
    store=Store(target)
    bridge=ProjectWriteTools("owner","repo","chappy-work/test",store=store);bridge.bound=True
    async def invoke(name,args):
        if name=="read_before":return None
        assert name=="create_or_update_file"
        assert store.read()[WRITE_HOLDS][scope]["state"]=="OUTCOME_UNVERIFIED"
        raise OSError("fixture reply lost after dispatch")
    call={"type":"function_call","namespace":"github","status":"completed","call_id":"seed",
        "name":"write_project_file","arguments":json.dumps({"path":"sample.txt","content":content,"message":"fixture"})}
    try:asyncio.run(bridge.execute(call,invoke,lambda *_:True))
    except OSError:pass
    else:raise AssertionError("lost reply was accepted")
    assert scope in store.read()[WRITE_HOLDS]
    assert scope.encode() not in target.path.read_bytes()
    assert content.encode() not in target.path.read_bytes()
    print("H02_DPAPI_HOLD_SEED PASS",flush=True)
else:
    before=original.path.read_bytes()
    errors=[]
    with exclusive(root):
        ui=tk.Tk();ui.withdraw();ui.report_callback_exception=lambda *args:errors.append(args[0].__name__)
        with patch("tkinter.messagebox.showerror",side_effect=AssertionError("unexpected error dialog")):
            app=factory(ui,v,original);ui.update()
            app.repo.set("owner/repo");app.branch.set("chappy-work/test");app.token="fixture-token"
            assert not app.scheduler.jobs and not app.busy
            def descendants(w):
                for c in w.winfo_children():
                    yield c
                    yield from descendants(c)
            def button(w,label):
                return next(c for c in descendants(w) if isinstance(c,ttk.Button) and c.cget("text")==label)
            if phase=="review":
                held=app.store.read()[WRITE_HOLDS][scope]
                assert held["schema"]==2
                b=ProjectWriteTools("OWNER","REPO","chappy-work/test",store=app.store)
                try:b._assert_clear()
                except ProtocolError:pass
                else:raise AssertionError("reopened hold not enforced")
                current=["different"];head=["a"*40];reads=[]
                def reader(token,url,missing=False):
                    assert token=="fixture-token"
                    reads.append(url)
                    if "/branches/" in url:return {"name":"chappy-work/test","commit":{"sha":head[0]}}
                    assert "/contents/sample.txt?" in url and "ref="+head[0] in url
                    raw=current[0].encode()
                    return {"type":"file","path":"sample.txt","encoding":"base64","size":len(raw),
                        "sha":blob_sha(current[0]),"content":base64.b64encode(raw).decode()}
                def inspect(store,owner,repo,branch,token):
                    return review_write_hold(store,owner,repo,branch,token,reader=reader)
                with patch("app.github_project_write_tools.review_write_hold",side_effect=inspect):
                    button(ui,"GitHub書込保留").invoke();ui.update()
                    dialog=next(w for w in ui.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=="GitHub書込保留の照合")
                    check=button(dialog,"GitHub読取照合");unlock=button(dialog,"再照合して保留解除")
                    output=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
                    def wait():
                        end=time.monotonic()+5
                        while check.instate(("disabled",)) and time.monotonic()<end:
                            ui.update();time.sleep(.02)
                        assert not check.instate(("disabled",))
                        return json.loads(output.get("1.0","end-1c"))
                    check.invoke();assert wait()["state"]=="HOLD_RETAINED"
                    assert unlock.instate(("disabled",))
                    current[0]=content
                    check.invoke();assert wait()["state"]=="CURRENT_RESULT_MATCHED"
                    assert not unlock.instate(("disabled",))
                    count=len(reads)
                    with patch("tkinter.messagebox.askyesno",return_value=False):
                        unlock.invoke()
                    assert len(reads)==count and app.store.read()[WRITE_HOLDS][scope]==held
                    def change_head(*args,**kwargs):
                        head[0]="b"*40;return True
                    with patch("tkinter.messagebox.askyesno",side_effect=change_head):
                        unlock.invoke();assert wait()["state"]=="HOLD_RETAINED"
                    assert app.store.read()[WRITE_HOLDS][scope]==held
                    check.invoke();assert wait()["state"]=="CURRENT_RESULT_MATCHED"
                    with patch("tkinter.messagebox.askyesno",return_value=True):
                        unlock.invoke();receipt=wait()
                    assert receipt["state"]=="CURRENT_RESULT_MATCHED_OWNER_RELEASED"
                    assert receipt["intent_id"]==held["id"]
                    assert receipt["original_dispatch_verified"] is False and receipt["automatic_retry"] is False
                    assert not app.store.read()[WRITE_HOLDS]
                    assert app.store.read()[WRITE_REVIEWS][-1]==receipt
                    assert len(reads)==10,reads
                    dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
                print("H02_GUI_RECOVERY PASS mismatch refusal changed head exact release no remote write",flush=True)
            else:
                assert phase=="reopen"
                state=app.store.read()
                assert not state[WRITE_HOLDS]
                receipt=state[WRITE_REVIEWS][-1]
                assert receipt["scope"]==scope and receipt["state"]=="CURRENT_RESULT_MATCHED_OWNER_RELEASED"
                assert receipt["original_dispatch_verified"] is False and receipt["automatic_retry"] is False
                assert not app.enabled.get() and not app.write_enabled.get()
                assert not app.scheduler.jobs
                ProjectWriteTools("owner","repo","chappy-work/test",store=app.store)._assert_clear()
                print("H02_DPAPI_REOPEN PASS receipt preserved no authority or replay",flush=True)
            app.token=None
            ui.tk.call(ui.protocol("WM_DELETE_WINDOW"))
            try:ui.winfo_exists()
            except tk.TclError:pass
            else:raise AssertionError("GUI did not close")
        assert not errors,errors
    assert original.path.read_bytes()==before
"""
            markers={"seed":"H02_DPAPI_HOLD_SEED PASS","review":"H02_GUI_RECOVERY PASS","reopen":"H02_DPAPI_REOPEN PASS"}
            for phase,marker in markers.items():
                result=subprocess.run([sys.executable,"-I","-c",script,str(dest),phase],cwd=dest,env=env,
                    capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn(marker,result.stdout)
                print(result.stdout.strip())
