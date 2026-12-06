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
    def test_response_diagnostic_only_allowlisted_metadata(self):
        from app.deepseek_provider import response_diagnostic
        r={"status":"incomplete","incomplete_details":{"reason":"max_output_tokens","secret":"private"},
           "usage":{"input_tokens":100,"output_tokens":4096},"output":[{"text":"private"}],"id":"private"}
        self.assertEqual(response_diagnostic(r,4096),{"status":"incomplete","incomplete_reason":"max_output_tokens",
                         "requested_output_tokens":4096,"reported_output_tokens":4096})
        r["incomplete_details"]["reason"]="private"
        self.assertEqual(response_diagnostic(r,12288)["incomplete_reason"],"UNKNOWN")
        self.assertNotIn("private",json.dumps(response_diagnostic(r,12288)))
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
                self.assertIn("run_acceptance_candidate.cmd",z.namelist())
                self.assertIn("app/integrated_ui.py",z.namelist())
                self.assertFalse(any(n.endswith(".dpapi") for n in z.namelist()))


    def test_isolated_acceptance_profile_does_not_copy_normal_state(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from hub_integrated import prepare_acceptance_profile
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as d:
            base=Path(d).resolve();local=base/"local";local.mkdir()
            old=local/"ChappyHub";old.mkdir();secret=old/"state.dpapi";secret.write_bytes(b"existing")
            a=base/"candidate-a";a.mkdir();b=base/"candidate-b";b.mkdir()
            first=prepare_acceptance_profile(local,a)
            self.assertTrue(first.is_relative_to(local/"ChappyHubAcceptance"))
            self.assertEqual(list(first.iterdir()),[])
            self.assertEqual(prepare_acceptance_profile(local,a),first)
            self.assertNotEqual(prepare_acceptance_profile(local,b),first)
            self.assertEqual(secret.read_bytes(),b"existing")
            with self.assertRaises(ProtocolError):prepare_acceptance_profile(local,local)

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
                app.refresh_acceptance_setup()
                self.assertEqual(app.acceptance_models(),("gpt-a",MODELS[0]))
                self.assertIn("2件取得済み",app.acceptance_setup_label.get())
                self.assertIn("DeepSeekキー：未入力",app.acceptance_setup_label.get())
                app.acceptance_gpt.current(1);app.acceptance_ds.current(1)
                app.refresh_acceptance_setup()
                self.assertEqual(app.acceptance_models(),("gpt-b",MODELS[1]))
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
                self.assertEqual(app.acceptance_models(),("gpt-b",MODELS[1]))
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


class LocalProjectTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools,register_project
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.store=Store(Vault());self.pid=register_project(self.store,self.root,"fixture")
        self.ws=Workspace(self.root,self.store,self.pid)
        self.local=LocalTools(self.ws,{"send_files":True,"write":True})
        (self.root/"note.txt").write_text("old",encoding="utf-8")
        self.bodies=[];self.approvals=[];self.tools=[]
    def call(self,name,args,cid="call1",status="completed"):
        return {"status":status,"output":[{"type":"function_call","status":"completed","call_id":cid,"name":name,"arguments":json.dumps(args)}],"usage":{"input_tokens":10,"output_tokens":20}}
    def run_turn(self,responses,local=None,approve=None,**kw):
        def send(body):
            self.bodies.append(body)
            return responses.pop(0)
        def allow(name,args):
            self.approvals.append((name,args));return True
        return local_turn([],"edit","deepseek-flash",local or self.local,send,approve or allow,
                          on_tool=lambda:self.tools.append(1),**kw)
    def test_read_write_and_result_pairing(self):
        replies=[self.call("local_read",{"path":"note.txt"}),
                 self.call("local_write",{"path":"note.txt","content":"new"},"call2"),
                 response("done")]
        self.assertEqual(self.run_turn(replies),"done")
        self.assertEqual(len(self.bodies),3);self.assertEqual(len(self.tools),2)
        self.assertEqual(self.ws.read("note.txt"),"new")
        self.assertTrue(all(t["type"]=="function" for t in self.bodies[0]["tools"]))
        self.assertEqual(self.bodies[1]["input"][-1]["call_id"],"call1")
        self.assertIn("old",self.bodies[1]["input"][-1]["output"])
        self.assertEqual(self.bodies[2]["input"][-1]["call_id"],"call2")
        self.assertIn("-old",self.approvals[1][1]["diff"])
        bid=next(iter(self.store.read()["file_backups"]))
        self.ws.undo(bid,lambda *_:True);self.assertEqual(self.ws.read("note.txt"),"old")
    def test_readonly_and_scope_and_refusal(self):
        from app.foundation_projects import LocalTools
        from app.siwc_protocol import ProtocolError
        readonly=LocalTools(self.ws,{"send_files":True,"write":False})
        write=self.call("local_write",{"path":"note.txt","content":"bad"})
        with self.assertRaises(DeepSeekError):self.run_turn([write],local=readonly)
        self.assertNotIn("local_write",[x["name"] for x in self.bodies[-1]["tools"]])
        with self.assertRaises(ProtocolError):self.run_turn([write],approve=lambda *_:False)
        with self.assertRaises(ProtocolError):self.run_turn([self.call("local_read",{"path":"../escape"})])
        self.assertEqual(self.ws.read("note.txt"),"old")
    def test_incomplete_multiple_duplicate_and_limit(self):
        read=self.call("local_read",{"path":"note.txt"})
        multi={"status":"completed","output":read["output"]+read["output"]}
        for bad in [multi,self.call("local_write",{"path":"note.txt","content":"bad"},status="incomplete")]:
            with self.assertRaises(DeepSeekError):self.run_turn([bad])
        self.assertEqual(self.tools,[])
        with self.assertRaises(DeepSeekError):self.run_turn([read,read])
        self.assertEqual(len(self.tools),1)
        with self.assertRaises(DeepSeekError):self.run_turn([read,read],max_calls=1)
        self.assertEqual(self.bodies[-1]["tool_choice"],"none")
        self.assertEqual(len(self.tools),2)
        self.assertEqual(self.ws.read("note.txt"),"old")
    def test_stop_and_disabled_permission(self):
        from app.foundation_projects import LocalTools
        blocked=LocalTools(self.ws,{"send_files":False,"write":True})
        with self.assertRaises(DeepSeekError):self.run_turn([],local=blocked)
        with self.assertRaises(DeepSeekError):self.run_turn([],stopped=lambda:True)
        self.assertEqual(self.bodies,[])
    def test_mkdir_list_and_invalid_arguments(self):
        self.assertEqual(self.run_turn([self.call("local_mkdir",{"path":"sub"}),self.call("local_list",{"query":"sub"},"call2"),response("done")]),"done")
        self.assertTrue((self.root/"sub").is_dir())
        self.assertIn("sub/",self.bodies[-1]["input"][-1]["output"])
        before=len(self.tools)
        with self.assertRaises(DeepSeekError):self.run_turn([self.call("local_read",{"path":123})])
        self.assertEqual(len(self.tools),before)


class GitHubDeepSeekTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.github_mcp_bridge import GitHubReadBridge
        from app.github_repository_tools import RepositoryReadTools
        from dev_github_mcp_bridge_test import SCHEMA
        from dev_github_mcp_repository_test import schemas
        from dev_github_project_write_test import bridge
        self.read=GitHubReadBridge("owner","repo","refs/heads/chappy-work/test");self.read.bind([SCHEMA])
        self.meta=RepositoryReadTools("owner","repo");self.meta.bind(schemas())
        self.write=bridge()
        self.sent=[];self.calls=[];self.approvals=[];self.files={};self.prs=[]
    def reply(self,name,args,cid="call1"):
        return {"status":"completed","output":[{"type":"function_call","status":"completed","call_id":cid,
                "name":name,"arguments":json.dumps(args)}]}
    async def invoke_read(self,name,args):
        self.calls.append((name,args))
        return {"content":[{"type":"text","text":"fixture"}]}
    async def invoke_write(self,name,args):
        from app.github_project_write_tools import blob_sha
        self.calls.append((name,args))
        if name=="read_before":return self.files.get(args["path"])
        if name=="find_pr":return self.prs
        if name=="create_or_update_file":
            self.files[args["path"]]={"content":args["content"],"sha":blob_sha(args["content"])}
            return {}
        if name=="create_pull_request":
            self.prs.append({"number":1,"draft":True,"title":args["title"],"body":args["body"],
                "head":{"ref":args["head"]},"base":{"ref":args["base"]}})
            return {}
        self.fail("unexpected tool")
    async def run_turn(self,replies,write=False,allow=True,local=None,**kwargs):
        def send(body):
            self.sent.append(body);return replies.pop(0)
        def approve(name,args):
            self.approvals.append((name,args));return allow
        readers=[(self.read,self.invoke_read),(self.meta,self.invoke_read)]
        if write:readers.append((self.write,self.invoke_write))
        return await tool_turn([],"work","deepseek-flash",local,send,approve,readers=readers,
                               approve_github=approve,**kwargs)
    async def test_file_and_metadata_read(self):
        self.assertEqual(await self.run_turn([self.reply("get_file_contents",{"path":"README.md"}),
            self.reply("get_pull_request",{"number":8},"call2"),response("done")]),"done")
        self.assertEqual(self.calls[0][1],{"owner":"owner","repo":"repo","ref":"refs/heads/chappy-work/test","path":"README.md"})
        self.assertEqual(self.calls[1][1]["pullNumber"],8)
        self.assertIn("fixture",self.sent[1]["input"][-1]["output"])
        self.assertNotIn("namespace",self.sent[1]["input"][-2])
        self.assertEqual(len(self.sent[0]["tools"]),4)
    async def test_write_and_draft_verified(self):
        self.assertEqual(await self.run_turn([self.reply("write_project_file",{"path":"a.txt","content":"x","message":"test"}),
            self.reply("create_draft_pr",{"title":"test","body":"body"},"call2"),response("done")],write=True),"done")
        self.assertEqual(self.files["a.txt"]["content"],"x")
        self.assertTrue(self.prs[0]["draft"])
        self.assertTrue(json.loads(self.sent[-1]["input"][-1]["output"])["verified"])
        self.assertEqual([x[0] for x in self.approvals],["WRITE FILE","CREATE DRAFT PR"])
        self.assertEqual(self.approvals[0][1]["branch"],"chappy-work/test")
    async def test_reject_write_readonly_scope_and_denial(self):
        from app.siwc_protocol import ProtocolError
        write=self.reply("write_project_file",{"path":"a.txt","content":"x","message":"test"})
        with self.assertRaises(DeepSeekError):await self.run_turn([write])
        with self.assertRaises(DeepSeekError):await self.run_turn([self.reply("get_pull_request",{"number":True})])
        with self.assertRaises(DeepSeekError):await self.run_turn([self.reply("get_file_contents",{"path":"x","owner":"other"})])
        with self.assertRaises(ProtocolError):await self.run_turn([write],write=True,allow=False)
        self.assertEqual(self.files,{})
        self.assertEqual([x[0] for x in self.calls],["read_before"])
    async def test_local_and_remote_share_call_limit(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools,register_project
        with TemporaryDirectory() as d:
            root=Path(d).resolve();store=Store(Vault());pid=register_project(store,root,"fixture")
            local=LocalTools(Workspace(root,store,pid),{"send_files":True,"write":True})
            self.assertEqual(await self.run_turn([self.reply("local_mkdir",{"path":"sub"}),
                self.reply("list_issues",{},"call2"),response("done")],local=local,max_calls=2),"done")
            self.assertTrue((root/"sub").is_dir())
            self.assertEqual(self.sent[-1]["tool_choice"],"none")
            self.assertEqual(len(self.sent[0]["tools"]),8)


class SharedReviewTests(unittest.TestCase):
    def fixture(self,turns=3,requests=3):
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant
        self.store=Store(Vault());self.runtime=Runtime(self.store,"joint","",Budget(
            turns=turns,requests=requests,interval=0,early_done=False),Control())
        self.prompts=[];self.commits=[];self.approvals=[]
        def agent(name):
            async def complete(history,prompt,model,**kw):
                self.assertEqual(history,[])
                self.runtime.before_request()
                self.prompts.append((name,prompt))
                self.runtime.on_response({"usage":{"input_tokens":2,"output_tokens":3}})
                return name+" output"
            return Participant(name,name+" model",complete)
        self.agents=[agent("GPT"),agent("DeepSeek")]
    def run_review(self,allow=lambda *_:True):
        from app.ai_collaboration import run_shared_review
        def approve(*args):
            self.approvals.append(args);return allow(*args)
        run_shared_review(self.runtime,"fixture",self.agents,approve=approve,
                          commit=lambda record,index:self.commits.append((record,index)),
                          roles={"GPT":"設計","DeepSeek":"検証"})
    def test_shared_runtime_handoff_and_budget(self):
        self.fixture();self.run_review()
        state=self.store.read();r=state["runs"][self.runtime.id]
        self.assertEqual((r["state"],r["turns"],r["requests"],r["input_tokens"],r["output_tokens"]),("completed",3,3,6,9))
        self.assertEqual([x[0] for x in self.prompts],["GPT","DeepSeek","GPT"])
        self.assertIn("GPT output",self.prompts[1][1]);self.assertIn("担当：検証",self.prompts[1][1])
        self.assertEqual(len(r["joint_records"]),3)
        self.assertEqual(len(self.commits),3)
        self.assertEqual(next(iter(state["usage_daily"].values()))["requests"],3)
    def test_shared_cap_keeps_partial_and_no_retry(self):
        from app.siwc_protocol import ProtocolError
        self.fixture();self.store.change(lambda s:s.update(usage_limits={"daily_requests":1}))
        with self.assertRaises(ProtocolError):self.run_review()
        r=self.store.read()["runs"][self.runtime.id]
        self.assertEqual((r["state"],r["turns"],r["requests"]),("needs_review",1,1))
        self.assertEqual(len(r["joint_records"]),1)
        self.assertEqual(len(self.commits),1)
        self.assertEqual(len(self.prompts),1)
    def test_denied_next_response_preserves_first(self):
        from app.siwc_protocol import ProtocolError
        self.fixture()
        with self.assertRaises(ProtocolError):self.run_review(lambda name,*_:name=="GPT")
        r=self.store.read()["runs"][self.runtime.id]
        self.assertEqual((r["state"],r["requests"],r["turns"]),("stopped",1,1))
        self.assertEqual(len(r["joint_records"]),1)
    def test_gpt_before_request_hook(self):
        import asyncio
        from app.gpt_collaboration_provider import GPTProvider
        order=[]
        def infer(*args,**kwargs):order.append("infer");return response()
        with patch("app.gpt_collaboration_provider.ensure_session",return_value=object()),patch("app.gpt_collaboration_provider.infer_once",infer):
            p=GPTProvider(object(),[{"slug":"gpt-test"}],before_request=lambda:order.append("reserve"),
                          on_response=lambda r:order.append("report"))
            asyncio.run(p.complete([],"task","gpt-test",stopped=lambda:False,on_delta=lambda _:None))
        self.assertEqual(order,["reserve","infer","report"])


class JointDevelopmentTests(unittest.TestCase):
    def test_three_stages_real_local_file_and_readonly_guards(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,register_project
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant,run_shared_review,stage_tools
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();store=Store(Vault());pid=register_project(store,root,"fixture")
            ws=Workspace(root,store,pid)
            runtime=Runtime(store,"joint",pid,Budget(turns=3,requests=6,interval=0,early_done=False),Control())
            observed=[];commits=[]
            async def complete(history,prompt,model,**kw):
                index=runtime.data["turns"]
                local,base=stage_tools(runtime,ws,{"send_files":True,"write":True},"main")
                observed.append((model,index,base,prompt))
                runtime.before_request()
                runtime.on_response({"usage":{"input_tokens":1,"output_tokens":2}})
                write={"name":"local_write","call_id":"fixture","arguments":json.dumps({"path":"result.txt","content":"done"})}
                if index==1:
                    runtime.on_tool();local.execute(write,lambda *_:True)
                    return "result.txt created"
                with self.assertRaises(ProtocolError):local.execute(write,lambda *_:True)
                self.assertNotIn("local_write",[x["name"] for x in local.definition()["tools"]])
                if index==2:
                    read={"name":"local_read","call_id":"read","arguments":json.dumps({"path":"result.txt"})}
                    runtime.on_tool();self.assertIn("done",local.execute(read,lambda *_:True)["output"])
                return "reviewed" if index==2 else "plan"
            agents=[Participant("GPT","gpt",complete),Participant("DeepSeek","ds",complete)]
            run_shared_review(runtime,"fixture",agents,approve=lambda *_:True,
                commit=lambda rec,i:commits.append(rec),mode="development")
            self.assertEqual([(x[0],x[1],x[2]) for x in observed],[("gpt",0,None),("ds",1,"main"),("gpt",2,None)])
            self.assertIn("plan",observed[1][3]);self.assertIn("result.txt created",observed[2][3])
            self.assertEqual(ws.read("result.txt"),"done")
            self.assertEqual(runtime.data["state"],"completed")
            self.assertEqual(runtime.data["tools"],2)
            self.assertEqual(len(commits),3)
    def test_development_requires_three_stages(self):
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant,run_shared_review
        from app.siwc_protocol import ProtocolError
        r=Runtime(Store(Vault()),"joint","",Budget(turns=4,early_done=False),Control())
        with self.assertRaises(ProtocolError):
            run_shared_review(r,"fixture",[Participant("GPT","g",None),Participant("DeepSeek","d",None)],
                              approve=lambda *_:True,commit=lambda *_:None,mode="development")
    def test_gpt_exact_request_approval_precedes_inference(self):
        import asyncio
        from app.siwc_desktop_core import live_turn
        from app.siwc_protocol import ProtocolError
        with patch("app.siwc_desktop_core.infer_once") as infer,patch("app.siwc_desktop_core.ensure_session") as session:
            with self.assertRaises(ProtocolError):
                asyncio.run(live_turn(None,[],"fixture","g",[{"slug":"g"}],None,lambda *_:True,lambda:False,
                    approve_request=lambda body:False))
            infer.assert_not_called();session.assert_not_called()
            seen=[]
            def approved(body):seen.append(body);return True
            infer.return_value=response("ok")
            self.assertEqual(asyncio.run(live_turn(None,[],"fixture","g",[{"slug":"g"}],None,lambda *_:True,lambda:False,
                    approve_request=approved)),"ok")
            self.assertEqual(seen[0]["input"][-1]["content"],"fixture")
            infer.assert_called_once()


class IntegratedUpdateTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app import integrated_update as update
        self.update=update;self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();(self.root/"app").mkdir()
        self.old=b"old=1\\n".replace(b"\\n",b"\n");self.new=b"new=2\n"
        for n in update.UPDATE_FILES:(self.root/n).write_bytes(self.old)
        (self.root/update.VERSION).write_text("1\n")
        (self.root/"foundation_version.txt").write_text("99\n")
        self.manifest={"channel":update.CHANNEL,"revision":2,"commit":"a"*40,
            "files":{n:hashlib.sha256(self.new).hexdigest() for n in update.UPDATE_FILES},"notes":"fixture"}
        self.calls=[]
    def reader(self,url,limit):
        self.calls.append(url)
        if url==self.update.MANIFEST_URL:return json.dumps(self.manifest).encode()
        self.assertTrue(url.startswith(self.update.BASE+"a"*40+"/"))
        return self.new
    def test_integrated_update_and_no_downgrade(self):
        u=self.update;old,m=u.check(self.root,self.reader);self.assertEqual(old,1)
        self.assertTrue(u.apply(self.root,m["manifest_hash"],self.reader))
        self.assertEqual((self.root/u.VERSION).read_text().strip(),"2")
        self.assertEqual((self.root/"foundation_version.txt").read_text().strip(),"99")
        self.assertFalse(u.apply(self.root,m["manifest_hash"],self.reader))
        self.assertTrue((self.root/u.BACKUP).is_file())
    def test_channel_bootstrap_and_missing_marker_rejected(self):
        u=self.update
        self.manifest["channel"]="chappy-work/foundation-20261129"
        with self.assertRaises(ValueError):u.check(self.root,self.reader)
        self.manifest["channel"]=u.CHANNEL
        self.manifest["files"]["app/integrated_update.py"]="a"*64
        with self.assertRaises(ValueError):u.check(self.root,self.reader)
        del self.manifest["files"]["app/integrated_update.py"]
        (self.root/u.VERSION).unlink()
        with self.assertRaises(ValueError):u.check(self.root,self.reader)
    def test_hash_and_manifest_change_fail_closed(self):
        u=self.update;_,m=u.check(self.root,self.reader)
        self.manifest["notes"]="different"
        with self.assertRaises(ValueError):u.apply(self.root,m["manifest_hash"],self.reader)
        self.manifest["files"][u.UPDATE_FILES[0]]="0"*64
        _,m=u.check(self.root,self.reader)
        with self.assertRaises(ValueError):u.apply(self.root,m["manifest_hash"],self.reader)
        self.assertEqual((self.root/u.UPDATE_FILES[0]).read_bytes(),self.old)
    def test_rollback_and_interrupted_recovery(self):
        from hub_update_transaction import atomic_write
        u=self.update;_,m=u.check(self.root,self.reader)
        def fail(p,data):
            atomic_write(p,data)
            raise OSError("fixture")
        with self.assertRaises(OSError):u.apply(self.root,m["manifest_hash"],self.reader,fail)
        self.assertEqual((self.root/u.UPDATE_FILES[0]).read_bytes(),self.old)
        def crash(p,data):
            atomic_write(p,data)
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):u.apply(self.root,m["manifest_hash"],self.reader,crash)
        self.assertTrue(u.recover(self.root))
        self.assertEqual((self.root/u.UPDATE_FILES[0]).read_bytes(),self.old)
    def test_acceptance_update_channel_isolation(self):
        u=self.update
        marker=self.root/u.ACCEPTANCE_MARKER
        marker.write_bytes(u.ACCEPTANCE_MARKER_BYTES)
        self.assertEqual(u.launch_channel(self.root,True),u.ACCEPTANCE_CHANNEL)
        with self.assertRaises(ValueError):u.launch_channel(self.root,False)
        calls=[]
        def reader(url,limit):
            calls.append(url)
            if url==u.ACCEPTANCE_MANIFEST_URL:return json.dumps(self.manifest).encode()
            self.assertTrue(url.startswith(u.BASE+"a"*40+"/"))
            return self.new
        with self.assertRaises(ValueError):u.check(self.root,reader)
        self.manifest["channel"]=u.ACCEPTANCE_CHANNEL
        old,m=u.check(self.root,reader);self.assertEqual(old,1)
        with self.assertRaises(ValueError):u.apply(self.root,m["manifest_hash"],reader,channel=u.CHANNEL)
        self.assertTrue(u.apply(self.root,m["manifest_hash"],reader,channel=u.ACCEPTANCE_CHANNEL))
        self.assertNotIn(u.MANIFEST_URL,calls)
        self.assertEqual(marker.read_bytes(),u.ACCEPTANCE_MARKER_BYTES)
        marker.write_bytes(b"invalid")
        with self.assertRaises(ValueError):u.check(self.root,reader)

    def test_package_channel_isolation(self):
        from pathlib import Path
        from zipfile import ZipFile
        from build_integrated_package import build
        p=Path(self.tmp.name)/"package.zip";build(p)
        with ZipFile(p) as z:
            self.assertIn("integrated_update_helper.py",z.namelist())
            self.assertIn("integrated_version.txt",z.namelist())
            self.assertNotIn("foundation_update_helper.py",z.namelist())
            self.assertNotIn("foundation-update-manifest.json",z.namelist())
            self.assertNotIn(self.update.ACCEPTANCE_MARKER,z.namelist())
        from build_integrated_package import ROOT
        import hashlib
        u=self.update
        m=dict(self.manifest,channel=u.ACCEPTANCE_CHANNEL,revision=39,
            files={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in u.UPDATE_FILES})
        with self.assertRaises(ValueError):build(p,acceptance_updates=True)
        bad=dict(m,files=dict(m["files"]));bad["files"][u.UPDATE_FILES[0]]="0"*64
        with self.assertRaises(ValueError):build(p,acceptance_updates=True,acceptance_manifest=bad)
        build(p,acceptance_updates=True,acceptance_manifest=m)
        with ZipFile(p) as z:
            self.assertEqual(z.read(u.ACCEPTANCE_MARKER),u.ACCEPTANCE_MARKER_BYTES)
            self.assertEqual(z.read(u.VERSION),b"39\n")
            self.assertTrue(all(hashlib.sha256(z.read(n)).hexdigest()==m["files"][n] for n in u.UPDATE_FILES))


class IsolatedPythonTests(unittest.TestCase):
    def fixture(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app.foundation_python import IsolatedPython
        d=TemporaryDirectory();self.addCleanup(d.cleanup)
        path=Path(d.name)/"docker";path.touch()
        return IsolatedPython(str(path),"sha256:"+"a"*64)
    def test_command_has_no_mount_or_network_or_host_python(self):
        runner=self.fixture();args=runner.create_args("fixture")
        for flag,value in (("--network","none"),("--cap-drop","ALL"),("--user","65534:65534"),("--pull","never"),("--pids-limit","32")):
            self.assertEqual(args[args.index(flag)+1],value)
        self.assertNotIn("--privileged",args);self.assertNotIn("--volume",args);self.assertNotIn("--mount",args)
        self.assertIn("--read-only",args)
        self.assertEqual(args[-5:],("-I","-S","-B","-u","-"))
    def test_local_engine_selection_is_read_only_and_pinned(self):
        from app.siwc_protocol import ProtocolError
        from app.foundation_python import IsolationSession
        runner=self.fixture()
        info=b'{"OSType":"linux","MemoryLimit":true,"SwapLimit":true,"CpuCfsQuota":true,"PidsLimit":true,"SecurityOptions":["seccomp"]}'
        with patch("app.foundation_python.os.name","nt"),patch.object(runner,"_control",side_effect=[ProtocolError("missing"),info]) as ctl:
            self.assertEqual(runner.select_local_engine(),"npipe:////./pipe/dockerDesktopLinuxEngine")
            self.assertEqual(ctl.call_count,2)
            self.assertTrue(all(c.args==("info","--format","{{json .}}") for c in ctl.call_args_list))
        self.assertEqual(runner._cmd("image","inspect",runner.image)[2],"npipe:////./pipe/dockerDesktopLinuxEngine")
        self.assertEqual(IsolationSession.identity(runner)[1],runner.host)
        with patch("app.foundation_python.os.name","nt"),patch.object(runner,"_control",return_value=b'{"OSType":"windows"}') as ctl:
            with self.assertRaises(ProtocolError):runner.select_local_engine()
            self.assertEqual(ctl.call_count,1)
        with patch("app.foundation_python.os.name","nt"),patch.object(runner,"_control",side_effect=ProtocolError("missing")) as ctl:
            with self.assertRaisesRegex(ProtocolError,"ローカルDocker"):runner.select_local_engine()
            self.assertEqual(ctl.call_count,2)
    def test_preflight_rejects_nonlinux_and_unlimited_engine(self):
        from app.siwc_protocol import ProtocolError
        runner=self.fixture()
        with patch.object(runner,"_control",return_value=b'{"OSType":"windows"}'):
            with self.assertRaises(ProtocolError):runner.preflight()
        with patch.object(runner,"_control",return_value=b'{"OSType":"linux","MemoryLimit":false}'):
            with self.assertRaises(ProtocolError):runner.preflight()
    def test_unapproved_never_contacts_docker(self):
        from app.siwc_protocol import ProtocolError
        runner=self.fixture()
        with patch.object(runner,"_control") as control:
            with self.assertRaises(ProtocolError):runner.run("print(1)",approve=lambda *_:False,stopped=lambda:False)
            control.assert_not_called()
    def test_container_inspect_refuses_unverified_configuration(self):
        from app.siwc_protocol import ProtocolError
        runner=self.fixture()
        with self.assertRaises(ProtocolError):runner.verify({"HostConfig":{"Privileged":True}})
    @unittest.skipUnless(__import__("os").environ.get("CHAPPY_DOCKER_TEST_IMAGE"),"requires trusted local Docker image")
    def test_real_isolation(self):
        import os,shutil
        from app.foundation_python import IsolatedPython
        r=IsolatedPython(shutil.which("docker"),os.environ["CHAPPY_DOCKER_TEST_IMAGE"])
        source="""import os,socket
assert os.getuid()==65534
assert not os.path.exists('/var/run/docker.sock')
assert not os.path.exists('/run/desktop/mnt/host')
try:
    open('/probe','w')
except OSError:
    pass
else:
    raise AssertionError('root writable')
try:
    socket.create_connection(('192.0.2.1',80),0.2)
except OSError:
    pass
else:
    raise AssertionError('network available')
print('isolated fixture OK')
"""
        result=r.run(source,approve=lambda *_:True,stopped=lambda:False)
        self.assertEqual(result["exit_code"],0,result)
        self.assertIn("isolated fixture OK",result["stdout"])
        result=r.run("raise ValueError('fixture')",approve=lambda *_:True,stopped=lambda:False)
        self.assertNotEqual(result["exit_code"],0)
        self.assertIn("ValueError: fixture",result["stderr"])
        result=r.run("while True: pass",approve=lambda *_:True,stopped=lambda:False,timeout=2)
        self.assertEqual(result["reason"],"timeout")
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from app.foundation_python import IsolationSession
        from app.foundation_projects import Workspace
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        from app.ai_collaboration import measure_development_objective
        session=IsolationSession();self.assertTrue(session.qualify(r)["qualified"])
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            job={"objective_path":"sample-run.py","before_sha256":None,"objective":{"kind":"python_stdout","stdout":"10\n"}}
            (root/"sample-run.py").write_text("print(sum([2,3,5]))",encoding="utf-8")
            execute=lambda source:session.execute(r,source,approve=lambda *_:True,stopped=lambda:False)
            actual=measure_development_objective(ws,job,execute_python=execute)
            self.assertTrue(actual["passed"],actual);self.assertTrue(actual["code_executed"])
            (root/"sample-run.py").write_text("print(9)",encoding="utf-8")
            self.assertFalse(measure_development_objective(ws,job,execute_python=execute)["passed"])
        from app.foundation_python import run_debug_loop,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,FixedDebugApproval
        from app.foundation_runtime import Runtime,Budget,Control
        rt=Runtime(Store(Vault()),"debug-docker","",Budget(turns=2,requests=2,tools=2,early_done=False,interval=0),Control())
        def repair(prompt):
            self.assertIn("NameError",prompt);rt.before_request();rt.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
            return json.dumps({"source":"print(sum([2,3,5]))"})
        gate=FixedDebugApproval(rt,session,r)
        result=run_debug_loop(rt,session,r,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,repair,gate)
        self.assertTrue(result["success"],result);self.assertEqual(len(result["records"]),2)
        self.assertEqual(rt.data["requests"],1);self.assertEqual(len(gate.actions),3)
        self.assertNotEqual(result["records"][0]["exit_code"],0);self.assertEqual(result["records"][1]["stdout"],"10\n")


class IsolationGateTests(unittest.TestCase):
    def runner(self):
        from types import SimpleNamespace
        return SimpleNamespace(docker="trusted-docker",host="local",image="sha256:"+"a"*64,
                               run=__import__("unittest.mock",fromlist=["Mock"]).Mock())
    def test_fixed_qualification_then_execute_and_invalidate(self):
        from app.foundation_python import IsolationSession
        from app.siwc_protocol import ProtocolError
        runner=self.runner();session=IsolationSession()
        with self.assertRaises(ProtocolError):session.execute(runner,"print(1)")
        runner.run.assert_not_called()
        runner.run.side_effect=[
            {"reason":"exit","exit_code":0,"stdout":"CHAPPY_ISOLATION_OK"},
            {"reason":"exit","exit_code":1,"stderr":"ValueError: CHAPPY_FIXTURE"},
            {"reason":"timeout","exit_code":137},
            {"reason":"exit","exit_code":0,"stdout":"1"}]
        self.assertTrue(session.qualify(runner)["qualified"])
        self.assertEqual(session.execute(runner,"print(1)")["stdout"],"1")
        runner.image="sha256:"+"b"*64
        self.assertFalse(session.ready(runner))
        with self.assertRaises(ProtocolError):session.execute(runner,"print(2)")
    def test_failure_and_stop_never_unlock(self):
        from app.foundation_python import IsolationSession
        from app.siwc_protocol import ProtocolError
        runner=self.runner();session=IsolationSession()
        runner.run.return_value={"reason":"exit","exit_code":0,"stdout":"unexpected"}
        with self.assertRaises(ProtocolError):session.qualify(runner)
        self.assertFalse(session.ready(runner))
        runner.run.reset_mock()
        with self.assertRaises(ProtocolError):session.qualify(runner,stopped=lambda:True)
        runner.run.assert_not_called()
    def test_runtime_error_revokes_qualification(self):
        from app.foundation_python import IsolationSession
        from app.siwc_protocol import ProtocolError
        runner=self.runner();session=IsolationSession()
        with patch("app.foundation_python.qualify_isolated_python",return_value={"qualified":True}):
            session.qualify(runner)
        runner.run.side_effect=ProtocolError("cleanup unknown")
        with self.assertRaises(ProtocolError):session.execute(runner,"print(1)")
        self.assertFalse(session.ready(runner))


class LocalValidationRunnerTests(unittest.TestCase):
    def test_package_identity_and_test_files(self):
        from local_validation import source_identity,SUITES
        from build_integrated_package import package_names
        data=source_identity()
        self.assertEqual(len(data["package_sha256"]),64)
        for name in SUITES:self.assertIn(name+".py",package_names())
        self.assertIn("run_local_validation.cmd",package_names())
    def test_clean_environment_and_explicit_legacy_exclusions(self):
        import os
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from local_validation import clean_env,LEGACY_ONLY
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{"DEEPSEEK_API_KEY":"fixture-secret","GITHUB_TOKEN":"fixture-secret","CHAPPY_DOCKER_TEST_IMAGE":"unapproved"}):
            env=clean_env(Path(tmp))
            self.assertNotIn("DEEPSEEK_API_KEY",env);self.assertNotIn("GITHUB_TOKEN",env)
            self.assertNotIn("CHAPPY_DOCKER_TEST_IMAGE",env)
            self.assertEqual(len(LEGACY_ONLY),2)


class DebugLoopTests(unittest.TestCase):
    def fixture(self,outputs,turns=3):
        import hashlib
        from types import SimpleNamespace
        from app.foundation_runtime import Budget,Control,Runtime
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        from app.foundation_python import IsolationSession
        self.runtime=Runtime(Store(Vault()),"debug","",Budget(turns=turns,requests=turns,tools=turns,
                             early_done=False,interval=0),Control())
        self.runs=[];self.repairs=[];self.approvals=[]
        def run(source,**kw):
            self.runs.append(source)
            data=dict(outputs.pop(0))
            return dict(data,source_sha256=hashlib.sha256(source.encode()).hexdigest())
        self.runner=SimpleNamespace(docker="fixture",host="fixture",image="fixture",run=run)
        self.session=IsolationSession()
        with patch("app.foundation_python.qualify_isolated_python",return_value={"qualified":True}):
            self.session.qualify(self.runner)
    def result(self,stdout="",stderr="",code=0,reason="exit"):
        return dict(stdout=stdout,stderr=stderr,exit_code=code,reason=reason)
    def run_loop(self,repair="print(6)",allow=lambda *_:True):
        from app.foundation_python import run_debug_loop
        def fix(prompt):
            self.repairs.append(prompt);self.runtime.before_request()
            self.runtime.on_response({"usage":{"input_tokens":10,"output_tokens":5}})
            return json.dumps({"source":repair})
        def approve(*args):self.approvals.append(args);return allow(*args)
        return run_debug_loop(self.runtime,self.session,self.runner,"print(3)","6\n","fixture",fix,approve)
    def test_error_repair_success_and_actual_output(self):
        self.fixture([self.result(stderr="NameError",code=1),self.result(stdout="6\n")])
        result=self.run_loop()
        self.assertTrue(result["success"]);self.assertEqual(result["state"],"completed")
        self.assertEqual(self.runs,["print(3)","print(6)"])
        self.assertIn("NameError",self.repairs[0]);self.assertEqual(len(self.approvals),3)
        self.assertEqual(self.runtime.data["requests"],1);self.assertEqual(self.runtime.data["tools"],2)
        self.assertEqual(len(self.runtime.data["debug_records"]),2)
    def test_fixed_debug_approval_scope_and_stop(self):
        from app.foundation_python import FixedDebugApproval, fixed_repair_allowed,run_debug_loop,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK
        self.fixture([self.result(stderr="NameError: missing_value",code=1),self.result(stdout="10\n")],turns=2)
        gate=FixedDebugApproval(self.runtime,self.session,self.runner)
        self.assertFalse(gate("AI修正送信",{"prompt":"not authorized"}))
        def fix(prompt):
            self.runtime.before_request();self.runtime.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
            return json.dumps({"source":"print(sum([2,3,5]))"})
        result=run_debug_loop(self.runtime,self.session,self.runner,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,fix,gate)
        self.assertTrue(result["success"]);self.assertEqual(len(gate.actions),3)
        self.assertFalse(gate("隔離実行",{}))
        for bad in ("print(10)","import os;print(2+3+5)","print(sum([2,3,6]))","print(sum([2,3,5]),file=x)","print(eval('2+3+5'))"):
            self.assertFalse(fixed_repair_allowed(bad))
        self.assertTrue(fixed_repair_allowed("print(5+3+2)"))
        self.assertTrue(fixed_repair_allowed("print(sum((2,3,5)))"))
        self.runtime.control.stop.set()
        self.assertFalse(FixedDebugApproval(self.runtime,self.session,self.runner)("隔離実行",{}))
    def test_fixed_debug_approval_refuses_unscoped_repair(self):
        from app.foundation_python import FixedDebugApproval,run_debug_loop,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK
        from app.siwc_protocol import ProtocolError
        self.fixture([self.result(stderr="NameError",code=1)],turns=2)
        gate=FixedDebugApproval(self.runtime,self.session,self.runner)
        def fix(prompt):
            self.runtime.before_request();self.runtime.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
            return json.dumps({"source":"import os;print(10)"})
        with self.assertRaises(ProtocolError):
            run_debug_loop(self.runtime,self.session,self.runner,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,fix,gate)
        self.assertEqual(len(self.runs),1);self.assertEqual(len(gate.actions),2)
    def test_fixed_debug_receipt_rejects_unmeasured_or_unknown_usage(self):
        from app.foundation_python import debug_acceptance_receipt,DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_TASK
        import hashlib
        def record(src,n,code,out,err,match):
            return dict(source=src,source_sha256=hashlib.sha256(src.encode()).hexdigest(),attempt=n,exit_code=code,
                        stdout=out,stderr=err,reason="exit",expected_match=match)
        rid="a"*32
        run=dict(debug_records=[record(DEBUG_ACCEPTANCE_SOURCE,1,1,"","NameError",False),
            record("print(sum([2,3,5]))",2,0,"10\n","",True)],debug_request_ids=[rid],
            debug_acceptance_qualification={"qualified":True,"backend":"docker-linux","checks":[{"check":x,"passed":True} for x in ("uid/root/network","exception","timeout")]},
            debug_provider="GPT",model="g",requests=1,usage_missing=0,input_tokens=2,output_tokens=3,state="completed",
            debug_expected="10\n",debug_task=DEBUG_ACCEPTANCE_TASK,tools=2,turns=2)
        ledger={rid:{"provider":"GPT","model":"g","state":"reported","usage":{"input_tokens":2,"output_tokens":3}}}
        self.assertEqual(debug_acceptance_receipt(run,ledger)["status"],"PASS_LIMITED")
        from app.foundation_interfaces import local_acceptance_summary
        fixed=dict(run,provider="Debug",debug_acceptance_host_os="nt",
            fixed_debug_approved_actions=["隔離実行","AI修正送信","隔離実行"])
        fixed["debug_acceptance"]=debug_acceptance_receipt(fixed,ledger)
        state={"runs":{"private-run":fixed}}
        self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["windows_debug"]["recorded"],1)
        self.assertNotIn("private-run",str(local_acceptance_summary(state,ledger)))
        fixed["debug_acceptance"]["automatic_actions"]=2
        self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["windows_debug"]["not_verified"],1)
        fixed["debug_acceptance"]=debug_acceptance_receipt(fixed,ledger)
        self.assertEqual(local_acceptance_summary(state,{})["routes"]["windows_debug"]["not_verified"],1)
        self.assertEqual(debug_acceptance_receipt(run,{})["status"],"NOT_VERIFIED")
        run["debug_records"][1]["stdout"]="9\n"
        self.assertEqual(debug_acceptance_receipt(run,ledger)["status"],"NOT_VERIFIED")
    def test_exit_zero_wrong_output_not_success(self):
        self.fixture([self.result(stdout="3\n"),self.result(stdout="5\n")],turns=2)
        result=self.run_loop()
        self.assertFalse(result["success"]);self.assertEqual(result["state"],"budget_reached")
    def test_timeout_stops_without_repair(self):
        self.fixture([self.result(code=137,reason="timeout")])
        result=self.run_loop()
        self.assertFalse(result["success"]);self.assertEqual(result["state"],"stopped")
        self.assertEqual(self.repairs,[])
    def test_denied_repair_preserves_first_record(self):
        from app.siwc_protocol import ProtocolError
        self.fixture([self.result(stderr="fixture",code=1)])
        with self.assertRaises(ProtocolError):self.run_loop(allow=lambda name,*_:name!="AI修正送信")
        self.assertEqual(len(self.runtime.data["debug_records"]),1);self.assertEqual(self.repairs,[])
    def test_invalid_or_duplicate_response_refused(self):
        from app.foundation_python import parse_debug_source
        from app.siwc_protocol import ProtocolError
        for bad in ('print(1)','{"source":"x","source":"y"}','{"source":"x","command":"echo"}'):
            with self.assertRaises(ProtocolError):parse_debug_source(bad)
        self.assertEqual(parse_debug_source('{"source":"print(1)"}'),"print(1)")
    def test_identical_repair_never_reexecuted(self):
        from app.siwc_protocol import ProtocolError
        self.fixture([self.result(code=1)])
        with self.assertRaises(ProtocolError):self.run_loop(repair="print(3)")
        self.assertEqual(len(self.runs),1)


