import io
import json
import unittest
from unittest.mock import patch
from app.deepseek_provider import *
from app.ai_collaboration import Participant,review_exchange

def response(text="日本語"):
    return {"status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":text}]}],
            "usage":{"input_tokens":12,"output_tokens":37,"input_tokens_details":{"cached_tokens":0},"output_tokens_details":{"reasoning_tokens":0}}}

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def test_key_and_body(self):
        self.assertEqual(normalize_key(" sk-abc123456789 \n"),"sk-abc123456789")
        with self.assertRaises(DeepSeekError):normalize_key("sk-abc\n123456789")
        body=request_body([],"日本語","deepseek-flash")
        self.assertFalse(body["store"]);self.assertTrue(body["stream"])
        self.assertEqual(body["reasoning"]["effort"],"none")
        with self.assertRaises(DeepSeekError):request_body([],"x","unknown")
        with self.assertRaises(DeepSeekError):request_body([],"x","deepseek-flash",max_output=99999)
    def test_utf8_sse_and_usage(self):
        r=response()
        events=[{"type":"response.output_text.delta","delta":"日本語"},{"type":"response.completed","response":r}]
        stream=io.BytesIO("".join("data: "+json.dumps(e,ensure_ascii=False)+"\n\n" for e in events).encode("utf-8"))
        chunks=[]
        self.assertEqual(parse_sse(stream,on_delta=chunks.append),r)
        self.assertEqual(chunks,["日本語"])
        self.assertEqual(answer_text(r),"日本語")
        self.assertEqual(usage_summary(r)["output_tokens"],37)
        self.assertIsNone(usage_summary({}))
        with self.assertRaises(DeepSeekError):parse_sse(io.BytesIO(b""))
    def test_incomplete_and_stop(self):
        r={"status":"incomplete","usage":{"input_tokens":1,"output_tokens":2}}
        e={"type":"response.incomplete","response":r}
        self.assertEqual(parse_sse(io.BytesIO(("data: "+json.dumps(e)+"\n\n").encode())),r)
        with self.assertRaises(DeepSeekError):answer_text(r)
        with self.assertRaises(DeepSeekError):parse_sse(io.BytesIO(b""),stopped=lambda:True)
    async def test_provider_contract(self):
        client=DeepSeekClient("sk-abc123456789");seen=[]
        with patch.object(client,"response",return_value=response()):
            p=DeepSeekProvider(client,before_request=lambda:seen.append("before"),on_response=lambda r:seen.append(r["status"]))
            self.assertEqual(await p.complete([],"x","deepseek-flash",stopped=lambda:False,on_delta=lambda _:None),"日本語")
        self.assertEqual(seen,["before","completed"])
    async def test_review_limits_and_approval(self):
        calls=[]
        async def complete(history,prompt,model,**kwargs):
            calls.append((model,prompt));return "成果"+str(len(calls))
        agents=[Participant("GPT","gpt-test",complete),Participant("DeepSeek","deepseek-flash",complete)]
        records,reason=await review_exchange("課題",agents,approve=lambda *_:True)
        self.assertEqual(reason,"limit");self.assertEqual(len(records),3)
        self.assertIn("成果1",calls[1][1]);self.assertIn("成果2",calls[2][1])
        records,reason=await review_exchange("課題",agents,approve=lambda name,*_:name=="GPT")
        self.assertEqual(len(records),1);self.assertEqual(reason,"approval_denied")
        records,reason=await review_exchange("課題",agents,approve=lambda *_:True,stopped=lambda:True)
        self.assertEqual((records,reason),([],"stopped"))


    def test_cost_range(self):
        from decimal import Decimal
        low,high=estimate_usd("deepseek-flash",usage_summary(response()))
        self.assertEqual(low,Decimal("0.000024"))
        self.assertEqual(high,low*2)
        self.assertIsNone(estimate_usd("unknown",usage_summary(response())))

    async def test_gpt_provider_text_contract(self):
        from app.gpt_collaboration_provider import GPTProvider
        seen=[]
        with patch("app.gpt_collaboration_provider.ensure_session",return_value=object()),patch("app.gpt_collaboration_provider.infer_once",return_value=response()) as infer:
            p=GPTProvider(object(),[{"slug":"gpt-test"}],on_response=lambda r:seen.append(r["status"]))
            self.assertEqual(await p.complete([],"x","gpt-test",stopped=lambda:False,on_delta=lambda _:None),"日本語")
            self.assertFalse(infer.call_args.args[1]["store"])
            self.assertNotIn("tools",infer.call_args.args[1])
        self.assertEqual(seen,["completed"])


    async def test_legacy_transport_no_keyword_arguments(self):
        from app.gpt_collaboration_provider import GPTProvider
        calls=[];deltas=[];reports=[]
        def old_infer(session,request):
            calls.append(request)
            return response()
        with patch("app.gpt_collaboration_provider.ensure_session",return_value=object()),patch("app.gpt_collaboration_provider.infer_once",old_infer):
            p=GPTProvider(object(),[{"slug":"gpt-test"}],on_response=reports.append)
            self.assertEqual(await p.complete([],"x","gpt-test",stopped=lambda:False,on_delta=deltas.append),"日本語")
        self.assertEqual(len(calls),1)
        self.assertEqual(deltas,["日本語"])
        self.assertEqual(len(reports),1)

    async def test_transport_error_is_not_retried(self):
        from app.gpt_collaboration_provider import GPTProvider
        calls=[]
        def new_infer(session,request,on_delta,stopped):
            calls.append(request)
            raise TypeError("fixture")
        with patch("app.gpt_collaboration_provider.ensure_session",return_value=object()),patch("app.gpt_collaboration_provider.infer_once",new_infer):
            p=GPTProvider(object(),[{"slug":"gpt-test"}])
            with self.assertRaises(TypeError):
                await p.complete([],"x","gpt-test",stopped=lambda:False,on_delta=lambda _:None)
        self.assertEqual(len(calls),1)


    async def test_discussion_roles_and_limit(self):
        calls=[]
        async def complete(h,p,m,**kw):
            calls.append((m,p));return "answer"
        agents=[Participant("GPT","gpt-test",complete),Participant("DeepSeek","deepseek-flash",complete)]
        r,reason=await review_exchange("task",agents,approve=lambda *_:True,limit=5,mode="discussion",roles_by_agent={"GPT":"設計","DeepSeek":"検証"})
        self.assertEqual((len(r),reason),(5,"limit"))
        self.assertIn("担当：設計",calls[0][1])
        self.assertIn("担当：検証",calls[1][1])
        self.assertIn("議論をまとめて",calls[-1][1])
        with self.assertRaises(ValueError):await review_exchange("task",agents,approve=lambda *_:True,limit=11)

    async def test_ledger_persistence_and_unknown(self):
        from copy import deepcopy
        from app.collaboration_ledger import Ledger,AccountedParticipant,ReviewArchive
        class Vault:
            def __init__(self):self.s={}
            def load(self):return deepcopy(self.s)
            def save(self,s):self.s=deepcopy(s)
        v=Vault();ledger=Ledger(v)
        client=DeepSeekClient("sk-abc123456789")
        p=DeepSeekProvider(client)
        a=AccountedParticipant("DeepSeek","deepseek-flash",p,ledger)
        with patch.object(client,"response",return_value=response()):
            await a.complete([],"test","deepseek-flash",stopped=lambda:False,on_delta=lambda _:None)
        with patch.object(client,"response",side_effect=DeepSeekError("fixture")):
            with self.assertRaises(DeepSeekError):
                await a.complete([],"test","deepseek-flash",stopped=lambda:False,on_delta=lambda _:None)
        t=list(Ledger(v).totals().values())[0]
        self.assertEqual((t["requests"],t["unknown"],t["input_tokens"],t["output_tokens"]),(2,1,12,37))
        av=Vault();archive=ReviewArchive(av);rid=archive.begin("task","discussion",3)
        archive.append(rid,{"participant":"GPT","role":"draft","output":"answer"})
        archive.finish(rid,"stopped")
        self.assertEqual(ReviewArchive(av).list()[0]["state"],"stopped")
        self.assertEqual(ReviewArchive(av).list()[0]["records"][0]["output"],"answer")


    def test_lab_conversations_restore_and_provider_boundary(self):
        from copy import deepcopy
        from app.collaboration_chats import LabChats
        class Vault:
            def __init__(self):self.state={}
            def load(self):return deepcopy(self.state)
            def save(self,s):self.state=deepcopy(s)
        v=Vault();a=LabChats(v);cid=a.create("chat")
        a.append(cid,[{"role":"user","content":"question","provider":"GPT","model":"gpt","kind":"single"},
                      {"role":"assistant","content":"answer","provider":"GPT","model":"gpt","kind":"single"},
                      {"role":"assistant","content":"peer","provider":"DeepSeek","model":"deepseek-flash","kind":"joint"}])
        a.draft(cid,"draft");b=LabChats(v)
        self.assertEqual(b.selected(),cid)
        self.assertEqual(b.list()[cid]["draft"],"draft")
        self.assertEqual(len(b.history(cid,"GPT","gpt")),2)
        self.assertEqual(b.history(cid,"DeepSeek","deepseek-flash"),[])
        old=b.import_gpt("old",[{"role":"user","content":"old question"},{"role":"assistant","content":"old answer"}])
        self.assertEqual(len(b.list()[old]["messages"]),2)
        self.assertEqual(b.history(old,"GPT","gpt"),[])
        self.assertEqual(len(b.list()[cid]["messages"]),3)
        b.rename(cid,"renamed")
        self.assertEqual(LabChats(v).list()[cid]["name"],"renamed")


    def test_integrated_package(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from zipfile import ZipFile
        from build_integrated_package import build
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.zip";build(p)
            with ZipFile(p) as z:
                self.assertIn("hub_integrated.py",z.namelist())
                self.assertIn("app/integrated_ui.py",z.namelist())
                self.assertFalse(any(n.endswith(".dpapi") for n in z.namelist()))


    def test_integrated_initial_copy_preserves_old_store(self):
        from copy import deepcopy
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from hub_integrated import initialize_history
        class Vault:
            def __init__(self,path,state):
                self.path=path;self.state=deepcopy(state)
            def load(self):return deepcopy(self.state)
            def save(self,state):
                self.state=deepcopy(state);self.path.touch()
        with TemporaryDirectory() as d:
            p=Path(d)
            old=Vault(p/"old",{"books":{"a":{"chat":{"name":"old"}}},"runs":{"r":{"state":"stopped"}}})
            old.path.touch()
            new=Vault(p/"new",{})
            self.assertTrue(initialize_history(old,new))
            self.assertEqual(new.state["books"],old.state["books"])
            self.assertEqual(new.state["runs"]["r"]["state"],"copied_read_only")
            self.assertEqual(old.state["runs"]["r"]["state"],"stopped")
            new.state["books"]["a"]["chat"]["name"]="new"
            self.assertFalse(initialize_history(old,new))
            self.assertEqual(new.state["books"]["a"]["chat"]["name"],"new")


@unittest.skipUnless(__import__("os").name=="nt","Integrated Windows GUI smoke")
class IntegratedGuiTests(unittest.TestCase):
    def test_provider_filter_and_model_selection_preserve_drafts(self):
        import tkinter as tk
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dev_foundation_test import Vault
        from app.foundation_conversations import ConversationBook
        from app.integrated_ui import IntegratedApp
        with TemporaryDirectory() as tmp:
            root=tk.Tk();root.withdraw()
            try:
                v=Vault();v.path=Path(tmp)/"account.dpapi"
                h=Vault()
                def fake_vault(app,name):
                    vault=Vault();vault.path=Path(tmp)/name;return vault
                with patch.object(IntegratedApp,"_vault",fake_vault):
                    app=IntegratedApp(root,v,h)
                root.update()
                app.catalog=[{"slug":"gpt-a","display_name":"GPT A"},{"slug":"gpt-b","display_name":"GPT B"}]
                app.model["values"]=["GPT A","GPT B"]
                app.book=ConversationBook(h,"fixture")
                g=app.book.create("legacy");app.book.update(g,settings={"model":"gpt-b"})
                d=app.book.create("deep");app.book.update(d,settings={"provider":"DeepSeek","model":MODELS[1],"effort":"high"})
                app.reload_sessions()
                self.assertEqual(app.cid,d)
                self.assertEqual(app.dsmodel.get(),MODELS[1])
                self.assertEqual(app.dseffort.get(),"high")
                self.assertEqual(app.model.winfo_manager(),"")
                self.assertEqual(app.dsmodel.winfo_manager(),"pack")
                self.assertTrue(any("[GPT] legacy" in x for x in app.sessions.get(0,"end")))
                app.prompt.insert("1.0","DS draft")
                app.provider_filter.set("GPT");app.reload_sessions()
                self.assertEqual(app.cid,g)
                self.assertEqual(app.model.current(),1)
                self.assertEqual(app.dsmodel.winfo_manager(),"")
                self.assertEqual(app.model.winfo_manager(),"pack")
                app.prompt.insert("1.0","GPT draft")
                app.provider_filter.set("DeepSeek");app.reload_sessions()
                self.assertEqual(app.prompt.get("1.0","end-1c"),"DS draft")
                app.save_model()
                self.assertEqual(app.book.chats[g]["settings"]["model"],"gpt-b")
                app.search.set("not found")
                self.assertIsNone(app.cid)
                self.assertEqual(str(app.send.cget("state")),"disabled")
                app.search.set("")
                self.assertEqual(app.cid,d)
                self.assertEqual(app.prompt.get("1.0","end-1c"),"DS draft")
                app.provider_filter.set("すべて");app.reload_sessions()
                with patch("app.integrated_ui.simpledialog.askstring",return_value="new GPT"):
                    app.new_session()
                self.assertEqual(app.provider(),"GPT")
                self.assertEqual(app.model.current(),0)
                app.provider_filter.set("GPT");app.reload_sessions()
                with patch("app.integrated_ui.simpledialog.askstring",return_value="new DS"):
                    app.new_deepseek()
                self.assertEqual(app.provider(),"DeepSeek")
                self.assertEqual(app.provider_filter.get(),"DeepSeek")
                self.assertEqual(app.book.chats[d]["settings"]["model"],MODELS[1])
                self.assertEqual(app.store.read()["drafts"]["fixture"][g],"GPT draft")
                app.close()
            finally:
                try:root.destroy()
                except tk.TclError:pass
