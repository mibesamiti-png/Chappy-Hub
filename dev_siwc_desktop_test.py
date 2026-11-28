import asyncio
import unittest
from unittest.mock import patch
from app.siwc_login import Session,refresh_session
from app.siwc_protocol import ProtocolError
from app.siwc_desktop_core import ConversationBook,turn,ensure_session

SCOPE="resource.invoke chatgpt.tokens.use.direct offline_access"
class Vault:
    def __init__(self,state=None):self.state=state or {"host_id":"test"}
    def load(self):
        from copy import deepcopy
        return deepcopy(self.state)
    def save(self,state):
        from copy import deepcopy
        self.state=deepcopy(state)

class DesktopTests(unittest.IsolatedAsyncioTestCase):
    def test_refresh_rotation_and_saved_account(self):
        from dataclasses import asdict
        s=Session("client","subject","old","id","refresh",SCOPE,1)
        v=Vault({"host_id":"test","session":asdict(s)})
        with patch("app.siwc_login._json_request",return_value={"access_token":"new","refresh_token":"rotated",
             "scope":SCOPE,"token_type":"Bearer","expires_in":3600}) as req:
            self.assertEqual(ensure_session(v).access_token,"new")
        self.assertEqual(v.state["session"]["refresh_token"],"rotated")
        self.assertNotIn("scope",req.call_args.kwargs["data"])
    def test_refresh_rejects_missing_grant(self):
        s=Session("client","subject","old","id","refresh",SCOPE,1)
        with patch("app.siwc_login._json_request",return_value={"access_token":"new","refresh_token":"rotated",
             "scope":"openid","token_type":"Bearer","expires_in":3600}):
            with self.assertRaises(ProtocolError):refresh_session(s)
    def test_sessions_separate_and_persistent(self):
        v=Vault();a=ConversationBook(v,"a");cid=a.create("first")
        a.commit(cid,"hello","world")
        b=ConversationBook(v,"b")
        self.assertEqual(b.chats,{})
        self.assertEqual(ConversationBook(v,"a").history(cid)[1]["content"],"world")
    async def test_text_turn_and_stop(self):
        requests=[]
        async def infer(req):
            requests.append(req)
            return {"status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"ok [DONE]"}]}]}
        cat=[{"slug":"model"}]
        self.assertEqual(await turn([],"hello","model",cat,infer),"ok [DONE]")
        with self.assertRaises(ProtocolError):await turn([],"hello","model",cat,infer,stopped=lambda:True)
        self.assertEqual(len(requests),1)
    async def test_unapproved_tool(self):
        async def infer(req):
            return {"status":"completed","output":[{"type":"function_call","name":"unknown","call_id":"a"}]}
        with self.assertRaises(ProtocolError):
            await turn([],"hello","model",[{"slug":"model"}],infer)


    async def test_real_bridge_contract_simulated_roundtrip(self):
        import json
        from app.github_mcp_bridge import GitHubReadBridge
        bridge=GitHubReadBridge("owner","repo","refs/heads/dev")
        bridge.bind([{"name":"get_file_contents","inputSchema":{"type":"object","properties":{
            k:{} for k in ("owner","repo","ref","path")},"required":["owner","repo","path"]}}])
        calls=[]
        async def invoke(name,args):
            self.assertEqual(args["path"],"file.txt")
            return {"content":[{"type":"text","text":"verified fixture"}]}
        async def infer(req):
            calls.append(req)
            if len(calls)==1:
                return {"status":"completed","output":[{"type":"function_call","name":"get_file_contents",
                    "namespace":"github","status":"completed","call_id":"id","arguments":json.dumps({"path":"file.txt"})}]}
            self.assertIn("verified fixture",req["input"][-1]["output"])
            return {"status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"done"}]}]}
        self.assertEqual(await turn([],"read","model",[{"slug":"model"}],infer,[(bridge,invoke)],lambda *_:True),"done")
        self.assertEqual(len(calls),2)


    def test_restore_selected_and_empty_conversation(self):
        v=Vault()
        a=ConversationBook(v,"a")
        first=a.create("first")
        second=a.create("empty")
        self.assertEqual(ConversationBook(v,"a").selected(),second)
        self.assertEqual(ConversationBook(v,"a").history(second),[])
        a.select(first)
        self.assertEqual(ConversationBook(v,"a").selected(),first)
        self.assertIsNone(ConversationBook(v,"b").selected())

    def test_legacy_book_and_failed_creation(self):
        v=Vault({"host_id":"test","books":{"a":{"old":{"name":"old","messages":[]}}}})
        a=ConversationBook(v,"a")
        self.assertEqual(a.selected(),"old")
        with patch.object(v,"save",side_effect=ProtocolError("save failed")):
            with self.assertRaises(ProtocolError):a.create("not saved")
        self.assertEqual(list(a.chats),["old"])
        self.assertEqual(a.selected(),"old")


    def test_fixed_count_ignores_done_and_early_mode_stops(self):
        from app.siwc_desktop_core import run_sequence
        for early,expected,reason in ((False,3,"limit"),(True,1,"done")):
            saved=[];progress=[]
            result=run_sequence("start",3,early,lambda _:"answer [DONE]",
                lambda p,a:saved.append((p,a)),lambda:False,lambda n,t:progress.append(n))
            self.assertEqual(result,(expected,reason))
            self.assertEqual(len(saved),expected)
            self.assertEqual(progress,list(range(1,expected+1)))
            if not early:self.assertIn("新しい作業を開始せず",saved[1][0])

    def test_sequence_manual_stop_and_error(self):
        from app.siwc_desktop_core import run_sequence
        saved=[]
        result=run_sequence("start",3,False,lambda _:"answer",
            lambda p,a:saved.append(a),lambda:len(saved)==1,lambda *_:None)
        self.assertEqual(result,(1,"stopped"))
        def fail(_):raise ProtocolError("fixture error")
        with self.assertRaises(ProtocolError):
            run_sequence("start",3,False,fail,lambda *_:self.fail("unexpected save"),lambda:False,lambda *_:None)
