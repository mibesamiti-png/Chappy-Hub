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
