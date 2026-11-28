import json
import unittest
from app.github_mcp_bridge import GitHubReadBridge, one_read_roundtrip, ProtocolError

SCHEMA = {"name":"get_file_contents","inputSchema":{"type":"object",
    "properties":{x:{"type":"string"} for x in ("owner","repo","path","ref")},
    "required":["owner","repo"]}}
CALL = {"type":"function_call","namespace":"github","name":"get_file_contents",
        "status":"completed","call_id":"call_1","arguments":'{"path":"README.md"}'}
REQUEST = {"model":"synthetic","input":[{"role":"user","content":"Read README"}],"store":False,"stream":True}

class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def bridge(self):
        b = GitHubReadBridge("owner","repo","refs/heads/main")
        b.bind([SCHEMA])
        return b

    async def test_roundtrip(self):
        b = self.bridge()
        requests = []
        async def infer(req):
            requests.append(req)
            if len(requests) == 1:
                return {"status":"completed","output":[dict(CALL)]}
            return {"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}
        async def invoke(name,args):
            self.assertEqual(name,"get_file_contents")
            self.assertEqual(args,{"owner":"owner","repo":"repo","ref":"refs/heads/main","path":"README.md"})
            return {"content":[{"type":"resource","resource":{"text":"fixture marker"}}],"isError":False}
        final = await one_read_roundtrip(REQUEST,infer,b,invoke,lambda _:True)
        self.assertEqual(final["status"],"completed")
        self.assertEqual(requests[0]["tools"][0]["type"],"namespace")
        self.assertNotIn("tools",requests[1])
        self.assertEqual(requests[1]["input"][-1]["call_id"],"call_1")
        self.assertIn("fixture marker",requests[1]["input"][-1]["output"])
        self.assertEqual(len(REQUEST["input"]),1)

    async def test_reject(self):
        async def invoke(*a):
            self.fail("unexpected execution")
        for change in ({"namespace":"other"},{"name":"delete_file"},{"status":"in_progress"},
                       {"arguments":'{"path":"../secret"}'},
                       {"arguments":'{"path":"x","owner":"other"}'},
                       {"arguments":'{"path":"x","path":"y"}'}):
            with self.assertRaises(ProtocolError):
                await self.bridge().execute(dict(CALL,**change),invoke,lambda _:True)
        with self.assertRaises(ProtocolError):
            await self.bridge().execute(CALL,invoke,lambda _:False)

    async def test_partial_response_never_executes(self):
        async def infer(req):
            return {"status":"incomplete","output":[CALL]}
        async def invoke(*a):
            self.fail("unexpected execution")
        with self.assertRaises(ProtocolError):
            await one_read_roundtrip(REQUEST,infer,self.bridge(),invoke,lambda _:True)

    async def test_duplicate_and_error(self):
        b = self.bridge()
        async def invoke(*a):
            return {"content":[{"type":"text","text":"ok"}]}
        await b.execute(CALL,invoke,lambda _:True)
        with self.assertRaises(ProtocolError):
            await b.execute(CALL,invoke,lambda _:True)
        async def error(*a):
            return {"isError":True,"content":[{"type":"text","text":"private error"}]}
        with self.assertRaisesRegex(ProtocolError,"read failed"):
            await self.bridge().execute(CALL,error,lambda _:True)

    async def test_missing_schema(self):
        b = GitHubReadBridge("owner","repo","refs/heads/main")
        with self.assertRaises(ProtocolError):
            b.bind([])
        with self.assertRaises(ProtocolError):
            b.definition()
