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