class LiveFixtureEvidenceTests(unittest.TestCase):
    def test_exact_operations_and_actual_file_proof(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from types import SimpleNamespace
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import LiveFixtureTools,live_fixture_result
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();store=Store(Vault());ws=Workspace(root,store,"fixture")
            marker="CHAPPY_FIXTURE_TEST";(root/"seed.txt").write_text(marker,encoding="utf-8")
            events=[]
            def tool(index):return LiveFixtureTools(LocalTools(ws,{"send_files":True,"write":index==1}),index,marker,events)
            def call(name,args):return {"name":name,"call_id":"fixture","arguments":json.dumps(args)}
            approve=lambda *_:True
            with self.assertRaises(ProtocolError):tool(0).execute(call("local_read",{"path":"other.txt"}),approve)
            tool(0).execute(call("local_read",{"path":"seed.txt"}),approve)
            with self.assertRaises(ProtocolError):tool(1).execute(call("local_write",{"path":"result.txt","content":"wrong"}),approve)
            tool(1).execute(call("local_write",{"path":"result.txt","content":marker}),approve)
            runtime=SimpleNamespace(data={"state":"completed","joint_records":[{"participant":x} for x in ("GPT","DeepSeek","GPT")],
                                          "requests":6,"usage_missing":0})
            self.assertEqual(live_fixture_result(runtime,ws,marker,events)["status"],"NOT_VERIFIED")
            tool(2).execute(call("local_read",{"path":"result.txt"}),approve)
            self.assertEqual(live_fixture_result(runtime,ws,marker,events)["status"],"PASS")
            (root/"result.txt").write_text("wrong",encoding="utf-8")
            self.assertEqual(live_fixture_result(runtime,ws,marker,events)["status"],"NOT_VERIFIED")
    def test_provider_claims_are_not_evidence(self):
        from types import SimpleNamespace
        from app.ai_collaboration import live_fixture_result
        runtime=SimpleNamespace(data={"state":"completed","joint_records":[{"participant":x} for x in ("GPT","DeepSeek","GPT")],
                                      "requests":3,"usage_missing":0})
        ws=SimpleNamespace(read=lambda _: "marker")
        self.assertEqual(live_fixture_result(runtime,ws,"marker",[])["status"],"NOT_VERIFIED")


class JobBatchTests(unittest.TestCase):
    def test_plan_strict_and_pinned_fetch(self):
        import hashlib,base64
        from app.ai_collaboration import validate_batch_plan
        from app.github_project_write_tools import fetch_batch_plan,blob_sha
        from app.siwc_protocol import ProtocolError
        plan={"schema":"chappy-jobs-v1","id":"test","jobs":[{"id":"one","task":"write fixture","objective_path":"out.txt","objective_sha256":hashlib.sha256(b"ok").hexdigest()}]}
        raw=json.dumps(plan);calls=[]
        def read(token,url):
            calls.append(url)
            if "/branches/" in url:return {"name":"chappy-work/test","commit":{"sha":"a"*40}}
            return {"type":"file","path":"jobs.json","encoding":"base64","content":base64.b64encode(raw.encode()).decode(),"size":len(raw.encode()),"sha":blob_sha(raw)}
        snap=fetch_batch_plan("fixture","owner","repo","chappy-work/test","jobs.json",reader=read)
        self.assertEqual(snap["plan"],plan);self.assertTrue(calls[1].endswith("ref="+"a"*40))
        for bad in (dict(plan,permissions="all"),dict(plan,jobs=plan["jobs"]*2),dict(plan,jobs=[dict(plan["jobs"][0],objective_path="../out")])):
            with self.assertRaises(ProtocolError):validate_batch_plan(json.dumps(bad))
    def test_two_jobs_and_stop_on_failed_objective(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant,run_job_batch
        for fail in (False,True):
            with TemporaryDirectory() as tmp:
                root=Path(tmp).resolve();store=Store(Vault());ws=Workspace(root,store,"p")
                jobs=[{"id":x,"task":"fixture "+x,"objective_path":x+".txt","objective_sha256":hashlib.sha256(x.encode()).hexdigest()} for x in ("one","two")]
                plan={"schema":"chappy-jobs-v1","id":"test","jobs":jobs}
                runtime=Runtime(store,"fixture","p",Budget(turns=6,requests=24,tools=18,early_done=False,interval=0),Control())
                seen=[]
                async def agent(history,prompt,model,**kw):
                    seen.append((runtime.data["batch_job"],runtime.data["batch_stage"],model))
                    runtime.before_request();runtime.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
                    if runtime.data["batch_stage"]==1 and not fail:
                        j=runtime.data["batch_job"];ws.write(j+".txt",j,lambda *_:True)
                    return "fixture"
                result=run_job_batch(runtime,plan,ws,[Participant("GPT","g",agent),Participant("DeepSeek","d",agent)],approve=lambda *_:True)
                self.assertEqual(result["completed"],0 if fail else 2)
                self.assertEqual(len(seen),3 if fail else 6)
                self.assertEqual(result["state"],"stopped" if fail else "completed")


class ScopedBatchToolsTests(unittest.TestCase):
    def test_scope_blocks_overwrite_wrong_hash_unrelated_read_and_mkdir(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import ScopedBatchTools
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            (root/"private.txt").write_text("not in scope")
            jobs=[{"id":x,"task":x,"objective_path":x+".txt","objective_sha256":hashlib.sha256(x.encode()).hexdigest()} for x in ("one","two")]
            plan={"schema":"chappy-jobs-v1","id":"fixture","jobs":jobs};events=[]
            def tool(job,stage):
                return ScopedBatchTools(LocalTools(ws,{"send_files":True,"write":stage==1}),plan,job,stage,lambda:None,events)
            def execute(tool,name,**args):
                return tool.execute({"name":name,"arguments":json.dumps(args),"call_id":"test"},lambda *_:self.fail("unexpected manual approval"))
            for name,args in (("local_read",{"path":"private.txt"}),("local_write",{"path":"one.txt","content":"wrong"}),("local_write",{"path":"two.txt","content":"two"}),("local_mkdir",{"path":"folder"})):
                with self.assertRaises(ProtocolError):execute(tool("one",1),name,**args)
            with self.assertRaises(ProtocolError):execute(tool("one",0),"local_write",path="one.txt",content="one")
            execute(tool("one",1),"local_write",path="one.txt",content="one")
            with self.assertRaises(ProtocolError):execute(tool("one",1),"local_write",path="one.txt",content="one")
            execute(tool("one",2),"local_read",path="one.txt")
            execute(tool("two",0),"local_read",path="one.txt")
            execute(tool("two",1),"local_write",path="two.txt",content="two")
            execute(tool("two",2),"local_read",path="two.txt")
            self.assertEqual(len(events),5)
            (root/"one.txt").write_text("changed")
            with self.assertRaises(ProtocolError):execute(tool("two",0),"local_read",path="one.txt")
            self.assertEqual((root/"private.txt").read_text(),"not in scope")
    def test_revoked_grant_stops_before_operation(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import ScopedBatchTools
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            plan={"schema":"chappy-jobs-v1","id":"p","jobs":[{"id":"one","task":"one","objective_path":"one.txt","objective_sha256":hashlib.sha256(b"one").hexdigest()}]}
            def revoked():raise ProtocolError("revoked")
            t=ScopedBatchTools(LocalTools(ws,{"send_files":True,"write":True}),plan,"one",1,revoked,[])
            with self.assertRaises(ProtocolError):t.execute({"name":"local_write","arguments":json.dumps({"path":"one.txt","content":"one"}),"call_id":"test"},lambda *_:True)
            self.assertFalse((root/"one.txt").exists())


class ReadableDetailsTests(unittest.TestCase):
    def test_nested_approval_and_prompt_preserves_code_and_content(self):
        from app.foundation_conversations import readable_details
        prompt='共同開発の工程：レビュー\n'+json.dumps({"task":"日本語\n次の行","prior_public_outputs":[{"participant":"GPT","output":"結果\n二行目"}]},ensure_ascii=False)
        code='print("{literal}")\n# \\n is code'
        obj={"model":"gpt-test","details":json.dumps({"project":r"C:\\Users\\Owner","operation":{"input":[{"role":"user","content":prompt}],"source":code,"content":'{"a":1}'}})}
        # Literal code and a JSON-looking file content must not be decoded as envelopes.
        before=json.dumps(obj,ensure_ascii=False)
        out=readable_details(obj)
        for expected in ("使用モデル：gpt-test","送信内容：","作業指示：","日本語","次の行","前工程からの引き継ぎ","担当AI：GPT","二行目",'print("{literal}")',r"C:\\Users\\Owner"):
            self.assertIn(expected,out)
        self.assertNotIn('\\n次の行',out)
        self.assertEqual(json.dumps(obj,ensure_ascii=False),before)
    def test_arbitrary_json_code_and_malformed_string_unchanged(self):
        from app.foundation_conversations import readable_message,readable_details
        code='{"a":1}'
        self.assertEqual(readable_message(code),code)
        self.assertIn(code,readable_details({"content":code}))
        self.assertIn('{"x":1,"x":2}',readable_details({"details":'{"x":1,"x":2}'}))
        self.assertIn("実行状態：completed",readable_message('{"run_id":"a","state":"completed","results":[]}'))


class DevelopmentBatchTests(unittest.TestCase):
    def test_fixed_diagnostic_allowlist_and_failure_code(self):
        from app.ai_collaboration import fixed_acceptance_diagnostic,DEVELOPMENT_ACCEPTANCE_TARGET
        from copy import deepcopy
        secret="sk-PRIVATE-TEST-KEY C:/Users/private data"
        plan={"schema":"chappy-jobs-v2","id":"development-fixture-02","jobs":[
            {"id":"data","task":secret,"objective_path":"sample-data.json","read_files":[],"before_sha256":None,
             "objective":{"kind":"json_equals","value":{"values":[2,3,5],"total":10}}},
            {"id":"source","task":secret,"objective_path":"sample-code.py","read_files":[],"before_sha256":None,
             "objective":{"kind":"python_syntax"}}]}
        snap=dict(DEVELOPMENT_ACCEPTANCE_TARGET,plan=plan)
        run={"provider":"Batch","batch_snapshot":snap,"state":"needs_review","batch_job":"data","batch_stage":0,
            "turns":0,"requests":1,"tools":1,"usage_missing":0,"batch_root":secret,"batch_models":[secret],
            "batch_records":[{"output":secret}],"token":secret}
        result={"state":"needs_review","report_status":"NOT_REQUESTED","error":"v2未承認・変更済みファイルの読み取り",
                "acceptance":{"status":"NOT_VERIFIED","ledger":{"state":"NOT_VERIFIED","private":secret}}}
        before=deepcopy((run,result));report=fixed_acceptance_diagnostic(snap,result,run)
        self.assertEqual(report["error_code"],"READ_SCOPE_OR_DIGEST");self.assertEqual(report["requests"],1)
        self.assertEqual(report["last_role"],"design");self.assertEqual(report["completed_stages"],0)
        self.assertEqual(report["external_delivery"],"NOT_REQUESTED")
        self.assertNotIn(secret,json.dumps(report));self.assertNotIn("PRIVATE",json.dumps(report))
        self.assertEqual((run,result),before)
        result["error"]=secret;run["batch_job"]=secret
        report=fixed_acceptance_diagnostic(snap,result,run)
        self.assertEqual(report["error_code"],"OTHER_ERROR");self.assertIsNone(report["last_job"])
        self.assertNotIn("PRIVATE",json.dumps(report))
        self.assertEqual(fixed_acceptance_diagnostic(dict(snap,commit="bad"),result,run)["state"],"UNAVAILABLE")
    def test_review_group_preflight_and_transport_budget(self):
        import asyncio,hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import DevelopmentBatchTools
        from app.siwc_desktop_core import turn
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            for name in ("input.txt","output.txt"):(root/name).write_bytes(name.encode())
            sha=lambda name:hashlib.sha256(name.encode()).hexdigest()
            job={"id":"source","objective_path":"output.txt","read_files":[{"path":"input.txt","sha256":sha("input.txt")}]}
            writes=[{"job":"source","tool":"local_write","sha256":sha("output.txt")}]
            def call(path,cid,name="local_read"):
                return {"type":"function_call","status":"completed","namespace":"local","name":name,"call_id":cid,
                    "arguments":json.dumps({"path":path})}
            a,b=call("input.txt","a"),call("output.txt","b")
            def run(group,max_calls=3,stage=2,second=None):
                events=list(writes);counts=[];requests=[]
                tools=DevelopmentBatchTools(LocalTools(ws,{"send_files":True,"write":False}),job,stage,[],lambda:None,events)
                async def infer(req):
                    requests.append(req)
                    if len(requests)==1:return {"status":"completed","output":group}
                    if len(requests)==2 and second:return {"status":"completed","output":second}
                    return response("ok")
                async def execute():
                    return await turn([],"fixture","g",[{"slug":"g"}],infer,max_calls=max_calls,local_tools=tools,on_tool=lambda:counts.append(1))
                return execute,events,counts,requests
            execute,events,counts,requests=run([a,b])
            self.assertEqual(asyncio.run(execute()),"ok")
            self.assertEqual(len(counts),2);self.assertEqual(len(events),3)
            self.assertEqual([x["call_id"] for x in requests[1]["input"] if x.get("type")=="function_call_output"],["a","b"])
            for group,limit,stage in (([a,b],1,2),([a,b],3,0),([a,call("other.txt","b")],3,2),
                ([a,call("output.txt","a")],3,2),([a,call("output.txt","b","local_write")],3,2)):
                execute,events,counts,requests=run(group,limit,stage)
                with self.assertRaises(ProtocolError):asyncio.run(execute())
                self.assertEqual(counts,[]);self.assertEqual(events,writes)
            execute,events,counts,requests=run([a,b],second=[call("input.txt","c"),call("output.txt","d")])
            with self.assertRaisesRegex(ProtocolError,"tool budget exhausted"):asyncio.run(execute())
            self.assertEqual(len(counts),2)
    def test_v2_design_without_inputs_exposes_no_tools(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import DevelopmentBatchTools
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            ws=Workspace(Path(tmp).resolve(),Store(Vault()),"p")
            job={"id":"data","objective_path":"sample-data.json","read_files":[],"before_sha256":None}
            events=[];tools=DevelopmentBatchTools(LocalTools(ws,{"send_files":True,"write":False}),job,0,[],lambda:None,events)
            self.assertEqual(tools.names,set())
            self.assertEqual(tools.definition()["tools"],[])
            with self.assertRaises(ProtocolError):
                tools.execute({"name":"local_read","arguments":json.dumps({"path":"sample-data.json"})},lambda *_:True)
            self.assertEqual(events,[])
            self.assertFalse(ws.path("sample-data.json").exists())
    def test_v2_edit_and_independent_objective(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.ai_collaboration import validate_batch_plan,validate_development_inputs,DevelopmentBatchTools,measure_development_objective
        from app.siwc_protocol import ProtocolError
        sha=lambda s:hashlib.sha256(s.encode()).hexdigest()
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            (root/"out.py").write_bytes(b"print(0)");(root/"input.txt").write_bytes(b"hello")
            j={"id":"one","task":"edit","objective_path":"out.py","read_files":[{"path":"input.txt","sha256":sha("hello")}],
                "before_sha256":sha("print(0)"),"objective":{"kind":"python_stdout","stdout":"6\n"}}
            plan={"schema":"chappy-jobs-v2","id":"v2","jobs":[j]}
            self.assertEqual(validate_batch_plan(json.dumps(plan)),plan);validate_development_inputs(ws,j)
            events=[];tools=DevelopmentBatchTools(LocalTools(ws,{"send_files":True,"write":True}),j,1,[],lambda:None,events)
            def call(name,args):return tools.execute({"name":name,"call_id":"x","arguments":json.dumps(args)},lambda *_:False)
            call("local_read",{"path":"input.txt"})
            with self.assertRaises(ProtocolError):call("local_write",{"path":"input.txt","content":"bad"})
            call("local_write",{"path":"out.py","content":"print(6)"})
            with self.assertRaises(ProtocolError):call("local_write",{"path":"out.py","content":"print(7)"})
            self.assertFalse(measure_development_objective(ws,j)["passed"])
            result=measure_development_objective(ws,j,execute_python=lambda s:{"source_sha256":sha(s),"reason":"exit","exit_code":0,"stdout":"6\n"})
            self.assertTrue(result["passed"]);self.assertTrue(result["code_executed"])
            self.assertFalse(measure_development_objective(ws,j,execute_python=lambda s:{"source_sha256":sha(s),"reason":"exit","exit_code":1,"stdout":"6\n"})["passed"])
            j=dict(j,objective={"kind":"python_syntax"})
            result=measure_development_objective(ws,j);self.assertTrue(result["passed"]);self.assertFalse(result["code_executed"])
            (root/"out.py").write_bytes(b"def (")
            self.assertFalse(measure_development_objective(ws,j)["passed"])
    def test_boundary_resume_does_not_repeat_completed_job(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant,run_job_batch,measure_development_objective,validate_batch_resume
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();store=Store(Vault());ws=Workspace(root,store,"p")
            jobs=[{"id":x,"task":x,"objective_path":x+".json","read_files":[],"before_sha256":None,"objective":{"kind":"json_equals","value":{"result":x}}} for x in ("one","two")]
            plan={"schema":"chappy-jobs-v2","id":"test","jobs":jobs};budget=Budget(turns=6,requests=24,tools=20,early_done=False,interval=0)
            rt=Runtime(store,"batch","p",budget,Control());seen=[]
            async def agent(history,prompt,model,**kw):
                job=rt.data["batch_job"];stage=rt.data["batch_stage"];seen.append((job,stage))
                rt.before_request();rt.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
                if stage==1:ws.write(job+".json",json.dumps({"result":job}),lambda *_:True)
                return "fixture"
            agents=[Participant("GPT","g",agent),Participant("DeepSeek","d",agent)]
            def run(**kw):return run_job_batch(rt,plan,ws,agents,approve=lambda *_:True,measure=lambda j:measure_development_objective(ws,j),**kw)
            self.assertEqual(run(stop_at_boundary=lambda:True)["completed"],1)
            self.assertEqual(rt.data["state"],"stopped");self.assertEqual(validate_batch_resume(rt.data,plan,ws),1)
            old=rt;rt=Runtime(store,"batch","p",budget,Control(),run_id=old.id)
            self.assertEqual(run(resume=True)["completed"],2)
            self.assertEqual(seen,[(x,i) for x in ("one","two") for i in range(3)])
            self.assertEqual(rt.data["requests"],6)
            (root/"one.json").write_text("changed")
            with self.assertRaises(ProtocolError):validate_batch_resume(old.data,plan,ws)


class FixedDiagnosticDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_delivery_is_one_shot_scoped_and_no_overwrite(self):
        from contextlib import asynccontextmanager
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET,fixed_acceptance_diagnostic
        from app.github_project_write_tools import (publish_fixed_acceptance_diagnostic,
            FIXED_DIAGNOSTIC_BRANCH,FIXED_DIAGNOSTIC_DELIVERY,ProjectWriteTools,blob_sha,WRITE_HOLDS)
        from app.siwc_protocol import ProtocolError
        store=Store(Vault());secret="PRIVATE-FIXTURE"
        snap=dict(DEVELOPMENT_ACCEPTANCE_TARGET,plan={"schema":"chappy-jobs-v2","id":"development-fixture-02","jobs":[
            {"id":"data","task":"fixture","objective_path":"sample-data.json","read_files":[],"before_sha256":None,
             "objective":{"kind":"json_equals","value":{"values":[2,3,5],"total":10}}},
            {"id":"source","task":"fixture","objective_path":"sample-code.py","read_files":[],"before_sha256":None,
             "objective":{"kind":"python_syntax"}}]})
        result={"state":"needs_review","report_status":"NOT_REQUESTED","error":secret}
        run={"project":"p","provider":"Batch","batch_snapshot":snap,"batch_summary":result,
             "state":"needs_review","batch_job":"data","batch_stage":0,"turns":0,"requests":1,
             "tools":1,"usage_missing":0,"batch_root":secret}
        run["fixed_acceptance_diagnostic"]=fixed_acceptance_diagnostic(snap,result,run)
        ids=["a"*32,"b"*32,"c"*32,"d"*32]
        store.change(lambda s:s.update(projects={"p":{"acceptance_fixture":True}},runs={k:run for k in ids}))
        writes=[];opens=[];remote={};mode=["success"]
        @asynccontextmanager
        async def opener(exe,owner,repo,branch,base,token,*,store):
            self.assertEqual((owner,repo,branch,base),("mibesamiti-png","Chappy-Hub",FIXED_DIAGNOSTIC_BRANCH,"main"))
            opens.append(branch)
            bridge=ProjectWriteTools(owner,repo,branch,base,store=store);bridge.bound=True
            async def invoke(name,args):
                if name=="read_before":
                    if mode[0]=="occupied":return {"sha":blob_sha("existing"),"content":"existing"}
                    return remote.get(args["path"])
                self.assertEqual(name,"create_or_update_file")
                self.assertNotIn("sha",args);self.assertTrue(args["path"].startswith("chappy-reports/fixed-diagnostics/"))
                self.assertNotIn(secret,args["content"]);self.assertNotIn("a"*32,args["path"])
                writes.append(args)
                if mode[0]=="failure":raise OSError("private")
                remote[args["path"]]={"sha":blob_sha(args["content"]),"content":args["content"]}
                return {}
            yield bridge,invoke
        async def send(rid,approved=True,stopped=lambda:False):
            return await publish_fixed_acceptance_diagnostic(store,rid,"fixture-token","unused",
                approved=approved,stopped=stopped,opener=opener)
        with self.assertRaises(ProtocolError):await send(ids[0],False)
        with self.assertRaises(ProtocolError):await send(ids[0],stopped=lambda:True)
        self.assertEqual(opens,[])
        receipt=await send(ids[0]);self.assertEqual(receipt["state"],"VERIFIED")
        self.assertEqual(len(writes),1);self.assertEqual(len(opens),1)
        with self.assertRaises(ProtocolError):await send(ids[0])
        mode[0]="occupied";self.assertEqual((await send(ids[1]))["state"],"NOT_VERIFIED")
        self.assertEqual(len(writes),1)
        mode[0]="failure";self.assertEqual((await send(ids[2]))["state"],"NOT_VERIFIED")
        self.assertEqual(len(writes),2);self.assertTrue(store.read()[WRITE_HOLDS])
        with self.assertRaises(ProtocolError):await send(ids[2])
        self.assertEqual((await send(ids[3]))["state"],"NOT_VERIFIED")
        self.assertEqual(len(writes),2)
        self.assertEqual(len(store.read()[FIXED_DIAGNOSTIC_DELIVERY]),4)

class BatchWriteEvidenceTests(unittest.TestCase):
    def test_model_claim_or_external_write_is_not_evidence(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace
        from app.ai_collaboration import observed_development_write,batch_file_digest
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            j={"id":"j","objective_path":"out.txt","before_sha256":None}
            (root/"out.txt").write_bytes(b"done")
            digest=batch_file_digest(ws,"out.txt")
            self.assertIsNone(observed_development_write(ws,j,[]))
            event={"job":"j","stage":1,"tool":"local_write","path":"out.txt","sha256":digest}
            self.assertEqual(observed_development_write(ws,j,[event]),digest)
            self.assertIsNone(observed_development_write(ws,j,[event,event]))
            (root/"out.txt").write_bytes(b"changed")
            self.assertIsNone(observed_development_write(ws,j,[event]))
    def test_token_value_validation(self):
        from app.github_project_write_tools import valid_github_token
        for bad in (None,"","with space","line\nbreak","\x00","日本語","x"*513):
            self.assertFalse(valid_github_token(bad))
        self.assertTrue(valid_github_token("github_pat_fixture"))


class BatchDiscoveryTests(unittest.TestCase):
    def test_history_identity_ignores_head_path_and_json_order(self):
        from app.ai_collaboration import batch_history_status,batch_discovery_status
        plan={"schema":"chappy-jobs-v1","id":"one","jobs":[{"id":"j","task":"create","objective_path":"out.txt","objective_sha256":"a"*64}]}
        snap={"repository":"owner/repo","branch":"work","commit":"a"*40,"path":"old.json","plan":plan}
        runs={"r":{"provider":"Batch","project":"p","batch_snapshot":snap,"state":"completed","phase":"checkpoint","batch_results":[{"status":"PASS"}]}}
        later=dict(snap,commit="b"*40,path="new.json",plan=dict(reversed(list(plan.items()))))
        self.assertEqual(batch_history_status(runs,later,"p")["status"],"ALREADY_RECORDED")
        self.assertEqual(batch_history_status(runs,later,"other")["status"],"NEW")
        self.assertEqual(batch_history_status(runs,dict(later,branch="other"),"p")["status"],"NEW")
        changed=dict(later,plan=dict(plan,jobs=[dict(plan["jobs"][0],task="changed")]))
        self.assertEqual(batch_history_status(runs,changed,"p")["status"],"ID_CONFLICT")
        self.assertEqual(batch_discovery_status(snap,later,{},"p")["status"],"UNCHANGED")
        self.assertEqual(batch_discovery_status(snap,dict(later,plan=dict(plan,id="two")),runs,"p")["status"],"NEW")
        runs["r"]["state"]="interrupted"
        self.assertEqual(batch_history_status(runs,later,"p")["status"],"ALREADY_RECORDED")


class DiscoveryTargetTests(unittest.TestCase):
    def test_inflight_result_refuses_stale_target_or_token(self):
        from app.ai_collaboration import discovery_result_current
        state={"enabled":True,"path":"jobs.json","project":"p","repository":"a/b","branch":"work"}
        self.assertTrue(discovery_result_current(state,"jobs.json","p","a/b","work",True))
        for args in (("other.json","p","a/b","work",True),("jobs.json","other","a/b","work",True),
                     ("jobs.json","p","a/c","work",True),("jobs.json","p","a/b","main",True),
                     ("jobs.json","p","a/b","work",False)):
            self.assertFalse(discovery_result_current(state,*args))
        state["enabled"]=False
        self.assertFalse(discovery_result_current(state,"jobs.json","p","a/b","work",True))


class ResearchDashboardTests(unittest.TestCase):
    def test_runtime_completion_is_not_research_success(self):
        from app.foundation_interfaces import research_dashboard
        plan={"id":"p1","jobs":[{"id":"a","objective_path":"a.json","objective":{"kind":"json_equals"}},
                                 {"id":"b","objective_path":"b.py","objective":{"kind":"python_syntax"}},
                                 {"id":"c","objective_path":"c.txt"}]}
        state={"projects":{"p":{"name":"research"}},"runs":{
            "batch":{"project":"p","provider":"Batch","state":"stopped","phase":"checkpoint","turns":6,"budget":{"turns":9},
                     "batch_plan":plan,"batch_results":[{"id":"a","status":"PASS","measured_sha256":"a"*64},{"id":"b","status":"NOT_VERIFIED"}],
                     "requests":12,"input_tokens":100,"output_tokens":50},
            "chat":{"project":"p","state":"completed","phase":"checkpoint","requests":1},
            "other":{"project":"q","state":"completed","requests":999}}}
        data=research_dashboard(state,"p");tot=data["totals"]
        self.assertEqual((tot["runs"],tot["completed_runs"],tot["passed"],tot["failed"],tot["unmeasured"],tot["requests"]),(2,1,1,1,1,13))
        self.assertEqual(tot["review"],1);self.assertEqual(tot["jobs"],3)
        self.assertEqual(data["runs"][0]["jobs"],[])
        self.assertNotIn("other",[r["id"] for r in data["runs"]])
        self.assertEqual(research_dashboard(state,"q")["totals"]["jobs"],0)
    def test_external_progress_is_strict_data_only(self):
        import json
        from app.foundation_interfaces import parse_external_progress
        from app.siwc_protocol import ProtocolError
        doc={"schema":"chappy-external-progress-v1","source":"fixture","project":"lab","revision":"r1",
             "items":[{"id":"test","label":"検証","state":"completed","evidence":"外部報告のみ"}]}
        self.assertEqual(parse_external_progress(json.dumps(doc)),doc)
        for bad in (dict(doc,command="run"),dict(doc,items=doc["items"]*2),
                    dict(doc,items=[dict(doc["items"][0],state="PASS")]),dict(doc,source="../other")):
            with self.assertRaises(ProtocolError):parse_external_progress(json.dumps(bad))
        with self.assertRaises(ProtocolError):parse_external_progress('{"schema":1,"schema":2}')


    def test_unassigned_and_unknown_usage_are_not_silently_omitted(self):
        from app.foundation_interfaces import research_dashboard
        state={"runs":{"a":{"state":"interrupted","phase":"request_in_flight","usage_missing":1},
                       "b":{"project":None,"state":"completed","phase":"checkpoint"},
                       "c":{"project":"","state":"running","phase":"checkpoint"}}}
        totals=research_dashboard(state,"")["totals"]
        self.assertEqual((totals["runs"],totals["review"],totals["active"],totals["usage_missing"]),(3,1,1,1))


class TradingLabReadOnlyProgressTests(unittest.TestCase):
    def test_fixed_mailbox_read_chain_and_rejection(self):
        import hashlib
        from copy import deepcopy
        from app.foundation_interfaces import trading_lab_mailbox_progress
        from app.github_project_write_tools import fetch_trading_lab_progress
        from app.siwc_protocol import ProtocolError
        digest=lambda x:hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
        sid="a"*32;q="b"*64
        ready={"schema":2,"session_id":sid,"queue_sha256":q,"scope":"SYNTHETIC_ONLY","operation":"SEQUENTIAL_SYNTHETIC","operations":["session-boundary-v1"],"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        cmd={"schema":2,"session_id":sid,"queue_sha256":q,"sequence":1,"previous_result_sha256":None,"operation":"session-boundary-v1","parameters":{}}
        result={"schema":2,"session_id":sid,"sequence":1,"operation":cmd["operation"],"command_sha256":digest(cmd),"scope":"SYNTHETIC_ONLY","status":"PASS","observations":{},"market_member_reads":0,"holdout_evaluation":"NOT_PERFORMED","scientific_research_authorized":False}
        def comment(i,kind,obj):return {"id":i,"author_association":"OWNER","user":{"id":290672948},"body":"CTL_REMOTE_SEQUENCE_"+kind+"_V2\n"+json.dumps(obj)}
        rows=[comment(1,"READY",ready),comment(2,"COMMAND",cmd),comment(3,"RESULT",result)]
        self.assertEqual(trading_lab_mailbox_progress(rows[:2])["items"][0]["state"],"running")
        calls=[]
        def get(token,url):calls.append(url);return rows
        out=fetch_trading_lab_progress("fixture",reader=get)
        self.assertEqual(calls,["https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments?per_page=100"])
        self.assertEqual(out["items"][0]["state"],"completed")
        self.assertIn("数値未独立検証",out["items"][0]["evidence"])
        for changed in (dict(result,command_sha256="0"*64),dict(result,market_member_reads=1),dict(result,scientific_research_authorized=True)):
            with self.assertRaises(ProtocolError):trading_lab_mailbox_progress(rows[:2]+[comment(3,"RESULT",changed)])
        wrong=deepcopy(rows);wrong[2]["user"]["id"]=123
        with self.assertRaises(ProtocolError):trading_lab_mailbox_progress(wrong)
        wrong=deepcopy(rows);wrong.append(comment(4,"COMMAND",dict(cmd,sequence=2,previous_result_sha256="0"*64)))
        with self.assertRaises(ProtocolError):trading_lab_mailbox_progress(wrong)


class TradingLabPreflightTests(unittest.TestCase):
    def test_readiness_never_grants_execution(self):
        from app.foundation_interfaces import trading_lab_mailbox_progress,trading_lab_preflight
        account={"id":290672948};pr={"number":47,"state":"open","base":{"repo":{"full_name":"mibesamiti-png/Chappy-Trading-Lab"}}}
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":[{"id":"CTL-001","status":"blocked"},{"id":"CTL-006","status":"approval_required"}]}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        m=trading_lab_mailbox_progress([],include_state=True)
        self.assertEqual(m["mailbox_state"],"WAIT_READY")
        out=trading_lab_preflight(account,pr,queue,lease,m)
        states={i["id"]:i["state"] for i in out["items"]}
        self.assertEqual(states["owner"],"completed");self.assertEqual(states["lease"],"completed")
        self.assertEqual(states["grant"],"blocked");self.assertEqual(states["mailbox"],"blocked")
        self.assertEqual(states["mailbox-empty"],"unknown")
        self.assertEqual({i["id"]:i["state"] for i in trading_lab_preflight(account,pr,queue,dict(lease,status="active",owner="someone"),m)["items"]}["lease"],"blocked")
        self.assertEqual({i["id"]:i["state"] for i in trading_lab_preflight({"id":1},pr,queue,lease,m)["items"]}["owner"],"blocked")
    def test_preflight_fixed_reads_and_blob_validation(self):
        import base64
        from app.github_project_write_tools import fetch_trading_lab_preflight,blob_sha
        from app.siwc_protocol import ProtocolError
        base="https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab";calls=[]
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":[{"id":"CTL-001","status":"blocked"},{"id":"CTL-006","status":"approval_required"}]}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        def file(path,obj):
            s=json.dumps(obj)
            return {"type":"file","path":path,"encoding":"base64","size":len(s.encode()),"content":base64.b64encode(s.encode()).decode(),"sha":blob_sha(s)}
        fixtures={"https://api.github.com/user":{"id":290672948},base+"/pulls/47":{"number":47,"state":"open","base":{"repo":{"full_name":"mibesamiti-png/Chappy-Trading-Lab"}}},
            base+"/branches/main":{"name":"main","commit":{"sha":"a"*40}},
            base+"/branches/coordination%2Flease":{"name":"coordination/lease","commit":{"sha":"b"*40}},
            base+"/contents/TASK_QUEUE.json?ref="+"a"*40:file("TASK_QUEUE.json",queue),
            base+"/contents/coordination/lease.json?ref="+"b"*40:file("coordination/lease.json",lease),
            base+"/issues/47/comments?per_page=100":[]}
        def get(token,url):calls.append(url);return fixtures[url]
        data=fetch_trading_lab_preflight("fixture",reader=get)
        self.assertEqual(set(calls),set(fixtures));self.assertEqual(len(calls),7)
        self.assertEqual(next(i for i in data["items"] if i["id"]=="grant")["state"],"blocked")
        fixtures[base+"/contents/TASK_QUEUE.json?ref="+"a"*40]["sha"]="0"*40
        with self.assertRaises(ProtocolError):fetch_trading_lab_preflight("fixture",reader=get)


class TradingLabQueueBindingTests(unittest.TestCase):
    def test_actual_revision_two_digest_and_scope_changes(self):
        from app.foundation_interfaces import trading_lab_queue_digest
        from app.siwc_protocol import ProtocolError
        from copy import deepcopy
        tasks=[{"id":"CTL-%03d"%i,"priority":i,"status":"blocked" if i==1 else "approval_required" if i==6 else "completed",
                "depends_on":["CTL-%03d"%(i-1)] if i>=3 else []} for i in range(1,7)]
        tasks[4]["decision"]="no_go_for_new_predictive_models_on_this_branch"
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":tasks}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        # Observed READY queue digest in the existing public PR47 transcript.
        self.assertEqual(trading_lab_queue_digest(queue,lease),"fa9de0f87453027f77a8138bbe7b4a187bf07e7ab0056588b9b9a77a4ab7d74b")
        reordered=dict(queue,tasks=list(reversed(tasks)))
        self.assertEqual(trading_lab_queue_digest(reordered,lease),trading_lab_queue_digest(queue,lease))
        changed=deepcopy(queue);changed["tasks"][0]["priority"]=10
        self.assertNotEqual(trading_lab_queue_digest(changed,lease),trading_lab_queue_digest(queue,lease))
        for bad in (dict(queue,revision=3),dict(queue,holdout={"year":2026,"status":"open"}),dict(queue,tasks=tasks[:-1])):
            with self.assertRaises(ProtocolError):trading_lab_queue_digest(bad,lease)
        with self.assertRaises(ProtocolError):trading_lab_queue_digest(queue,dict(lease,status="active",owner="other"))
        changed=deepcopy(queue);changed["tasks"][4].pop("decision")
        with self.assertRaises(ProtocolError):trading_lab_queue_digest(changed,lease)


class TradingLabControllerBridgeTests(unittest.TestCase):
    def test_real_upstream_controller_and_scanner_four_jobs(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from app.foundation_interfaces import (TradingLabControllerSession,auto_remote_record,SEQ_FILE,AUTO_REMOTE_FILE,
            seq_ready_body,seq_receipt,seq_body,SEQ_COMMAND,SEQ_OPS,trading_lab_queue_digest)
        from app.github_project_write_tools import prepare_trading_lab_controller
        tasks=[{"id":"CTL-%03d"%i,"priority":i,"status":"blocked" if i==1 else "approval_required" if i==6 else "completed",
                "depends_on":["CTL-%03d"%(i-1)] if i>=3 else []} for i in range(1,7)]
        tasks[4]["decision"]="no_go_for_new_predictive_models_on_this_branch"
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":tasks}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        record={"schema":2,"scope":"SYNTHETIC_ONLY","session_id":"b"*32,"queue_sha256":trading_lab_queue_digest(queue,lease),
                "operation":"SEQUENTIAL_SYNTHETIC","operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();grant=auto_remote_record(100,"a"*32)
            (root/AUTO_REMOTE_FILE).write_text(json.dumps(grant),encoding="utf-8")
            (root/SEQ_FILE).write_text(json.dumps(record),encoding="utf-8")
            comments=[];posted=[]
            def add(body):
                c={"id":len(comments)+1,"author_association":"OWNER","user":{"id":290672948},"body":body}
                comments.append(c);return c
            add(seq_ready_body(record))
            def read():return list(comments)
            def context():
                return {"account":{"id":290672948},"pr":{"number":47,"state":"open","base":{"repo":{"full_name":"mibesamiti-png/Chappy-Trading-Lab"}}},
                        "queue":queue,"lease":lease,"comments":read()}
            def post(body):
                posted.append(body);return add(body)
            ctl=TradingLabControllerSession(root,context,read,post,lambda:101)
            self.assertEqual(posted,[])
            with self.assertRaises(ValueError):ctl.start(ctl.plan["plan_sha256"])
            ctl.start(ctl.plan["plan_sha256"],exclusive_confirmed=True)
            for i in range(4):
                self.assertEqual(ctl.tick()["state"],"POSTED")
                self.assertEqual(ctl.tick()["state"],"WAIT_RESULT")
                cmd=json.loads(posted[-1][len(SEQ_COMMAND):])
                # Run upstream actual synthetic compute, not a hand-made reply.
                add(seq_body(seq_receipt(cmd,True)))
            self.assertEqual(ctl.tick()["state"],"COMPLETE")
            self.assertEqual(len(posted),4)
            self.assertEqual(len(list((root/"hub-controller-v2"/record["session_id"]).glob("send_*.json"))),4)
            with self.assertRaises(ValueError):ctl.tick()
            with self.assertRaises(ValueError):TradingLabControllerSession(root,context,read,post,lambda:101)
    def test_revoked_grant_and_ambiguous_post_are_not_retried(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from app.foundation_interfaces import (TradingLabControllerSession,auto_remote_record,SEQ_FILE,AUTO_REMOTE_FILE,
            seq_ready_body,SEQ_OPS,trading_lab_queue_digest)
        tasks=[{"id":"CTL-%03d"%i,"priority":i,"status":"blocked" if i==1 else "approval_required" if i==6 else "completed"} for i in range(1,7)]
        tasks[4]["decision"]="no_go_for_new_predictive_models_on_this_branch"
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":tasks}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        record={"schema":2,"scope":"SYNTHETIC_ONLY","session_id":"c"*32,"queue_sha256":trading_lab_queue_digest(queue,lease),
                "operation":"SEQUENTIAL_SYNTHETIC","operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        comments=[{"id":1,"author_association":"OWNER","user":{"id":290672948},"body":seq_ready_body(record)}]
        def context():
            return {"account":{"id":290672948},"pr":{"number":47,"state":"open","base":{"repo":{"full_name":"mibesamiti-png/Chappy-Trading-Lab"}}},
                    "queue":queue,"lease":lease,"comments":comments}
        for revoke in (True,False):
            with TemporaryDirectory() as tmp:
                root=Path(tmp).resolve();calls=[]
                (root/AUTO_REMOTE_FILE).write_text(json.dumps(auto_remote_record(100,"a"*32)),encoding="utf-8")
                (root/SEQ_FILE).write_text(json.dumps(record),encoding="utf-8")
                def post(body):calls.append(body);raise OSError("uncertain")
                ctl=TradingLabControllerSession(root,context,lambda:comments,post,lambda:101)
                ctl.start(ctl.plan["plan_sha256"],exclusive_confirmed=True)
                if revoke:
                    (root/AUTO_REMOTE_FILE).write_text('{"schema":1,"disabled":true}',encoding="utf-8")
                    with self.assertRaises(ValueError):ctl.tick()
                    self.assertEqual(calls,[])
                else:
                    self.assertEqual(ctl.tick()["state"],"POST_UNCERTAIN")
                    self.assertEqual(len(calls),1)
                with self.assertRaises(ValueError):ctl.tick()


class TradingLabLiveTransportTests(unittest.TestCase):
    def test_fixed_post_exact_plan_and_no_retry(self):
        from app.foundation_interfaces import build_plan,seq_parse,pilot_digest,SEQ_OPS,SEQ_COMMAND,ctl_fixed_steps
        from app.github_project_write_tools import post_trading_lab_command
        from app.siwc_protocol import ProtocolError
        r={"schema":2,"session_id":"b"*32,"queue_sha256":"a"*64,"scope":"SYNTHETIC_ONLY","operation":"SEQUENTIAL_SYNTHETIC","operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        p=build_plan(r,ctl_fixed_steps(r),100,600,parse=seq_parse,digest=pilot_digest)
        cmd={"schema":2,"session_id":r["session_id"],"queue_sha256":r["queue_sha256"],"sequence":1,"previous_result_sha256":None,**p["steps"][0]}
        body=SEQ_COMMAND+json.dumps(cmd,sort_keys=True,ensure_ascii=True,separators=(",",":"))
        calls=[]
        class Response:
            status=201
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def read(self,_):return json.dumps({"id":1,"body":body,"author_association":"OWNER","user":{"id":290672948}}).encode()
        class Opener:
            def open(self,req,timeout):
                calls.append((req.full_url,req.get_method(),json.loads(req.data),timeout));return Response()
        self.assertEqual(post_trading_lab_command("fixture",body,r,p,opener_factory=lambda _:Opener())["id"],1)
        self.assertEqual(calls,[("https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments","POST",{"body":body},20)])
        with self.assertRaises(ProtocolError):post_trading_lab_command("fixture",body+"\n",r,p,opener_factory=lambda _:Opener())
        self.assertEqual(len(calls),1)
        class Lost:
            def open(self,*_,**kw):calls.append("lost");raise OSError()
        with self.assertRaises(ProtocolError):post_trading_lab_command("fixture",body,r,p,opener_factory=lambda _:Lost())
        self.assertEqual(calls[-1],"lost");self.assertEqual(len(calls),2)
    def test_driver_stops_on_uncertain_without_retry(self):
        from app.foundation_interfaces import ctl_run_session
        class Session:
            count=0
            def tick(self):
                self.count+=1
                return {"state":"POSTED" if self.count==1 else "POST_UNCERTAIN"}
        ctl=Session();waits=[]
        result=ctl_run_session(ctl,wait=lambda n:waits.append(n) or False,stopped=lambda:False)
        self.assertEqual(result,{"state":"POST_UNCERTAIN","sent":1});self.assertEqual(ctl.count,2);self.assertEqual(waits,[10])


class TradingLabAIProposalTests(unittest.TestCase):
    def test_verified_prior_evidence_and_novel_four_step_proposal(self):
        from app.foundation_interfaces import (ctl_prior_evidence,ctl_proposal_prompt,ctl_validate_proposal,
            seq_ready_body,seq_body,seq_receipt,pilot_digest,SEQ_OPS,SEQ_COMMAND,ctl_fixed_steps)
        base={"schema":2,"scope":"SYNTHETIC_ONLY","queue_sha256":"b"*64,"operation":"SEQUENTIAL_SYNTHETIC",
              "operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        old=dict(base,session_id="a"*32);new=dict(base,session_id="c"*32);comments=[]
        def add(body):
            comments.append({"id":len(comments)+1,"body":body,"author_association":"OWNER","user":{"id":290672948}})
        add(seq_ready_body(old));prev=None
        for n,step in enumerate(ctl_fixed_steps(old),1):
            cmd={"schema":2,"session_id":old["session_id"],"queue_sha256":old["queue_sha256"],"sequence":n,"previous_result_sha256":prev,**step}
            add(SEQ_COMMAND+json.dumps(cmd));result=seq_receipt(cmd,True);add(seq_body(result));prev=pilot_digest(result)
        add(seq_ready_body(new))
        evidence=ctl_prior_evidence(comments,new)
        self.assertEqual(len(evidence),4)
        self.assertNotIn(old["session_id"],ctl_proposal_prompt(new,evidence))
        self.assertNotIn(new["queue_sha256"],ctl_proposal_prompt(new,evidence))
        steps=[{"operation":SEQ_OPS[2],"parameters":{"horizon":5,"missing":i}} for i in (1,2,3,4)]
        raw=json.dumps({"summary":"人工条件の変化を比較","steps":steps})
        proposal,plan=ctl_validate_proposal(raw,new,evidence,101)
        self.assertEqual(plan["steps"],steps);self.assertEqual(proposal["status"],"VALIDATED_PROPOSAL_NOT_AUTHORIZED")
        for bad in ({"summary":"repeat","steps":ctl_fixed_steps(old)},{"summary":"duplicate","steps":[steps[0]]*4},
                    {"summary":"path","steps":[dict(steps[0],parameters={"path":"x"})]+steps[1:]},
                    {"summary":"code","steps":steps,"code":"print(1)"}):
            with self.assertRaises(ValueError):ctl_validate_proposal(json.dumps(bad),new,evidence,101)
        with self.assertRaises(ValueError):ctl_validate_proposal(raw,new,[],101)


    def test_proposal_budget_is_valid_with_text_only_provider(self):
        from app.foundation_runtime import Budget
        Budget(turns=1,requests=1,tools=1,seconds=180,tokens=16000,interval=0,early_done=False).validate()


class TradingLabCycleDriverTests(unittest.TestCase):
    def test_bounded_driver_never_retries_uncertain_or_calls_beyond_limit(self):
        from app.foundation_interfaces import ctl_run_cycles
        class Session:
            batch=2;approved=False;finished=False;proposal=None;prior_evidence=[{}]
            grant={"expires_utc":2000};record={"queue_sha256":"q"}
            def proposal_prompt(self):return "synthetic"
            def apply_proposal(self,raw):return {"plan":{"plan_sha256":"x"}}
            def start(self,*args,**kwargs):self.approved=True
            def tick(self):return {"state":"POST_UNCERTAIN"}
        calls=[]
        result=ctl_run_cycles(Session(),max_sessions=2,propose=lambda s,p:calls.append(p) or "{}",
            prepare=lambda:self.fail("must not prepare"),wait=lambda _:False,stopped=lambda:False,now=lambda:100)
        self.assertEqual(result,{"state":"POST_UNCERTAIN","completed_sessions":0,"proposal_requests":1,"sent":0})
        self.assertEqual(calls,["synthetic"])
        with self.assertRaises(ValueError):ctl_run_cycles(Session(),max_sessions=3,propose=lambda *_:None,
            prepare=lambda:None,wait=lambda _:False,stopped=lambda:False,now=lambda:100)
    def test_stop_after_proposal_does_not_start(self):
        from app.foundation_interfaces import ctl_run_cycles
        class Session:
            batch=3;approved=False;finished=False;proposal=None;prior_evidence=[{}]
            grant={"expires_utc":2000};record={"queue_sha256":"q"}
            def proposal_prompt(self):return "synthetic"
            def apply_proposal(self,raw):raise AssertionError("stopped")
        stop=[]
        result=ctl_run_cycles(Session(),max_sessions=1,propose=lambda *_:stop.append(True),
            prepare=lambda:None,wait=lambda _:False,stopped=lambda:bool(stop),now=lambda:100)
        self.assertEqual(result["state"],"STOPPED");self.assertEqual(result["proposal_requests"],1)


    def test_two_cycles_actual_controller_and_synthetic_results(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from app.foundation_interfaces import (TradingLabControllerSession,ctl_run_cycles,auto_remote_record,
            SEQ_FILE,AUTO_REMOTE_FILE,seq_ready_body,seq_receipt,seq_body,SEQ_COMMAND,SEQ_OPS,
            trading_lab_queue_digest,pilot_digest,ctl_fixed_steps,seq_batch_path)
        tasks=[{"id":"CTL-%03d"%i,"priority":i,"status":"blocked" if i==1 else "approval_required" if i==6 else "completed"} for i in range(1,7)]
        tasks[4]["decision"]="no_go_for_new_predictive_models_on_this_branch"
        queue={"schema_version":1,"revision":2,"holdout":{"year":2026,"status":"locked"},"tasks":tasks}
        lease={"schema_version":1,"status":"idle","owner":None,"expires_utc":None,"task_ids":[]}
        base={"schema":2,"scope":"SYNTHETIC_ONLY","queue_sha256":trading_lab_queue_digest(queue,lease),
              "operation":"SEQUENTIAL_SYNTHETIC","operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();comments=[];sent=[];calls=[];clock=[101];events=[]
            (root/AUTO_REMOTE_FILE).write_text(json.dumps(auto_remote_record(100,"a"*32)),encoding="utf-8")
            def add(body):
                row={"id":len(comments)+1,"body":body,"author_association":"OWNER","user":{"id":290672948}}
                comments.append(row);return row
            def ready(batch):
                rec=dict(base,session_id=str(batch)*32)
                folder=seq_batch_path(root,batch);folder.mkdir(exist_ok=True)
                (folder/SEQ_FILE).write_text(json.dumps(rec),encoding="utf-8")
                add(seq_ready_body(rec));return rec
            old=ready(1);previous=None
            for n,step in enumerate(ctl_fixed_steps(old),1):
                cmd={"schema":2,"session_id":old["session_id"],"queue_sha256":old["queue_sha256"],"sequence":n,"previous_result_sha256":previous,**step}
                add(SEQ_COMMAND+json.dumps(cmd));reply=seq_receipt(cmd,True);add(seq_body(reply));previous=pilot_digest(reply)
            ready(2)
            def context():
                return {"account":{"id":290672948},"pr":{"number":47,"state":"open","base":{"repo":{"full_name":"mibesamiti-png/Chappy-Trading-Lab"}}},
                        "queue":queue,"lease":lease,"comments":list(comments)}
            def post(body):
                row=add(body);cmd=json.loads(body[len(SEQ_COMMAND):]);sent.append(cmd)
                add(seq_body(seq_receipt(cmd,True)))
                if cmd["sequence"]==4 and cmd["session_id"]=="2"*32:ready(3)
                return row
            def prepare():return TradingLabControllerSession(root,context,lambda:list(comments),post,lambda:clock[0])
            def propose(session,prompt):
                calls.append(session.batch)
                offset=10 if session.batch==2 else 20
                return json.dumps({"summary":"人工欠損条件比較","steps":[{"operation":SEQ_OPS[2],"parameters":{"horizon":5,"missing":offset+i}} for i in range(4)]})
            def wait(n):clock[0]+=n;return False
            result=ctl_run_cycles(prepare(),max_sessions=2,propose=propose,prepare=prepare,notify=events.append,wait=wait,stopped=lambda:False,now=lambda:clock[0])
            self.assertEqual(result,{"state":"COMPLETE","completed_sessions":2,"proposal_requests":2,"sent":8})
            self.assertEqual(calls,[2,3]);self.assertEqual(len(sent),8)
            self.assertEqual(len(list((root/"hub-controller-v2").glob("*/send_*.json"))),8)
            self.assertEqual(sum(e["state"]=="SESSION_COMPLETE" for e in events),2)


class TradingLabDurableReportTests(unittest.TestCase):
    def test_report_interrupted_and_error_keep_observed_events(self):
        from app.foundation_interfaces import CtlCycleHistory,ctl_saved_cycle_reports
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        store=Store(Vault());report=CtlCycleHistory(store,"test",{"max_sessions":2},lambda:123)
        report.event({"state":"AI_PLANNING","session":2})
        report.event({"state":"POSTED","session":2,"comment_id":10,"sent":1})
        report.event({"state":"WAIT_RESULT","session":2})
        data=ctl_saved_cycle_reports(store.read())[0]
        self.assertEqual(data["state"],"INTERRUPTED_UNVERIFIED")
        self.assertEqual(len(data["events"]),2)
        self.assertEqual(ctl_saved_cycle_reports(store.read(),running=True)[0]["state"],"RUNNING")
        report.fail("uncertain")
        saved=ctl_saved_cycle_reports(store.read())[0]
        self.assertEqual(saved["state"],"NEEDS_REVIEW");self.assertEqual(saved["events"][1]["comment_id"],10)
        self.assertEqual(saved["result"]["reason"],"uncertain")
    def test_actual_synthetic_observations_are_recomputed_not_reported_pass(self):
        from app.foundation_interfaces import ctl_verified_history,seq_ready_body,seq_receipt,seq_body,SEQ_COMMAND,SEQ_OPS,ctl_fixed_steps
        r={"schema":2,"scope":"SYNTHETIC_ONLY","session_id":"a"*32,"queue_sha256":"b"*64,"operation":"SEQUENTIAL_SYNTHETIC",
           "operations":list(SEQ_OPS),"max_commands":4,"market_access":"LOCKED","holdout":"LOCKED"}
        cmd={"schema":2,"session_id":r["session_id"],"queue_sha256":r["queue_sha256"],"sequence":1,"previous_result_sha256":None,**ctl_fixed_steps(r)[0]}
        def row(i,body):return {"id":i,"body":body,"author_association":"OWNER","user":{"id":290672948}}
        result=seq_receipt(cmd,True)
        rows=[row(1,seq_ready_body(r)),row(2,SEQ_COMMAND+json.dumps(cmd)),row(3,seq_body(result))]
        data=ctl_verified_history(rows);self.assertEqual(data["verified_replies"],1)
        self.assertEqual(data["sessions"][0]["results"][0]["observations"],result["observations"])
        self.assertEqual(ctl_verified_history(rows[:2])["sessions"][0]["pending"],1)
        result["observations"]={}
        with self.assertRaises(ValueError):ctl_verified_history(rows[:2]+[row(3,seq_body(result))])


class TradingLabStartupStatusTests(unittest.TestCase):
    def test_runner_report_is_not_research_authorization(self):
        from app.foundation_interfaces import ctl_startup_status_history
        from app.github_project_write_tools import fetch_trading_lab_startup_history
        from app.siwc_protocol import ProtocolError
        obj={"schema":1,"scope":"PUBLIC_FIXED_STARTUP_STATUS_ONCE","report_id":"a"*64,"version":"0.8.45",
             "local_checks":{"completed_task_ids":"PASS","pilot_receipts":"PASS","selected_db":"PASS"},
             "dependency_checks":{"exchange_calendars":"NOT_INSTALLED","numpy":"PASS","pandas":"PASS","pyarrow":"NOT_INSTALLED","sqlite":"PASS"},
             "ctl001":"BLOCKED","original_work":"UNVERIFIED","research_access":"LOCKED","holdout":"LOCKED","market_member_reads":0}
        def row(i,o):return {"id":i,"author_association":"OWNER","user":{"id":290672948},"body":"CTL001_STARTUP_STATUS_V1\n"+json.dumps(o)}
        rows=[row(1,obj),row(2,dict(obj,report_id="b"*64))]
        calls=[]
        def read(token,url):calls.append(url);return rows
        report=fetch_trading_lab_startup_history("fixture",reader=read)
        self.assertEqual(report["ctl001"],"BLOCKED");self.assertEqual(report["latest"]["comment_id"],2)
        self.assertIn("pyarrow: NOT_INSTALLED",report["blockers"])
        self.assertEqual(calls,["https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments?per_page=100"])
        self.assertIsNone(ctl_startup_status_history([])["latest"])
        for bad in (dict(obj,ctl001="PASS"),dict(obj,holdout="OPEN"),dict(obj,market_member_reads=1),dict(obj,original_work="PASS"),dict(obj,private_path="x")):
            with self.assertRaises(ProtocolError):ctl_startup_status_history([row(1,bad)])
        with self.assertRaises(ProtocolError):ctl_startup_status_history([row(1,obj),row(2,obj)])
        wrong=row(1,obj);wrong["user"]["id"]=123
        with self.assertRaises(ProtocolError):ctl_startup_status_history([wrong])


class IntegratedLaunchEvidenceTests(unittest.TestCase):
    setUp=IntegratedUpdateTests.setUp
    reader=IntegratedUpdateTests.reader
    # Reuse the existing fixed updater fixture and simulate a later GUI launch
    # without subprocesses or actual account/network access.
    def test_measure_update_and_state_continuity(self):
        from app.foundation_interfaces import record_update_intent,measure_update_launch,update_retry_allowed
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        store=Store(Vault())
        store.change(lambda s:s.update(books={"fixture":{}},drafts={"fixture":{"id":"draft"}},usage_daily={"day":{"requests":2}}))
        old,m=self.update.check(self.root,self.reader)
        record_update_intent(store,self.root,old,m,True,100)
        self.assertFalse(update_retry_allowed(store.read(),m))
        self.update.apply(self.root,m["manifest_hash"],self.reader)
        receipt=measure_update_launch(store,self.root,101)
        self.assertEqual(receipt["state"],"MATCHED_AT_GUI_LAUNCH")
        self.assertEqual(receipt["files_matched"],21)
        self.assertTrue(all(receipt["continuity"].values()))
        self.assertFalse(receipt["helper_restart_verified"])
        self.assertIsNone(measure_update_launch(store,self.root,102))
    def test_unapplied_or_changed_state_is_not_success_and_no_auto_retry(self):
        from app.foundation_interfaces import record_update_intent,measure_update_launch,update_retry_allowed
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        store=Store(Vault());old,m=self.update.check(self.root,self.reader)
        record_update_intent(store,self.root,old,m,True,100)
        store.change(lambda s:s.update(usage_daily={"changed":1}))
        receipt=measure_update_launch(store,self.root,101)
        self.assertEqual(receipt["state"],"NEEDS_REVIEW")
        self.assertFalse(receipt["continuity"]["usage_daily"])
        self.assertEqual(receipt["observed_revision"],1)
        self.assertFalse(update_retry_allowed(store.read(),m))
    def test_update_safety_state_continuity_and_legacy_coverage(self):
        from app.foundation_interfaces import record_update_intent,measure_update_launch,update_retry_allowed,UPDATE_CONTINUITY_KEYS
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        keys=("github_project_write_holds_v1","github_project_write_reviews_v1",
              "file_backups","installed_offline_cycle_pilot_v1")
        self.assertTrue(set(keys)<=set(UPDATE_CONTINUITY_KEYS))
        for key in keys:
            with self.subTest(key=key):
                self.setUp()
                store=Store(Vault());old,m=self.update.check(self.root,self.reader)
                store.change(lambda s:s.update({k:{"fixture":"before"} for k in keys}))
                record_update_intent(store,self.root,old,m,True,100)
                self.update.apply(self.root,m["manifest_hash"],self.reader)
                store.change(lambda s:s[key].update(fixture="changed"))
                receipt=measure_update_launch(store,self.root,101)
                self.assertEqual(receipt["files_matched"],21)
                self.assertEqual(receipt["state"],"NEEDS_REVIEW")
                self.assertFalse(receipt["continuity"][key])
                self.assertEqual(receipt["continuity_unmeasured"],[])
                self.assertFalse(update_retry_allowed(store.read(),m))
                self.assertEqual(store.read()[key],{"fixture":"changed"})
        self.setUp()
        store=Store(Vault());old,m=self.update.check(self.root,self.reader)
        record_update_intent(store,self.root,old,m,True,100)
        # Simulate a Rev38 intent written before these keys were measured.
        def legacy(s):
            for key in keys:del s["integrated_update_intent"]["continuity"][key]
        store.change(legacy)
        self.update.apply(self.root,m["manifest_hash"],self.reader)
        receipt=measure_update_launch(store,self.root,101)
        self.assertEqual(receipt["files_matched"],21)
        self.assertEqual(receipt["state"],"NEEDS_REVIEW")
        self.assertEqual(receipt["continuity_unmeasured"],list(keys))
        self.assertTrue(all(receipt["continuity"][k] is None for k in keys))
        self.assertFalse(update_retry_allowed(store.read(),m))

    def test_target_restore_has_no_permission_fields(self):
        from app.foundation_interfaces import integrated_target_config
        from app.siwc_protocol import ProtocolError
        self.assertEqual(integrated_target_config("example/repo","chappy-work/dev","main"),
            {"repository":"example/repo","branch":"chappy-work/dev","base":"main"})
        with self.assertRaises(ProtocolError):integrated_target_config("example/repo","../escape","main")


    def test_other_installation_cannot_consume_update_intent(self):
        from app.foundation_interfaces import record_update_intent,measure_update_launch
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        store=Store(Vault());old,m=self.update.check(self.root,self.reader)
        record_update_intent(store,self.root,old,m,True,100)
        other=self.root/"other";other.mkdir()
        self.assertIsNone(measure_update_launch(store,other,101))
        self.assertIsNotNone(store.read().get("integrated_update_intent"))
        self.assertEqual(measure_update_launch(store,self.root,102)["state"],"NEEDS_REVIEW")


class BatchFinalIntegrityTests(unittest.TestCase):
    def test_prior_output_changed_during_later_job_is_not_completion(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import Participant,run_job_batch,measure_development_objective
        from app.siwc_protocol import ProtocolError
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();store=Store(Vault());ws=Workspace(root,store,"p")
            jobs=[{"id":x,"task":x,"objective_path":x+".json","read_files":[],"before_sha256":None,"objective":{"kind":"json_equals","value":{"result":x}}} for x in ("one","two")]
            plan={"schema":"chappy-jobs-v2","id":"test","jobs":jobs}
            rt=Runtime(store,"batch","p",Budget(turns=6,requests=24,tools=20,early_done=False,interval=0),Control())
            async def agent(history,prompt,model,**kw):
                job=rt.data["batch_job"];stage=rt.data["batch_stage"]
                rt.before_request();rt.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
                if stage==1:ws.write(job+".json",json.dumps({"result":job}),lambda *_:True)
                if job=="two" and stage==2:(root/"one.json").write_text("changed")
                return "fixture"
            with self.assertRaises(ProtocolError):
                run_job_batch(rt,plan,ws,[Participant("GPT","g",agent),Participant("DeepSeek","d",agent)],
                    approve=lambda *_:True,measure=lambda j:measure_development_objective(ws,j))
            self.assertEqual(rt.data["state"],"needs_review")
            self.assertEqual(rt.data["batch_integrity"],{"state":"CHANGED","job":"one"})
            self.assertEqual(rt.data["requests"],6)

    def test_public_measurement_excludes_private_payloads(self):
        from app.ai_collaboration import batch_public_measurement
        snapshot={"commit":"a"*40,"blob_sha":"b"*40,"plan":{"jobs":[{"id":"j","task":"private task"}]}}
        result={"state":"needs_review","results":[{"id":"j","status":"PASS","objective_path":"private/path","evidence":{"stdout":"secret"}}],
                "observed_operations":[{"path":"private/path"}],"error":"secret"}
        report=batch_public_measurement(snapshot,result)
        self.assertEqual(report["measurements"],[{"job_number":1,"status":"PASS"}])
        self.assertEqual(report["final_integrity"],"NOT_CERTIFIED")
        self.assertNotIn("private",json.dumps(report));self.assertNotIn("secret",json.dumps(report))


class DevelopmentAcceptanceFixtureTests(unittest.TestCase):
    def test_fixed_target_and_dedicated_folder(self):
        from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET,validate_development_acceptance,create_development_acceptance_project
        from app.foundation_store import Store
        from dev_foundation_test import Vault
        from app.siwc_protocol import ProtocolError
        from tempfile import TemporaryDirectory
        from pathlib import Path
        plan={"schema":"chappy-jobs-v2","id":"development-fixture-02","jobs":[
          {"id":"data","task":"fixture","objective_path":"sample-data.json","read_files":[],"before_sha256":None,"objective":{"kind":"json_equals","value":{"values":[2,3,5],"total":10}}},
          {"id":"source","task":"fixture","objective_path":"sample-code.py","read_files":[],"before_sha256":None,"objective":{"kind":"python_syntax"}}]}
        snap=dict(DEVELOPMENT_ACCEPTANCE_TARGET,plan=plan)
        self.assertEqual(validate_development_acceptance(snap),plan)
        with self.assertRaises(ProtocolError):validate_development_acceptance(dict(snap,commit="a"*40))
        with TemporaryDirectory() as tmp:
            store=Store(Vault());parent=Path(tmp).resolve();(parent/"existing.txt").write_text("preserve")
            pid=create_development_acceptance_project(store,parent)
            project=store.read()["projects"][pid];root=Path(project["root"])
            self.assertEqual(root.parent,parent);self.assertEqual(list(root.iterdir()),[])
            self.assertTrue(project["acceptance_fixture"]);self.assertEqual((parent/"existing.txt").read_text(),"preserve")


class DevelopmentAcceptanceCheckpointTests(unittest.TestCase):
    def test_real_checkpoint_reload_with_measured_two_jobs(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_projects import Workspace,LocalTools
        from app.foundation_runtime import Runtime,Budget,Control
        from app.ai_collaboration import (DEVELOPMENT_ACCEPTANCE_TARGET,Participant,run_job_batch,DevelopmentBatchTools,
            observed_development_write,measure_development_objective,reload_development_acceptance_checkpoint,development_acceptance_receipt)
        from app.siwc_protocol import ProtocolError
        plan={"schema":"chappy-jobs-v2","id":"development-fixture-02","jobs":[
          {"id":"data","task":"fixture","objective_path":"sample-data.json","read_files":[],"before_sha256":None,"objective":{"kind":"json_equals","value":{"values":[2,3,5],"total":10}}},
          {"id":"source","task":"fixture","objective_path":"sample-code.py","read_files":[],"before_sha256":None,"objective":{"kind":"python_syntax"}}]}
        snap=dict(DEVELOPMENT_ACCEPTANCE_TARGET,plan=plan)
        with TemporaryDirectory() as tmp:
            store=Store(Vault());ws=Workspace(Path(tmp).resolve(),store,"p")
            rt=Runtime(store,"batch","p",Budget(turns=6,requests=24,tools=20,early_done=False,interval=0),Control())
            rt.data["batch_snapshot"]=snap;rt.save();events=[];seen=[]
            async def agent(history,prompt,model,**kw):
                jid=rt.data["batch_job"];stage=rt.data["batch_stage"];job=next(j for j in plan["jobs"] if j["id"]==jid)
                seen.append((jid,stage));rt.before_request();rt.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
                tools=DevelopmentBatchTools(LocalTools(ws,{"send_files":True,"write":stage==1}),job,stage,rt.data["batch_results"],rt.check,events)
                def call(name,**args):
                    rt.on_tool();return tools.execute({"name":name,"call_id":"fixture","arguments":json.dumps(args)},lambda *_:False)
                if jid=="source" and stage==0:call("local_read",path="sample-data.json")
                if stage==1:call("local_write",path=job["objective_path"],content=json.dumps({"values":[2,3,5],"total":10}) if jid=="data" else "def sum_values(values): return sum(values)")
                if stage==2:call("local_read",path=job["objective_path"])
                return "fixture"
            def measure(j):
                self.assertIsNotNone(observed_development_write(ws,j,events))
                return measure_development_objective(ws,j)
            def notify(_):
                rt.data["batch_operations"]=list(events);rt.save()
            def run(**kw):
                return run_job_batch(rt,plan,ws,[Participant("GPT","g",agent),Participant("DeepSeek","d",agent)],approve=lambda *_:True,measure=measure,notify=notify,**kw)
            first=run(test_checkpoint=1)
            self.assertEqual(first["state"],"stopped");self.assertEqual(first["completed"],1)
            rid=rt.id;control=rt.control
            control.stop.set()
            with self.assertRaises(ProtocolError):reload_development_acceptance_checkpoint(rt,ws)
            control.stop.clear()  # test only; real UI never clears this to resume
            rt=reload_development_acceptance_checkpoint(rt,ws)
            self.assertEqual(rt.id,rid);self.assertIs(rt.control,control);self.assertEqual(rt.data["requests"],3)
            final=run(resume=True)
            self.assertEqual(final["state"],"completed");self.assertEqual(seen,[(j,i) for j in ("data","source") for i in range(3)])
            self.assertEqual(rt.data["requests"],6)
            receipt=development_acceptance_receipt(snap,final,rt.data,ws,events)
            self.assertEqual(receipt["status"],"PASS_LIMITED");self.assertTrue(receipt["checkpoint_reload_verified"])


class DevelopmentUsageEvidenceTests(unittest.TestCase):
    def test_ledger_reconciles_exact_request_ids_and_usage(self):
        from app.ai_collaboration import development_usage_evidence
        ids=["%032x"%i for i in range(6)]
        providers=["GPT","DeepSeek","GPT"]*2
        run={"development_request_ids":ids,"batch_models":["g","d"],"requests":6,"usage_missing":0,"input_tokens":12,"output_tokens":18}
        rows={rid:{"provider":p,"model":"g" if p=="GPT" else "d","state":"reported",
              "usage":{"input_tokens":2,"output_tokens":3}} for rid,p in zip(ids,providers)}
        self.assertEqual(development_usage_evidence(run,rows)["provider_requests"],{"GPT":4,"DeepSeek":2})
        self.assertEqual(development_usage_evidence(run,rows)["state"],"LOCAL_LEDGER_MATCHED")
        for bad in (dict(run,development_request_ids=[ids[0]]*6),dict(run,usage_missing=1),dict(run,input_tokens=13),dict(run,requests=7)):
            self.assertEqual(development_usage_evidence(bad,rows)["state"],"NOT_VERIFIED")
        rows[ids[0]]["state"]="unknown"
        self.assertEqual(development_usage_evidence(run,rows)["state"],"NOT_VERIFIED")
    def test_manifest_audit_preparation_is_not_a_fixed_fixture(self):
        from app.ai_collaboration import MANIFEST_AUDIT_TARGET,validate_manifest_audit_target,create_manifest_audit_project
        from app.foundation_store import Store
        from app.siwc_protocol import ProtocolError
        from dev_foundation_test import Vault
        from tempfile import TemporaryDirectory
        from pathlib import Path
        job={"id":"audit","task":"public maintenance","objective_path":"audit_candidate_manifest.py","before_sha256":None,
             "read_files":[],"objective":{"kind":"python_stdout","stdout":"candidate rev41->42 changed=1 app/foundation_interfaces.py\n"}}
        snap=dict(MANIFEST_AUDIT_TARGET,plan={"schema":"chappy-jobs-v2","id":"hub-manifest-audit-20261206","jobs":[job]})
        self.assertEqual(validate_manifest_audit_target(snap),snap["plan"])
        from app.ai_collaboration import manifest_audit_retryable,manifest_audit_history
        run=dict(id="r",project="p",provider="Batch",batch_snapshot=snap,state="needs_review",phase="checkpoint",
                 batch_limited_auto=True,turns=0,requests=0,tools=0,input_tokens=0,output_tokens=0,usage_missing=0,
                 batch_summary=dict(run_id="r",id=snap["plan"]["id"],state="needs_review",
                   error="Docker制御コマンドが失敗しました: info",completed=0,total=1,requests=0,usage_missing=0,
                   limited_auto=True,results=[],observed_operations=[],report_status="NOT_REQUESTED"))
        self.assertTrue(manifest_audit_retryable(run))
        self.assertEqual(manifest_audit_history({"r":run},"p"),{})
        self.assertEqual(manifest_audit_history({"r":run},"other"),{"r":run})
        for change in ({"requests":1},{"phase":"request_in_flight"},{"batch_operations":[{}]},
                       {"batch_isolation_qualification":{"qualified":True}},{"state":"queued"},
                       {"batch_isolation_host":"local"}):
            self.assertFalse(manifest_audit_retryable(dict(run,**change)))
        from app.ai_collaboration import manifest_audit_paid_retryable,MANIFEST_AUDIT_IMPLEMENTATION_OUTPUT
        self.assertEqual(MANIFEST_AUDIT_IMPLEMENTATION_OUTPUT,12288)
        ids=["a"*32,"b"*32]
        paid=dict(run,phase="response_received",turns=1,requests=2,input_tokens=30,output_tokens=4097,
                  batch_root="root",batch_plan=snap["plan"],batch_stage=1,batch_job="audit",
                  batch_models=["g","deepseek-flash"],development_request_ids=ids,batch_operations=[],batch_results=[],
                  batch_records=[dict(job="audit",stage=0,participant="GPT",output="design")],last_answer="design",
                  batch_isolation_host="npipe:////./pipe/dockerDesktopLinuxEngine",batch_isolation_host_os="nt",
                  batch_isolation_qualification={"qualified":True,"backend":"docker-linux"},error="応答が完了していません")
        paid["batch_summary"]=dict(run["batch_summary"],requests=2,error=paid["error"])
        ledger={ids[0]:dict(provider="GPT",model="g",state="reported",usage=dict(input_tokens=10,output_tokens=1)),
                ids[1]:dict(provider="DeepSeek",model="deepseek-flash",state="reported",usage=dict(input_tokens=20,output_tokens=4096))}
        self.assertTrue(manifest_audit_paid_retryable(paid,ledger,"root"))
        self.assertFalse(manifest_audit_paid_retryable(paid,{},"root"))
        self.assertFalse(manifest_audit_paid_retryable(paid,ledger,"other"))
        self.assertEqual(manifest_audit_history({"r":paid},"p",ledger,"root"),{})
        for change in ({"tools":1},{"usage_missing":1},{"phase":"request_in_flight"},{"batch_operations":[{}]},
                       {"batch_response_diagnostics":[]},{"batch_implementation_output":12288},{"requests":3}):
            self.assertFalse(manifest_audit_paid_retryable(dict(paid,**change),ledger,"root"))
        self.assertFalse(manifest_audit_paid_retryable(paid,dict(ledger,**{ids[1]:dict(ledger[ids[1]],state="unknown")}),"root"))
        with self.assertRaises(ProtocolError):validate_manifest_audit_target(dict(snap,commit="0"*40))
        with TemporaryDirectory() as tmp:
            store=Store(Vault());pid=create_manifest_audit_project(store,tmp)
            p=store.read()["projects"][pid]
            self.assertFalse(p.get("acceptance_fixture"))
            self.assertEqual(pid,create_manifest_audit_project(store,tmp))
            previous=dict(run,project=pid)
            store.change(lambda s:s.setdefault("runs",{}).update(r=previous))
            self.assertEqual(pid,create_manifest_audit_project(store,tmp))
            self.assertEqual(store.read()["runs"]["r"],previous)
            store.change(lambda s:s["runs"]["r"].update(requests=1))
            with self.assertRaises(ProtocolError):create_manifest_audit_project(store,tmp)
            store.change(lambda s:s["runs"]["r"].update(requests=0))
            (Path(p["root"])/"audit_candidate_manifest.py").write_text("existing")
            with self.assertRaises(ProtocolError):create_manifest_audit_project(store,tmp)
    def test_manifest_audit_repair_uses_observed_failure_and_refuses_replay(self):
        from app.ai_collaboration import (MANIFEST_AUDIT_TARGET,manifest_audit_repair_snapshot,
            create_manifest_audit_project,find_manifest_audit_repair,validate_development_inputs,DevelopmentBatchTools,
            batch_file_digest,observed_development_write,development_usage_evidence)
        from app.foundation_projects import Workspace,LocalTools
        from app.foundation_store import Store
        from app.siwc_protocol import ProtocolError
        from dev_foundation_test import Vault
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import hashlib
        job={"id":"audit","task":"public maintenance","objective_path":"audit_candidate_manifest.py","before_sha256":None,
             "read_files":[],"objective":{"kind":"python_stdout","stdout":"candidate rev41->42 changed=1 app/foundation_interfaces.py\n"}}
        snap=dict(MANIFEST_AUDIT_TARGET,plan={"schema":"chappy-jobs-v2","id":"hub-manifest-audit-20261206","jobs":[job]})
        path=job["objective_path"];source="print(1)";digest=hashlib.sha256(source.encode()).hexdigest()
        ids=["%032x"%i for i in range(6)]
        ledger={i:dict(provider=p,model=m,state="reported",usage=dict(input_tokens=2,output_tokens=3))
                for i,p,m in zip(ids,("GPT","DeepSeek","DeepSeek","DeepSeek","GPT","GPT"),("g","d","d","d","g","g"))}
        with TemporaryDirectory() as tmp:
            # Match other native Workspace fixtures: Windows TEMP may use an
            # 8.3 alias whereas Workspace.path compares resolved child paths.
            tmp=Path(tmp).resolve()
            store=Store(Vault());pid=create_manifest_audit_project(store,tmp)
            root=store.read()["projects"][pid]["root"];ws=Workspace(root,store,pid)
            (Path(root)/path).write_bytes(source.encode())
            self.assertEqual(batch_file_digest(ws,path),digest)
            records=[dict(job="audit",stage=i,participant=p,output=o) for i,p,o in zip(range(3),("GPT","DeepSeek","GPT"),("design","implementation","repair the self check"))]
            ops=[dict(job="audit",stage=1,tool="local_write",path=path,sha256=digest),
                 dict(job="audit",stage=1,tool="local_read",path=path),dict(job="audit",stage=2,tool="local_read",path=path)]
            result=dict(id="audit",status="NOT_VERIFIED",objective_path=path,measured_sha256=digest,evidence=dict(kind="python_stdout",passed=False,sha256=digest,code_executed=True,exit_code=1,reason="exit",observed_write=True))
            run=dict(id="r",provider="Batch",project=pid,batch_root=root,batch_snapshot=snap,batch_plan=snap["plan"],
                 state="stopped",phase="checkpoint",batch_limited_auto=True,turns=3,requests=6,usage_missing=0,input_tokens=12,output_tokens=18,
                 batch_records=records,batch_results=[result],batch_operations=ops,last_answer=records[-1]["output"],
                 batch_models=["g","d"],development_request_ids=ids,batch_isolation_qualification=dict(qualified=True,backend="docker-linux"),
                 batch_summary=dict(run_id="r",id=snap["plan"]["id"],state="stopped",results=[result],observed_operations=ops,completed=0,total=1,requests=6,usage_missing=0,limited_auto=True,report_status="NOT_REQUESTED"))
            store.change(lambda s:s.setdefault("runs",{}).update(r=run))
            self.assertEqual(observed_development_write(ws,job,ops),digest)
            self.assertEqual(development_usage_evidence(run,ledger,jobs=1)["requests_matched"],6)
            self.assertIsNotNone(manifest_audit_repair_snapshot({"r":run},ws,ledger))
            repair=find_manifest_audit_repair(store,tmp,ledger)
            self.assertIsNotNone(repair)
            self.assertEqual(repair["local_repair"]["parent_run_id"],"r")
            self.assertEqual(repair["local_repair"]["origin"],"LOCAL_DERIVED_REPAIR_NOT_GITHUB_PLAN")
            new=repair["plan"]["jobs"][0]
            self.assertEqual(new["before_sha256"],digest);self.assertIn("repair the self check",new["task"])
            validate_development_inputs(ws,new)
            self.assertEqual(create_manifest_audit_project(store,tmp,ledger,repair),pid)
            self.assertEqual(store.read()["runs"]["r"],run)
            self.assertIsNone(manifest_audit_repair_snapshot({"r":run},ws,{}))
            self.assertIsNone(manifest_audit_repair_snapshot({"r":run,"later":{"project":pid}},ws,ledger))
            events=[];local=LocalTools(ws,{"send_files":True,"write":True},registered=True)
            tools=DevelopmentBatchTools(local,new,1,[],lambda:None,events,require_target_read=True)
            def call(name,args):
                return dict(type="function_call",name=name,namespace="local",status="completed",call_id=name,arguments=json.dumps(args))
            with self.assertRaises(ProtocolError):tools.execute(call("local_write",dict(path=path,content="print(2)")),lambda *_:True)
            tools.execute(call("local_read",dict(path=path)),lambda *_:True)
            with self.assertRaises(ProtocolError):tools.execute(call("local_write",dict(path=path,content=source)),lambda *_:True)
            tools.execute(call("local_write",dict(path=path,content="print(2)")),lambda *_:True)
            self.assertEqual(ws.read(path),"print(2)")
            from app.foundation_projects import validated_backup_bytes
            self.assertTrue(any(validated_backup_bytes(b)==source.encode() for b in store.read()["file_backups"].values()))
            self.assertIsNone(find_manifest_audit_repair(store,tmp,ledger))
            with self.assertRaises(ProtocolError):create_manifest_audit_project(store,tmp,ledger,repair)
            from copy import deepcopy
            from app.ai_collaboration import manifest_audit_execution_diagnostic
            second=deepcopy(run);second["id"]="r2";second["batch_snapshot"]=repair;second["batch_plan"]=repair["plan"]
            second["development_request_ids"]=["%032x"%i for i in range(6,12)]
            ledger.update({new_id:dict(ledger[old_id]) for new_id,old_id in zip(second["development_request_ids"],ids)})
            second["batch_records"][-1]["output"]="remaining inverted check";second["last_answer"]="remaining inverted check"
            second_digest=batch_file_digest(ws,path)
            second["batch_operations"]=[dict(job="audit",stage=0,tool="local_read",path=path)]+events+[dict(job="audit",stage=2,tool="local_read",path=path)]
            second["batch_results"][0].update(measured_sha256=second_digest)
            second["batch_results"][0]["evidence"]["sha256"]=second_digest
            second["batch_summary"].update(run_id="r2",id=repair["plan"]["id"],results=second["batch_results"],observed_operations=second["batch_operations"],local_repair=repair["local_repair"])
            second["batch_execution_diagnostic"]=manifest_audit_execution_diagnostic(dict(source_sha256=second_digest,reason="exit",exit_code=1,stdout="",stderr="failed check"),second_digest)
            store.change(lambda s:s["runs"].update(r2=second))
            next_repair=find_manifest_audit_repair(store,tmp,ledger)
            self.assertIsNotNone(next_repair)
            self.assertEqual(next_repair["plan"]["id"],"hub-manifest-audit-repair-02")
            self.assertEqual(next_repair["local_repair"]["prior_requests"],12)
            self.assertEqual(next_repair["local_repair"]["prior_artifact_sha256"],[digest,second_digest])
            self.assertIn("failed check",next_repair["plan"]["jobs"][0]["task"])
            self.assertNotIn("repair the self check",next_repair["plan"]["jobs"][0]["task"])
            self.assertEqual(create_manifest_audit_project(store,tmp,ledger,next_repair),pid)
            self.assertIsNone(manifest_audit_repair_snapshot({"r":run,"r2":dict(second,development_request_ids=ids)},ws,ledger))
            same=deepcopy(second);same["batch_records"][-1]["output"]=run["last_answer"];same["last_answer"]=run["last_answer"]
            self.assertIsNone(manifest_audit_repair_snapshot({"r":run,"r2":same},ws,ledger))
            next_tools=DevelopmentBatchTools(local,next_repair["plan"]["jobs"][0],1,[],lambda:None,[],require_target_read=True,forbidden_digests=[digest,second_digest])
            next_tools.execute(call("local_read",dict(path=path)),lambda *_:True)
            with self.assertRaises(ProtocolError):next_tools.execute(call("local_write",dict(path=path,content=source)),lambda *_:True)
            self.assertIsNone(manifest_audit_repair_snapshot(dict(r=run,r2=second,r3={"project":pid},r4={"project":pid}),ws,ledger))
    def test_manifest_audit_independent_cli_oracle(self):
        from app.ai_collaboration import (MANIFEST_AUDIT_CLI_FIXTURES,MANIFEST_AUDIT_CLI_CASES,
            build_manifest_audit_cli_harness,manifest_audit_cli_receipt)
        import hashlib
        a,b=MANIFEST_AUDIT_CLI_FIXTURES
        self.assertEqual((a["revision"],b["revision"],len(a["files"])),(42,43,21))
        self.assertEqual(sorted(k for k in a["files"] if a["files"][k]!=b["files"][k]),["app/ai_collaboration.py","app/integrated_ui.py"])
        source=build_manifest_audit_cli_harness(b"raise Exception('candidate must not run on host')")
        compile(source,"<fixed-cli-harness>","exec")
        meta=dict(artifact_sha256="a"*64,source_run_id="r")
        rows=[]
        for name in MANIFEST_AUDIT_CLI_CASES:
            row=dict(case=name,exit_code=2,stdout="",stderr="new manifest invalid",output_bounded=True,input_unchanged=True)
            if name=="missing_old":row["stderr"]="old manifest invalid"
            if name=="self_check":row.update(exit_code=0,stdout="candidate rev41->42 changed=1 app/foundation_interfaces.py\n",stderr="")
            if name=="held_out_42_43":row.update(exit_code=0,stdout="candidate rev42->43\ntotal=21 changed=2 unchanged=19\napp/ai_collaboration.py\napp/integrated_ui.py\n",stderr="")
            if name=="no_changes":row.update(exit_code=0,stdout="candidate rev42->43\ntotal=21 changed=0 unchanged=21\n",stderr="")
            rows.append(row)
        result=dict(exit_code=0,reason="exit",source_sha256=hashlib.sha256(source.encode()).hexdigest(),stdout=json.dumps(rows))
        self.assertEqual(manifest_audit_cli_receipt(result,source,meta)["state"],"PASS_CLI_CASES")
        rows[1]["stdout"]=rows[1]["stdout"].replace("unchanged=19","unchanged=20")
        result["stdout"]=json.dumps(rows)
        self.assertEqual(manifest_audit_cli_receipt(result,source,meta)["cases_passed"],len(rows)-1)
        rows[1]["input_unchanged"]=False
        rows[2]["stderr"]="unexpected"
        result["stdout"]=json.dumps(rows)
        self.assertEqual(manifest_audit_cli_receipt(result,source,meta)["state"],"NOT_VERIFIED")
        self.assertEqual(manifest_audit_cli_receipt(dict(result,source_sha256="b"*64),source,meta)["cases_passed"],0)
    def test_general_project_evidence_reuses_ledger_and_requires_review(self):
        from app.ai_collaboration import project_batch_evidence
        import copy
        digest="a"*64
        job={"id":"edit","task":"bounded example","objective_path":"result.py","before_sha256":None,
             "read_files":[],"objective":{"kind":"python_stdout","stdout":"10\\n"}}
        plan={"schema":"chappy-jobs-v2","id":"project-example","jobs":[job]}
        ids=["%032x"%i for i in range(3)]
        providers=("GPT","DeepSeek","GPT")
        ledger={rid:{"provider":p,"model":"g" if p=="GPT" else "d","state":"reported",
                    "usage":{"input_tokens":2,"output_tokens":3}} for rid,p in zip(ids,providers)}
        run={"provider":"Batch","state":"completed","batch_limited_auto":True,"batch_plan":plan,
            "batch_snapshot":{"plan":plan},"batch_models":["g","d"],"turns":3,"requests":3,
            "usage_missing":0,"input_tokens":6,"output_tokens":9,"development_request_ids":ids,
            "batch_integrity":{"state":"MATCHED","jobs":1},
            "batch_records":[{"job":"edit","stage":i,"participant":p} for i,p in enumerate(providers)],
            "batch_results":[{"id":"edit","status":"PASS","objective_path":"result.py","measured_sha256":digest,
              "evidence":{"kind":"python_stdout","passed":True,"observed_write":True,"sha256":digest,
                          "code_executed":True,"exit_code":0,"reason":"exit"}}],
            "batch_operations":[{"job":"edit","stage":1,"tool":"local_write","path":"result.py","sha256":digest},
                                {"job":"edit","stage":2,"tool":"local_read","path":"result.py"}]}
        self.assertEqual(project_batch_evidence(run,ledger)["state"],"LOCAL_PROJECT_EVIDENCE_MATCHED")
        for mutate in (lambda r:r["batch_operations"].pop(),lambda r:r["batch_results"][0]["evidence"].update(code_executed=False),
                       lambda r:r.update(development_request_ids=ids[:2]),lambda r:r.update(state="stopped"),
                       lambda r:r["batch_records"][2].update(participant="DeepSeek")):
            bad=copy.deepcopy(run);mutate(bad)
            self.assertEqual(project_batch_evidence(bad,ledger)["state"],"NOT_VERIFIED")
        self.assertEqual(project_batch_evidence(run,{})["state"],"NOT_VERIFIED")
        self.assertNotIn("result.py",str(project_batch_evidence(run,ledger)))
        from app.foundation_interfaces import local_acceptance_summary
        run.update(project="p",batch_root="PRIVATE_ROOT")
        run["project_batch_evidence"]=project_batch_evidence(run,ledger)
        state={"runs":{"PRIVATE_RUN":run},"projects":{"p":{"root":"PRIVATE_ROOT"}}}
        summary=local_acceptance_summary(state,ledger)
        self.assertEqual(summary["routes"]["general_project"]["recorded"],1)
        for private in ("PRIVATE_ROOT","PRIVATE_RUN","result.py","project-example"):
            self.assertNotIn(private,str(summary))
        state["projects"]["p"]["acceptance_fixture"]=True
        self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["general_project"]["not_verified"],1)
        state["projects"]["p"].pop("acceptance_fixture")
        self.assertEqual(local_acceptance_summary(state,{})["routes"]["general_project"]["not_verified"],1)
        run["project_batch_evidence"]["jobs_reviewed"]=0
        self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["general_project"]["not_verified"],1)
        run.pop("project_batch_evidence")
        self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["general_project"]["recorded"],0)
    def test_external_progress_cannot_be_accepted_as_local_run(self):
        from app.foundation_interfaces import development_acceptance_overview
        state={"runs":{"x":{"provider":"GPT","development_acceptance":{"status":"PASS_LIMITED"}}},
               "external":{"status":"PASS_LIMITED"}}
        self.assertEqual(development_acceptance_overview(state,{})["records"],[])
        state["runs"]["x"]["provider"]="Batch"
        self.assertEqual(development_acceptance_overview(state,{})["records"][0]["state"],"NOT_VERIFIED")

    def test_summary_does_not_export_private_values_or_promote_external_records(self):
        from app.foundation_interfaces import local_acceptance_summary
        state={"runs":{"private-id":{"provider":"Batch","development_acceptance":{"status":"PASS_LIMITED","secret":"PRIVATE_SECRET"}}},
               "projects":{"private-project":{"root":"PRIVATE_PATH"}},
               "external":{"docker_acceptance":{"status":"PASS_LIMITED"}}}
        summary=local_acceptance_summary(state,{})
        self.assertEqual(summary["routes"]["fixed_development"]["not_verified"],1)
        self.assertEqual(summary["routes"]["windows_docker"]["state"],"NOT_VERIFIED")
        self.assertEqual(summary["current_installation_acceptance"],"NOT_VERIFIED")
        for value in ("PRIVATE_SECRET","PRIVATE_PATH","private-id","private-project"):
            self.assertNotIn(value,str(summary))


class DockerAcceptanceFixtureTests(unittest.TestCase):
    def test_fixed_docker_target_and_measurement_receipt(self):
        from app.ai_collaboration import DOCKER_ACCEPTANCE_TARGET,validate_docker_acceptance,docker_acceptance_receipt
        from app.foundation_projects import Workspace
        from app.foundation_store import Store
        from app.siwc_protocol import ProtocolError
        from dev_foundation_test import Vault
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import hashlib
        j={"id":"isolated","task":"fixture","objective_path":"sample-run.py","before_sha256":None,"read_files":[],"objective":{"kind":"python_stdout","stdout":"10\n"}}
        plan={"schema":"chappy-jobs-v2","id":"docker-fixture-02","jobs":[j]}
        snap=dict(DOCKER_ACCEPTANCE_TARGET,plan=plan)
        self.assertEqual(validate_docker_acceptance(snap),plan)
        with self.assertRaises(ProtocolError):validate_docker_acceptance(dict(snap,blob_sha="a"*40))
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=Workspace(root,Store(Vault()),"p")
            source=b"print(sum([2,3,5]))";(root/"sample-run.py").write_bytes(source);digest=hashlib.sha256(source).hexdigest()
            events=[{"job":"isolated","stage":1,"tool":"local_write","path":"sample-run.py","sha256":digest},
                    {"job":"isolated","stage":2,"tool":"local_read","path":"sample-run.py"}]
            runtime={"batch_isolation_qualification":{"qualified":True,"backend":"docker-linux",
                    "checks":[{"check":x,"passed":True} for x in ("uid/root/network","exception","timeout")]},
                "batch_records":[{"job":"isolated","stage":i,"participant":p} for i,p in enumerate(("GPT","DeepSeek","GPT"))],
                "batch_integrity":{"state":"MATCHED","jobs":1},"usage_missing":0}
            result={"state":"completed","results":[{"status":"PASS","measured_sha256":digest,"evidence":{"sha256":digest,
                "code_executed":True,"observed_write":True,"passed":True,"exit_code":0,"reason":"exit"}}]}
            self.assertEqual(docker_acceptance_receipt(snap,result,runtime,ws,events)["status"],"PASS_LIMITED")
            from app.foundation_interfaces import local_acceptance_summary
            ids=["%032x"%i for i in range(3)]
            ledger={rid:{"provider":p,"model":"g" if p=="GPT" else "d","state":"reported",
                "usage":{"input_tokens":2,"output_tokens":3}} for rid,p in zip(ids,("GPT","DeepSeek","GPT"))}
            runtime.update(provider="Batch",state="completed",project="p",batch_root=str(root),
                batch_snapshot=snap,batch_isolation_host_os="nt",development_request_ids=ids,
                batch_models=["g","d"],requests=3,input_tokens=6,output_tokens=9)
            runtime["docker_acceptance"]=docker_acceptance_receipt(snap,result,runtime,ws,events)
            state={"runs":{"r":runtime},"projects":{"p":{"root":str(root),"acceptance_fixture":True}}}
            report=local_acceptance_summary(state,ledger)
            self.assertEqual(report["routes"]["windows_docker"]["recorded"],1)
            self.assertEqual(report["current_installation_acceptance"],"NOT_VERIFIED")
            runtime["docker_acceptance"]["host_os"]="posix"
            self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["windows_docker"]["recorded"],0)
            runtime["docker_acceptance"]["host_os"]="nt"
            ledger[ids[0]]["state"]="unknown"
            self.assertEqual(local_acceptance_summary(state,ledger)["routes"]["windows_docker"]["recorded"],0)
            result["results"][0]["evidence"]["code_executed"]=False
            self.assertEqual(docker_acceptance_receipt(snap,result,runtime,ws,events)["status"],"NOT_VERIFIED")


class SandboxApprovalGuiTests(unittest.TestCase):
    def test_windows_sandbox_approval_freshness(self):
        import os,sys,tempfile,subprocess
        from pathlib import Path
        if sys.platform!="win32" or os.environ.get("CHAPPY_H06_WINDOWS")!="1":
            self.skipTest("dedicated Windows GUI acceptance")
        root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            env=dict(os.environ,LOCALAPPDATA=str(base/"private-appdata"))
            script=r"""
import sys,os,time
from pathlib import Path
root=Path(sys.argv[1]);base=Path(sys.argv[2]);sys.path.insert(0,str(root))
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(base)
def audit(event,args):
    if event=="socket.connect":
        address=args[1]
        if isinstance(address,tuple) and address[0] in ("127.0.0.1","::1"):return
        raise AssertionError("unexpected socket destination")
    if event in ("socket.getaddrinfo","subprocess.Popen","os.startfile"):
        raise AssertionError("unexpected transport or process")
sys.addaudithook(audit)
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from dev_siwc_live_probe import WindowsVault
from hub_integrated import factory
from app.foundation_python import IsolationSession,IsolatedPython
v=WindowsVault();original=WindowsVault();original.path=v.path.parent/"conversations.dpapi"
original.save({"host_id":"fixture","session":None})
exe=base/"docker.exe";exe.touch()
image="sha256:"+"a"*64
ui=tk.Tk();ui.withdraw();errors=[]
ui.report_callback_exception=lambda *a:errors.append(a[0].__name__)
with patch("tkinter.messagebox.showerror",side_effect=AssertionError("unexpected GUI error")):
    app=factory(ui,v,original);ui.update()
    app.store.change(lambda s:s.update(sandbox_settings={"docker":str(exe),"image":image}))
    app.catalog=[{"slug":"fixture-gpt","display_name":"Fixture GPT"}]
    app.model.configure(values=("Fixture GPT",));app.model.current(0)
    app.sandbox_dialog();ui.update()
    d=next(w for w in ui.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=="隔離Python・自動デバッグ候補")
    def walk(w):
        for c in w.winfo_children():
            yield c
            yield from walk(c)
    def button(label):return next(w for w in walk(d) if isinstance(w,ttk.Button) and w.cget("text")==label)
    verify=button("固定隔離検証");run=button("承認して隔離実行");debug=button("固定修正受入");stop=button("停止")
    entries=[w for w in walk(d) if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox)]
    imageentry=next(w for w in entries if w.get()==image)
    source=next(w for w in walk(d) if isinstance(w,tk.Text) and w.get("1.0","end-1c")=="print(sum([1,2,3]))")
    def stopped(*a):
        stop.invoke();return True
    with patch.object(IsolationSession,"qualify",side_effect=AssertionError("cancelled qualification ran")):
        with patch.object(app,"approve_dialog",side_effect=stopped):verify.invoke()
    assert "sandbox_last_qualification" not in app.store.read()
    # Qualify only the trusted fixture adapter; never run actual Docker here.
    def qualify(self,runner,**kw):
        assert not kw["stopped"]()
        self._qualified=self.identity(runner)
        return {"qualified":True,"backend":"docker-linux","image":runner.image,"checks":[]}
    with patch.object(IsolationSession,"qualify",qualify),patch.object(app,"approve_dialog",return_value=True):
        verify.invoke()
        deadline=time.monotonic()+4
        while run.instate(("disabled",)) and time.monotonic()<deadline:
            ui.update();time.sleep(.02)
    assert not run.instate(("disabled",))
    with patch.object(IsolationSession,"execute",side_effect=AssertionError("cancelled code ran")):
        with patch.object(app,"approve_dialog",side_effect=stopped):run.invoke()
    assert "sandbox_last_result" not in app.store.read()
    def changed(*a):
        source.insert("end","\n# changed");return True
    with patch.object(app,"approve_dialog",side_effect=changed),patch("tkinter.messagebox.showerror") as error:
        run.invoke();assert error.call_count==1
    assert "sandbox_last_result" not in app.store.read()
    with patch.object(app,"approve_dialog",side_effect=stopped):debug.invoke()
    assert not app.store.read().get("runs") and not app.scheduler.jobs
    def change_model(*a):
        app.catalog=[{"slug":"other","display_name":"Other"}];return True
    with patch.object(app,"approve_dialog",side_effect=change_model),patch("tkinter.messagebox.showerror") as error:
        debug.invoke();assert error.call_count==1
    assert not app.store.read().get("runs") and not app.scheduler.jobs
    print("H06_SANDBOX_MODAL_RECHECK PASS qualification stop source model no runtime or Docker dispatch",flush=True)
    # Reuse the real qualification, scheduler, fixed approval, debug loop,
    # provider adapter and ledger. Only Docker and provider I/O are fixtures.
    import hashlib,json
    from app.foundation_python import (ISOLATION_PROBE,DEBUG_ACCEPTANCE_SOURCE,
        DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,debug_acceptance_receipt,build_debug_prompt)
    app.catalog=[{"slug":"fixture-gpt","display_name":"Fixture GPT"}]
    repaired="print(sum([2,3,5]))"
    sources=[];requests=[];approvals=[]
    def docker_run(self,code,*,approve,stopped,timeout=20):
        assert self.image==image and not stopped()
        digest=hashlib.sha256(code.encode()).hexdigest()
        assert approve("ISOLATED PYTHON",{"source":code,"sha256":digest,"image":image,
            "timeout":timeout,"network":"none","host_mounts":False})
        sources.append(code)
        result=dict(backend="docker-linux",source_sha256=digest,image=image,exit_code=0,
            reason="exit",seconds=.01,stdout="",stderr="")
        if code==ISOLATION_PROBE:result["stdout"]="CHAPPY_ISOLATION_OK\n"
        elif code=="raise ValueError('CHAPPY_FIXTURE')":
            result.update(exit_code=1,stderr="ValueError: CHAPPY_FIXTURE\n")
        elif code=="while True: pass":
            assert timeout==2
            result.update(exit_code=137,reason="timeout")
        elif code==DEBUG_ACCEPTANCE_SOURCE:result.update(exit_code=1,stderr="NameError: missing_value\n")
        elif code==repaired:result["stdout"]="10\n"
        else:raise AssertionError("unapproved fixture code")
        return result
    def infer(session,request,**kw):
        requests.append(request)
        assert request["model"]=="fixture-gpt"
        saved=next(iter(app.store.read()["runs"].values()))
        expected=build_debug_prompt(DEBUG_ACCEPTANCE_TASK,DEBUG_ACCEPTANCE_EXPECTED,
            DEBUG_ACCEPTANCE_SOURCE,saved["debug_records"][0])
        assert request["input"][-1]["content"]==expected
        return {"status":"completed","output":[{"type":"message","role":"assistant",
            "content":[{"type":"output_text","text":json.dumps({"source":repaired})}]}],
            "usage":{"input_tokens":12,"output_tokens":7}}
    def approved(title,detail):
        approvals.append(title);return True
    with patch.object(IsolatedPython,"run",docker_run), \
            patch("app.gpt_collaboration_provider.ensure_session",return_value=object()), \
            patch("app.gpt_collaboration_provider.infer_once",side_effect=infer), \
            patch.object(app,"approve_dialog",side_effect=approved):
        verify.invoke()
        deadline=time.monotonic()+5
        while debug.instate(("disabled",)) and time.monotonic()<deadline:
            ui.update();time.sleep(.02)
        assert not debug.instate(("disabled",))
        debug.invoke()
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            ui.update()
            saved=app.store.read().get("runs",{})
            if saved and next(iter(saved.values())).get("debug_acceptance") and not app.scheduler.jobs and not debug.instate(("disabled",)):break
            time.sleep(.02)
        else:raise AssertionError("fixed debug did not finish")
    assert approvals==["固定隔離検証","固定人工試験・一括承認"],approvals
    assert sources==[ISOLATION_PROBE,"raise ValueError('CHAPPY_FIXTURE')","while True: pass",DEBUG_ACCEPTANCE_SOURCE,repaired],sources
    assert len(requests)==1
    row=next(iter(app.store.read()["runs"].values()))
    assert row["state"]=="completed" and row["requests"]==1 and row["tools"]==2 and row["turns"]==2
    assert row["input_tokens"]==12 and row["output_tokens"]==7 and row["usage_missing"]==0
    assert row["debug_acceptance"]["status"]=="PASS_LIMITED",row["debug_acceptance"]
    with app.ledger_lock:_,ledger_rows=app.ledger._rows()
    assert debug_acceptance_receipt(row,ledger_rows)==row["debug_acceptance"]
    # This receipt is strictly disposable fixture evidence, not real Docker or AI.
    print("H06_FIXED_DEBUG_GUI_FIXTURE PASS three qualification probes two executions one simulated request ledger matched",flush=True)
    d.tk.call(d.protocol("WM_DELETE_WINDOW"))
    ui.tk.call(ui.protocol("WM_DELETE_WINDOW"))
assert not errors,errors
"""
            result=subprocess.run([sys.executable,"-I","-c",script,str(root),str(base)],cwd=root,env=env,
                capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn("H06_SANDBOX_MODAL_RECHECK PASS",result.stdout)
            self.assertIn("H06_FIXED_DEBUG_GUI_FIXTURE PASS",result.stdout)
            print(result.stdout.strip())
