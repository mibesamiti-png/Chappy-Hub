import json
import unittest
from app.github_project_write_tools import ProjectWriteTools,blob_sha,FILE_KEYS,PR_KEYS
from app.siwc_protocol import ProtocolError

def bridge():
    b=ProjectWriteTools("owner","repo","chappy-work/test","main")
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
