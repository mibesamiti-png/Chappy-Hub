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
