import json
import unittest
from app.github_write_probe import FixtureWriteBridge,TOOL,INITIAL,UPDATED,BRANCH,PATH,blob_sha
from app.siwc_protocol import ProtocolError

SCHEMA={"name":TOOL,"inputSchema":{"type":"object","properties":{
    k:{} for k in ("owner","repo","branch","path","content","message","sha")},
    "required":["owner","repo","branch","path","content","message"]}}

def call(content):
    return {"type":"function_call","namespace":"github","name":"write_fixture",
            "status":"completed","call_id":"test","arguments":json.dumps({"content":content})}

class WriteProbeTests(unittest.IsolatedAsyncioTestCase):
    def bridge(self,mode):
        b=FixtureWriteBridge(mode)
        b.bind([SCHEMA])
        return b

    async def test_create_and_update(self):
        state=None
        actual=[]
        async def read():
            return state
        async def invoke(name,args):
            nonlocal state
            self.assertEqual(name,TOOL)
            self.assertEqual(args["branch"],BRANCH)
            self.assertEqual(args["path"],PATH)
            actual.append(dict(args))
            state={"content":args["content"],"sha":blob_sha(args["content"])}
            return {"isError":False}
        for mode,content in (("create",INITIAL),("update",UPDATED)):
            result=await self.bridge(mode).execute(call(content),invoke,lambda _:True,read)
            self.assertTrue(json.loads(result["output"])["verified"])
        self.assertNotIn("sha",actual[0])
        self.assertEqual(actual[1]["sha"],blob_sha(INITIAL))
        self.assertEqual(state["content"],UPDATED)

    async def test_wrong_content_scope_and_approval(self):
        async def invoke(*args):
            self.fail("unexpected write")
        async def read():
            return None
        for c in (call("wrong"),dict(call(INITIAL),namespace="other"),
                  dict(call(INITIAL),arguments=json.dumps({"content":INITIAL,"branch":"main"}))):
            with self.assertRaises(ProtocolError):
                await self.bridge("create").execute(c,invoke,lambda _:True,read)
        with self.assertRaises(ProtocolError):
            await self.bridge("create").execute(call(INITIAL),invoke,lambda _:False,read)

    async def test_conflicting_file(self):
        async def read():
            return {"content":"foreign","sha":blob_sha("foreign")}
        async def invoke(*args):
            self.fail("unexpected write")
        for mode,content in (("create",INITIAL),("update",UPDATED)):
            with self.assertRaises(ProtocolError):
                await self.bridge(mode).execute(call(content),invoke,lambda _:True,read)

    async def test_readback_failure_and_no_repeat(self):
        b=self.bridge("create")
        async def read():
            return None
        async def invoke(*args):
            return {"isError":False}
        with self.assertRaisesRegex(ProtocolError,"readback mismatch"):
            await b.execute(call(INITIAL),invoke,lambda _:True,read)
        with self.assertRaisesRegex(ProtocolError,"already attempted"):
            await b.execute(call(INITIAL),invoke,lambda _:True,read)
