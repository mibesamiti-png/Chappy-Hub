import json
import unittest
from app.github_repository_tools import RepositoryReadTools,SPECS
from app.siwc_protocol import ProtocolError

def schemas():
    return [{"name":tool,"inputSchema":{"type":"object","properties":{
        k:{} for k in ["owner","repo",*fixed,*([target] if target else [])]},
        "required":["owner","repo",*([target] if target else [])]}}
        for tool,_,target,fixed in SPECS.values()]

def call(name,args,cid="call_1"):
    return {"type":"function_call","namespace":"github","name":name,"status":"completed",
            "call_id":cid,"arguments":json.dumps(args)}

class ReadToolsTests(unittest.IsolatedAsyncioTestCase):
    def bridge(self):
        b=RepositoryReadTools("owner","repo")
        b.bind(schemas())
        return b

    async def test_three_read_tools(self):
        b=self.bridge()
        self.assertEqual(len(b.definition()["tools"]),3)
        actual=[]
        async def invoke(name,args):
            actual.append((name,args))
            return {"content":[{"type":"text","text":"fixture"}]}
        for i,(name,args) in enumerate([("get_pull_request",{"number":8}),("list_issues",{}),
                                      ("get_workflow_run",{"run_id":123})]):
            result=await b.execute(call(name,args,str(i)),invoke,lambda *_:True)
            self.assertIn("fixture",result["output"])
        self.assertEqual(actual,[
            ("pull_request_read",{"owner":"owner","repo":"repo","method":"get","pullNumber":8}),
            ("list_issues",{"owner":"owner","repo":"repo","perPage":5}),
            ("actions_get",{"owner":"owner","repo":"repo","method":"get_workflow_run","resource_id":"123"})])

    async def test_scope_and_approval(self):
        async def invoke(*args):
            self.fail("unexpected invocation")
        for name,args in [("issue_write",{}),("get_pull_request",{"number":True}),
                          ("list_issues",{"owner":"other"}),("get_workflow_run",{"run_id":0}),
                          ("get_workflow_run",{"run_id":1,"method":"download_workflow_run_artifact"})]:
            with self.assertRaises(ProtocolError):
                await self.bridge().execute(call(name,args),invoke,lambda *_:True)
        with self.assertRaises(ProtocolError):
            await self.bridge().execute(call("list_issues",{}),invoke,lambda *_:False)

    async def test_duplicate_and_malformed(self):
        b=self.bridge()
        async def invoke(*args):
            return {"content":[{"type":"text","text":"fixture"}]}
        await b.execute(call("list_issues",{}),invoke,lambda *_:True)
        with self.assertRaises(ProtocolError):
            await b.execute(call("list_issues",{}),invoke,lambda *_:True)
        c=call("get_pull_request",{}, "other")
        c["arguments"]='{"number":1,"number":2}'
        with self.assertRaises(ProtocolError):
            await b.execute(c,invoke,lambda *_:True)

    async def test_schema_drift_and_large_result(self):
        b=self.bridge()
        with self.assertRaises(ProtocolError):
            b.bind([])
        with self.assertRaises(ProtocolError):
            b.definition()
        async def invoke(*args):
            return {"content":[{"type":"text","text":"x"*70000}]}
        with self.assertRaises(ProtocolError):
            await self.bridge().execute(call("list_issues",{}),invoke,lambda *_:True)
