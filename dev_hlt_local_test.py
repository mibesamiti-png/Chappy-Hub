"""HLT synthetic transport tests. No actual Lab, accounts, grants or market data."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from app.hlt_local import (Client,Pairing,HLTError,OPS,SCOPE,REQ_KEYS,sign,verify,digest,canonical,
                           validate_request,validate_response,strict_json,validate_tick)

KEY=b"x"*32
PAIR="a"*32
SESSION="b"*32
NOW=1700000000

def reply(req,body):
    return sign(dict(v=1,kind="response",pairing_id=PAIR,session_id=SESSION,
        request_id=req["request_id"],request_sha256=digest(req),op=req["op"],seq=req["seq"],body=body),KEY)

class MockLab:
    """Testing stub, not production host. No real calculations or API."""
    def __init__(self):
        self.receipts={};self.ticks=0;self.calls=0;self.active=True;self.drop=False
    def exchange(self,port,raw):
        self.calls+=1
        req=validate_request(verify(raw,KEY,REQ_KEYS),PAIR,SESSION,NOW)
        op=req["op"];seq=req["seq"]
        if op=="status":
            last=None if not self.receipts else {"seq":self.ticks,"request_sha256":self.receipts[self.ticks][0]}
            body=dict(state="WAITING" if self.active else "STOPPED",app="Chappy-Trading-Lab",app_version="mock",
                      capabilities=list(OPS),scope=SCOPE,authorized=self.active,expires=NOW+100,
                      max_ticks=40,next_seq=self.ticks+1,completed_cycles=0,last_receipt=last,reason=None,
                      research_access="LOCKED",holdout="LOCKED")
        elif op=="tick":
            if not self.active or seq!=self.ticks+1:raise HLTError("MOCK_REFUSED")
            self.ticks+=1
            if req["body"]["response"] is None:
                context={"fixture":"artificial"}
                body=dict(state="NEED_DECISION",request=dict(cycle=1,stage="PLAN",context=context,
                    request_sha256=digest(context)),completed_cycles=0)
            else:
                body=dict(state="SAVED",cycle=1,stage="PLAN",completed_cycles=0)
            self.receipts[seq]=(digest(req),body)
            if self.drop:raise HLTError("HLT_TRANSPORT_UNCERTAIN")
        elif op=="receipt":
            b=req["body"];saved=self.receipts.get(b["seq"])
            body=dict(state="NOT_FOUND",**b)
            if saved and saved[0]==b["request_sha256"]:
                body=dict(state="FOUND",**b,result=saved[1])
        else:
            self.active=False;body=dict(state="STOPPED",reason="USER_STOP")
        return reply(req,body)

class HLTTests(unittest.TestCase):
    def setUp(self):
        self.lab=MockLab();self.intents={};self.receipts={};self.allowed=True
        self.client=self.make_client()
    def intent(self,seq,d):
        if seq in self.intents:return False
        self.intents[seq]=d;return True
    def receipt(self,seq,d,value):
        if self.intents.get(seq)!=d:return False
        self.receipts[seq]=value;return True
    def make_client(self,**kw):
        args=dict(allowed=lambda _:self.allowed,record_intent=self.intent,record_receipt=self.receipt,
                  transport=self.lab.exchange,now=lambda:NOW)
        args.update(kw)
        return Client(Pairing(12345,PAIR,SESSION,KEY),**args)
    def test_shared_fixture_and_authentication(self):
        fixture=json.loads((Path(__file__).parent/"fixtures/hlt_local_v1.json").read_text())
        self.assertEqual(digest(fixture["canonical_vector"]["value"]),fixture["canonical_vector"]["sha256"])
        req=fixture["request"]
        self.assertEqual(validate_request(verify(sign(req,KEY),KEY,REQ_KEYS),PAIR,SESSION,NOW),req)
        vector=fixture["hmac_vector"];self.assertEqual(bytes.fromhex(vector["key_hex"]),KEY)
        self.assertEqual(digest(req),vector["request_sha256"])
        self.assertEqual(json.loads(sign(req,KEY))["mac"],vector["request_mac"])
        raw=reply(req,fixture["mock_need_decision"])
        self.assertEqual(json.loads(raw)["mac"],vector["response_mac"])
        self.assertEqual(validate_response(raw,KEY,req,"Chappy-Trading-Lab"),fixture["mock_need_decision"])
        with self.assertRaises(HLTError):verify(sign(req,KEY),b"z"*32,REQ_KEYS)
        with self.assertRaises(HLTError):validate_request(req,PAIR,SESSION,NOW+61)
        with self.assertRaises(HLTError):validate_request(dict(req,seq=True),PAIR,SESSION,NOW)
        for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":1e999}',b"[]",b" "*65537):
            with self.assertRaises(HLTError):strict_json(raw)
        self.assertNotIn(repr(KEY),repr(Pairing(12345,PAIR,SESSION,KEY)))
    def test_finite_roundtrip_status_decision_receipt_stop(self):
        self.assertTrue(self.client.call("status")["authorized"])
        self.assertEqual(self.lab.ticks,0)
        need=self.client.call("tick",{"response":None},seq=1)["request"]
        value=dict(cycle=need["cycle"],stage=need["stage"],request_sha256=need["request_sha256"],payload={"fixture":"ok"})
        self.assertEqual(self.client.call("tick",{"response":value},seq=2)["state"],"SAVED")
        self.assertEqual(self.client.call("receipt",{"seq":2,"request_sha256":self.intents[2]})["result"],self.receipts[2])
        self.assertEqual(self.lab.ticks,2)
        self.assertEqual(self.client.call("stop")["state"],"STOPPED")
        self.assertFalse(self.client.call("status")["authorized"])
    def test_uncertain_reply_no_retry_read_only_reconciliation(self):
        self.lab.drop=True
        with self.assertRaises(HLTError):self.client.call("tick",{"response":None},seq=1)
        self.assertEqual((self.lab.calls,self.lab.ticks),(1,1));self.assertNotIn(1,self.receipts)
        with self.assertRaises(HLTError):self.client.call("tick",{"response":None},seq=1)
        self.assertEqual(self.lab.calls,1)
        result=self.client.call("receipt",{"seq":1,"request_sha256":self.intents[1]})
        self.assertEqual(result["state"],"FOUND");self.assertEqual(self.lab.ticks,1)
    def test_denied_or_stale_authority_and_bad_context(self):
        self.allowed=False
        with self.assertRaises(HLTError):self.client.call("tick",{"response":None},seq=1)
        self.assertEqual(self.lab.calls,0)
        self.allowed=True
        def transport(port,raw):
            req=verify(raw,KEY,REQ_KEYS)
            return reply(req,dict(state="NEED_DECISION",completed_cycles=0,
                request=dict(cycle=1,stage="PLAN",context={},request_sha256="0"*64)))
        with self.assertRaises(HLTError):self.make_client(transport=transport).call("tick",{"response":None},seq=1)
        self.assertFalse(self.receipts)
        with self.assertRaises(HLTError):validate_tick({"state":"COMPLETE","completed_cycles":2,"reason":"OK"})
    def test_response_binding_and_direction(self):
        def transport(port,raw):
            req=verify(raw,KEY,REQ_KEYS)
            return reply(dict(req,request_id="f"*32),{"state":"STOPPED","reason":"USER_STOP"})
        with self.assertRaises(HLTError):self.make_client(transport=transport).call("stop")
        with self.assertRaises(HLTError):self.make_client(transport=lambda p,r:r).call("status")
    def test_real_loopback_http_to_mock(self):
        lab=self.lab
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.server.path_seen=self.path
                raw=self.rfile.read(int(self.headers["Content-Length"]))
                data=lab.exchange(self.server.server_port,raw)
                self.send_response(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        from app.hlt_local import loopback_post
        with HTTPServer(("127.0.0.1",0),Handler) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                c=Client(Pairing(server.server_port,PAIR,SESSION,KEY),allowed=lambda _:True,
                    record_intent=self.intent,record_receipt=self.receipt,now=lambda:NOW)
                self.assertEqual(c.call("status")["app"],"Chappy-Trading-Lab")
                self.assertEqual(c.call("tick",{"response":None},seq=1)["state"],"NEED_DECISION")
                self.assertEqual(server.path_seen,"/hlt/v1/rpc")
            finally:server.shutdown();worker.join(timeout=5)


class JournalTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from app.foundation_store import Store
        from app.hlt_local import StoreJournal
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"mock-store.json"
        self.path.write_text("{}")
        # File-backed synthetic vault surrogate, not a test of Windows DPAPI.
        class FixtureVault:
            def __init__(self,path):self.path=path
            def load(self):return json.loads(self.path.read_text())
            def save(self,state):
                p=self.path.with_suffix(".tmp");p.write_text(json.dumps(state));p.replace(self.path)
        self.open_store=lambda:Store(FixtureVault(self.path))
        self.pair=Pairing(12345,PAIR,SESSION,KEY)
        self.j=StoreJournal(self.open_store(),self.pair,"fixture",create=True,max_ticks=4)
        self.lab=MockLab()
    def reopen(self):
        from app.hlt_local import StoreJournal
        return StoreJournal(self.open_store(),self.pair,"fixture")
    def client(self,j):
        return Client(self.pair,allowed=lambda _:True,record_intent=j.record_intent,
            record_receipt=j.record_receipt,transport=self.lab.exchange,now=lambda:NOW)
    def test_durable_resume_and_remote_cursor(self):
        c=self.client(self.j)
        self.assertTrue(self.j.check_status(c.call("status")))
        need=c.call("tick",{"response":None},seq=self.j.next_seq())["request"]
        j=self.reopen();c=self.client(j)
        self.assertTrue(j.check_status(c.call("status")));self.assertEqual(j.next_seq(),2)
        answer=dict(cycle=need["cycle"],stage=need["stage"],request_sha256=need["request_sha256"],payload={"fixture":"ok"})
        c.call("tick",{"response":answer},seq=j.next_seq())
        self.assertEqual(self.reopen().next_seq(),3);self.assertEqual(self.lab.ticks,2)
        self.assertNotIn(KEY.hex(),self.path.read_text())
        bad=c.call("status");bad["next_seq"]=4;bad["last_receipt"]["seq"]=3
        with self.assertRaises(HLTError):j.check_status(bad)
    def test_uncertain_after_restart_receipt_only(self):
        c=self.client(self.j);self.lab.drop=True
        with self.assertRaises(HLTError):c.call("tick",{"response":None},seq=1)
        j=self.reopen();c=self.client(j)
        self.assertIsNotNone(j.pending())
        with self.assertRaises(HLTError):j.next_seq()
        with self.assertRaises(HLTError):c.call("tick",{"response":None},seq=2)
        self.assertEqual(self.lab.ticks,1)
        self.assertEqual(j.reconcile(c),"FOUND");self.assertIsNone(self.reopen().pending())
        self.assertEqual(self.lab.ticks,1);self.assertEqual(self.reopen().next_seq(),2)
    def test_missing_remote_receipt_never_replays(self):
        self.j.record_intent(1,"f"*64)
        j=self.reopen()
        self.assertEqual(j.reconcile(self.client(j)),"NOT_FOUND")
        self.assertIsNotNone(j.pending())
        with self.assertRaises(HLTError):j.next_seq()
        self.assertEqual(self.lab.ticks,0)
    def test_no_reset_corruption_limit_stop(self):
        from app.hlt_local import StoreJournal
        with self.assertRaises(HLTError):StoreJournal(self.open_store(),self.pair,"fixture",create=True,max_ticks=40)
        with self.assertRaises(HLTError):StoreJournal(self.open_store(),self.pair,"other")
        self.j.record_intent(1,"a"*64)
        with self.assertRaises(HLTError):self.j.record_receipt(1,"b"*64,{"state":"STOPPED","reason":"USER_STOP","completed_cycles":0})
        self.j.record_receipt(1,"a"*64,{"state":"STOPPED","reason":"USER_STOP","completed_cycles":0})
        with self.assertRaises(HLTError):self.reopen().next_seq()
        self.j.latch_stop()
        self.assertTrue(self.reopen().snapshot()["stop_latched"])
        s=self.open_store()
        s.change(lambda st:st["hlt_sessions"][SESSION]["ticks"][0]["result"].update(completed_cycles=1))
        with self.assertRaises(HLTError):self.reopen()
    def test_missing_local_journal_is_not_created(self):
        self.open_store().change(lambda s:s.pop("hlt_sessions"))
        with self.assertRaises(HLTError):self.reopen()

    def test_signed_stop_observation_is_not_a_saved_receipt(self):
        def blocked(port,raw):
            req=verify(raw,KEY,REQ_KEYS)
            return reply(req,{"state":"STOPPED","reason":"AUTHORITY_INACTIVE","completed_cycles":None})
        c=Client(self.pair,allowed=lambda _:True,record_intent=self.j.record_intent,
            record_receipt=self.j.record_receipt,transport=blocked,now=lambda:NOW)
        self.assertEqual(c.call("tick",{"response":None},seq=1)["state"],"STOPPED")
        j=self.reopen()
        self.assertIsNotNone(j.pending())
        self.assertEqual(j.reconcile(self.client(j)),"NOT_FOUND")
        with self.assertRaises(HLTError):j.next_seq()
        self.assertEqual(self.lab.ticks,0)


class ControllerTests(unittest.TestCase):
    setUp=JournalTests.setUp
    client=JournalTests.client
    def make_runtime(self,max_decisions=2,max_ticks=4):
        from app.foundation_runtime import Runtime,Budget,Control
        from app.hlt_local import DecisionJournal
        rt=Runtime(self.j.store,"hlt-fixture","fixture",
            Budget(turns=max_ticks,requests=max_decisions+1,tools=max_ticks,seconds=90,
                   early_done=False,interval=0),Control())
        dj=DecisionJournal(self.j,rt,create=True,max_decisions=max_decisions,deadline=NOW+90)
        return rt,dj
    def test_finite_runtime_decision_accounting(self):
        from app.hlt_local import run_finite_controller
        rt,dj=self.make_runtime();calls=[]
        original=self.lab.exchange
        def exchange(port,raw):
            req=verify(raw,KEY,REQ_KEYS)
            if req["op"]=="tick" and req["seq"]==3:
                self.lab.ticks+=1
                result=dict(state="COMPLETE",completed_cycles=2,reason="FINITE_CYCLE_BUDGET",scope=SCOPE,
                    computation="SHARED_FIXED_FIXTURE_ONLY",scientific_evaluation="NOT_PERFORMED",
                    independent_review="UNVERIFIED",research_access="LOCKED",holdout="LOCKED")
                self.lab.receipts[3]=(digest(req),result)
                return reply(req,result)
            return original(port,raw)
        c=Client(self.pair,allowed=lambda _:True,record_intent=self.j.record_intent,
            record_receipt=self.j.record_receipt,transport=exchange,now=lambda:NOW)
        def decide(q,r):
            calls.append(q["request_sha256"]);r.before_request()
            r.on_response({"usage":{"input_tokens":7,"output_tokens":3}})
            return {"fixture":"ok"}
        result=run_finite_controller(c,self.j,dj,rt,now=lambda:NOW,allowed=lambda:True,
            egress=lambda q:q["context"]=={"fixture":"artificial"},decide=decide)
        self.assertEqual(result["state"],"COMPLETE");self.assertEqual(len(calls),1)
        self.assertEqual(rt.data["requests"],1);self.assertEqual(rt.data["tools"],3)
        self.assertEqual(rt.data["input_tokens"],7);self.assertEqual(rt.data["state"],"completed")
        self.assertEqual(len(dj.snapshot()["decisions"]),1)
    def test_decision_reuse_and_changed_context_refusal(self):
        from app.hlt_local import DecisionJournal
        rt,dj=self.make_runtime();q=self.client(self.j).call("tick",{"response":None},seq=1)["request"];calls=[]
        def decide(q,r):
            calls.append(1);r.before_request();r.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
            return {"fixture":"ok"}
        kw=dict(allowed=lambda _:True,now=lambda:NOW,decide=decide)
        a=dj.resolve(q,**kw)
        reopened=DecisionJournal(self.j,rt)
        self.assertEqual(reopened.resolve(q,**kw),a);self.assertEqual(calls,[1])
        changed=dict(q,context={"fixture":"changed"},request_sha256=digest({"fixture":"changed"}))
        with self.assertRaises(HLTError):reopened.resolve(changed,**kw)
        with self.assertRaises(HLTError):reopened.resolve(q,**dict(kw,allowed=lambda _:False))
        with self.assertRaises(HLTError):reopened.clock(NOW-1)
    def test_uncertain_model_never_replayed(self):
        from app.hlt_local import DecisionJournal
        rt,dj=self.make_runtime();q=self.client(self.j).call("tick",{"response":None},seq=1)["request"];calls=[]
        def fail(q,r):
            calls.append(1);r.before_request();raise HLTError("FIXTURE_UNKNOWN")
        kw=dict(allowed=lambda _:True,now=lambda:NOW,decide=fail)
        with self.assertRaises(HLTError):dj.resolve(q,**kw)
        with self.assertRaises(HLTError):DecisionJournal(self.j,rt).resolve(q,**kw)
        self.assertEqual(calls,[1]);self.assertEqual(rt.data["requests"],1)

    def test_decision_requires_exact_saved_request_and_initial_state(self):
        from app.hlt_local import DecisionJournal
        rt,dj=self.make_runtime();calls=[]
        q=dict(cycle=1,stage="PLAN",context={},request_sha256=digest({}))
        kw=dict(allowed=lambda _:True,now=lambda:NOW,decide=lambda *args:calls.append(1))
        with self.assertRaises(HLTError):dj.resolve(q,**kw)
        self.assertEqual(calls,[])
        self.client(self.j).call("tick",{"response":None},seq=1)
        with self.assertRaises(HLTError):dj.resolve(q,**kw)
        self.assertEqual(calls,[])
        self.j.store.change(lambda s:s.pop("hlt_decisions"))
        with self.assertRaises(HLTError):DecisionJournal(self.j,rt,create=True,max_decisions=2,deadline=NOW+90)


class SavedProjectTests(unittest.TestCase):
    def setUp(self):
        from app.foundation_store import Store
        from app.hlt_local import SavedProjectBinding,STAGES
        from copy import deepcopy
        class Vault:
            def __init__(self):self.state={"projects":{"p":{"root":"fixture-root"}}}
            def load(self):return deepcopy(self.state)
            def save(self,s):self.state=deepcopy(s)
        self.store=Store(Vault());self.p=Pairing(12345,PAIR,SESSION,KEY)
        self.roles={s:dict(provider="GPT",model="fixture") for s in STAGES}
        self.binding=SavedProjectBinding.provision(self.store,"p",self.p,issued=NOW,deadline=NOW+90,
            max_ticks=4,max_decisions=2,tokens=100,roles=self.roles,approved=True)
    def test_restore_scope_and_revoke_no_reset(self):
        from app.hlt_local import SavedProjectBinding
        from app.foundation_runtime import Control
        b=SavedProjectBinding(self.store,"p",SESSION)
        self.assertTrue(b.active(NOW));self.assertFalse(b.active(NOW+90))
        j,rt,dj=b.prepare(Control(),now=NOW)
        rt.state("stopped")
        restored=SavedProjectBinding(self.store,"p",SESSION)
        j2,r2,d2=restored.prepare(Control(),now=NOW+1)
        self.assertEqual(r2.id,rt.id);self.assertEqual(r2.budget.tokens,100)
        restored.revoke()
        self.assertFalse(SavedProjectBinding(self.store,"p",SESSION).active(NOW+1))
        with self.assertRaises(HLTError):restored.prepare(Control(),now=NOW+1)
        with self.assertRaises(HLTError):SavedProjectBinding.provision(self.store,"p",self.p,issued=NOW,
            deadline=NOW+90,max_ticks=4,max_decisions=2,tokens=100,roles=self.roles,approved=True)
    def test_project_or_active_role_change_refuses(self):
        self.store.change(lambda s:s["hlt_project_bindings"][SESSION]["roles"]["PLAN"].update(model="other"))
        with self.assertRaises(HLTError):self.binding.active(NOW)
        self.store.change(lambda s:s["projects"]["p"].update(root="changed-root"))
        from app.hlt_local import SavedProjectBinding
        with self.assertRaises(HLTError):SavedProjectBinding(self.store,"p",SESSION)


    def test_lab_pairing_record_exact_and_masked(self):
        from app.hlt_local import import_pairing_record
        rec=dict(schema=1,app="Chappy-Trading-Lab",scope=SCOPE,port=12345,
                 pairing_id=PAIR,session_id=SESSION,key_hex=KEY.hex())
        p=import_pairing_record(json.dumps(rec))
        self.assertEqual(p,self.p);self.assertNotIn(KEY.hex(),repr(p))
        for bad in (dict(rec,port=True),dict(rec,scope="MARKET"),dict(rec,extra=1),dict(rec,key_hex="x")):
            with self.assertRaises(HLTError):import_pairing_record(json.dumps(bad))
    def test_bound_run_refuses_unbound_or_changed_identity(self):
        from app.hlt_local import BoundRun,SavedProjectBinding
        from app.foundation_runtime import Scheduler
        # Existing older fixture binding has no provider-identity consent.
        svc=BoundRun(self.binding,Scheduler(),None,threading.RLock(),vault=None,
            catalog=[],deepseek_key=None,current_identity=lambda _:{"GPT":"a"*64},now=lambda:NOW)
        self.assertFalse(svc.authorized())
        with self.assertRaises(HLTError):svc.submit()
        self.store.change(lambda s:s["hlt_project_bindings"][SESSION].update(provider_identity={"GPT":"a"*64}))
        b=SavedProjectBinding(self.store,"p",SESSION)
        current=[{"GPT":"a"*64}]
        svc=BoundRun(b,Scheduler(),None,threading.RLock(),vault=None,catalog=[],
            deepseek_key=None,current_identity=lambda _:current[0],now=lambda:NOW)
        self.assertTrue(svc.authorized())
        current[0]={"GPT":"b"*64}
        self.assertFalse(svc.authorized())
        with self.assertRaises(HLTError):svc.submit()
        current[0]={"GPT":"a"*64};svc.stop_local()
        self.assertFalse(svc.authorized())


class RealPlanRegressionTests(unittest.TestCase):
    def test_no_proposal_explanation_is_rejected_before_lab_mutation(self):
        from app.hlt_local import validate_provider_payload,HLTError
        template=dict(schema=1,request_id='a'*64,kind='no_proposal',data_scope='NONE',
            question='',novelty='',method='',expected_evidence='',stop_condition='',
            budget_minutes=0,max_tests=0,prior_tasks=[])
        observed=dict(template,stop_condition='Stop: the budget permits no tests, and no prior evaluation is available to support a conclusion about the fixed four-/six-minute session-boundary fixture.')
        with self.assertRaisesRegex(HLTError,'HLT_PROVIDER_NO_PROPOSAL'):
            validate_provider_payload(observed,template)
        validate_provider_payload(template,template)
        nested=dict(schema=1,proposal=observed)
        with self.assertRaisesRegex(HLTError,'HLT_PROVIDER_NO_PROPOSAL'):
            validate_provider_payload(nested,dict(schema=1,proposal=template))


class AssignedAcceptanceTests(unittest.TestCase):
    def request(self):
        from app.hlt_local import digest
        ctx=dict(record=dict(schema=1,scope="PROPOSAL_ONLY",queue_sha256="a"*64,
            research_access="LOCKED",holdout="LOCKED"),previous=None)
        return dict(cycle=1,stage="PLAN",context=ctx,request_sha256=digest(ctx))
    def test_assigned_task_and_valid_abstention(self):
        from app.hlt_local import acceptance_prompt,trading_lab_template,validate_acceptance_payload
        q=self.request();t=trading_lab_template(q);p=acceptance_prompt(q,t)
        self.assertIn("KNOWN engineering test",p);self.assertIn("four consecutive",p)
        self.assertIn("six consecutive",p);self.assertIn("not the grant",p)
        self.assertIn("Do not assert measurements before they arrive",p)
        from app.hlt_local import model_response_template
        self.assertEqual(json.loads(p.split("\n")[-1])["response_template"],model_response_template(t))
        validate_acceptance_payload(t,t,q)
        value=dict(t,kind="synthetic_method",question="Does joining sessions cross a boundary?",
            novelty="Fixed engineering check only",method="Compare complete 5-minute bars",
            expected_evidence="Bar and tail counts",stop_condition="Stop after fixed comparison",budget_minutes=5,max_tests=1)
        validate_acceptance_payload(value,t,q)
        for bad in (dict(value,budget_minutes=0),dict(value,max_tests=True),dict(value,kind="descriptive_research"),
                    dict(value,method=""),dict(value,prior_tasks=["CTL-001"])):
            with self.assertRaises(HLTError):validate_acceptance_payload(bad,t,q)
    def test_followup_binding_refuses_unrelated_task(self):
        from app.hlt_local import digest,trading_lab_template,validate_acceptance_payload,acceptance_prompt
        q=self.request();q["cycle"]=2
        prior=dict(next_question="Reconcile volume",next_method="Use saved counts",next_expected_evidence="Volume and tails",
                   next_stop_condition="Stop after reconciliation",budget_minutes=5,max_tests=1)
        q["context"]["previous"]={"response":prior};q["request_sha256"]=digest(q["context"])
        t=trading_lab_template(q)
        v=dict(t,kind="synthetic_method",question=prior["next_question"],method=prior["next_method"],
            novelty="Second engineering check",expected_evidence=prior["next_expected_evidence"],
            stop_condition=prior["next_stop_condition"],budget_minutes=5,max_tests=1)
        validate_acceptance_payload(v,t,q)
        self.assertIn("verbatim",acceptance_prompt(q,t))
        with self.assertRaises(HLTError):validate_acceptance_payload(dict(v,question="Unrelated topic"),t,q)


    def test_model_protocol_mapping_preserves_valid_judgment_and_rejects_bad_scope(self):
        from app.hlt_local import (trading_lab_template,model_response_template,assemble_provider_payload,
            validate_provider_payload,validate_acceptance_payload)
        q=self.request();t=trading_lab_template(q)
        # Reproduce the reported kind mismatch using synthetic fixture IDs/text.
        ai=dict(model_response_template(t),kind="proposal",question="How do boundary counts differ?",
            method="synthetic_method: compare the existing four- and six-minute sessions",
            novelty="Assigned engineering comparison, no scientific novelty claimed",
            expected_evidence="Complete bars, tails, summed volume and boundary-spanning count",
            stop_condition="Stop after one fixed comparison",budget_minutes=1,max_tests=1)
        wire=assemble_provider_payload(ai,t)
        self.assertEqual(wire["kind"],"synthetic_method")
        self.assertEqual(wire["method"],ai["method"])
        self.assertEqual(wire["request_id"],t["request_id"])
        validate_provider_payload(wire,t);validate_acceptance_payload(wire,t,q)
        legacy=dict(wire,kind="proposal")
        self.assertEqual(assemble_provider_payload(legacy,t),wire)
        for bad in (dict(ai,kind="unknown"),dict(legacy,data_scope="MARKET"),dict(legacy,request_id="x"),
                    dict(ai,request_id=t["request_id"])):
            with self.assertRaises(HLTError):assemble_provider_payload(bad,t)
        for bad in (dict(ai,budget_minutes=31),dict(ai,method=""),dict(ai,kind="no_proposal")):
            with self.assertRaises(HLTError):validate_acceptance_payload(assemble_provider_payload(bad,t),t,q)
        abstain=dict(model_response_template(t),kind="no_proposal",budget_minutes=0,max_tests=0)
        self.assertEqual(assemble_provider_payload(abstain,t),t)
        validate_acceptance_payload(t,t,q)


    def test_followup_model_chooses_continuation_hub_copies_prior_exactly(self):
        from app.hlt_local import (digest,trading_lab_template,model_response_template,assemble_provider_payload,
            validate_provider_payload,validate_acceptance_payload,acceptance_prompt)
        q=self.request();q["cycle"]=2
        prior=dict(decision="propose",next_question="Reconcile volume",next_method="Use saved counts",
            next_expected_evidence="Use the same saved result",next_stop_condition="Stop after reconciliation",
            budget_minutes=5,max_tests=1)
        q["context"]["previous"]={"response":prior};q["request_sha256"]=digest(q["context"])
        t=trading_lab_template(q)
        ai=dict(kind="proposal",novelty="Assigned engineering reconciliation")
        self.assertEqual(set(model_response_template(t,q)),{"kind","novelty"})
        self.assertEqual(json.loads(acceptance_prompt(q,t).split("\n")[-1])["response_template"],model_response_template(t,q))
        v=assemble_provider_payload(ai,t,q)
        for k in ("question","method","expected_evidence","stop_condition"):
            self.assertEqual(v[k],prior["next_"+k])
        self.assertEqual((v["budget_minutes"],v["max_tests"]),(5,1))
        validate_provider_payload(v,t);validate_acceptance_payload(v,t,q)
        # Reproduce the observed one-word paraphrase in a legacy full reply.
        old=dict(v,expected_evidence="Use the same saved measured result")
        with self.assertRaisesRegex(HLTError,"HLT_PROVIDER_NEXT_PLAN"):
            validate_acceptance_payload(assemble_provider_payload(old,t,q),t,q)
        for bad in (dict(ai,expected_evidence="Changed evidence"),dict(ai,budget_minutes=6),dict(ai,kind="unknown"),
                    dict(ai,kind="no_proposal")):
            with self.assertRaises(HLTError):assemble_provider_payload(bad,t,q)
        self.assertEqual(assemble_provider_payload(dict(kind="no_proposal",novelty=""),t,q),t)
        self.assertEqual(prior["next_expected_evidence"],"Use the same saved result")

class QA01ReviewBoundaryTests(unittest.TestCase):
    def fixture(self,stage="CRITIQUE",cycle=2):
        from app.hlt_local import REVIEW_AXES,trading_lab_template
        proposal={"method":"Use fixed saved result"}
        if stage=="CRITIQUE":
            ctx={"record":{"schema":1,"scope":"REVIEW_ONLY","queue_sha256":"a"*64,
                "proposal_sha256":digest(proposal)},"proposal":proposal}
        else:
            revision={"response":{"proposal":proposal}}
            ctx={"record":{"schema":1,"scope":"FINAL_REVIEW_ONLY","queue_sha256":"a"*64,
                "revision_sha256":digest(revision["response"])},"revision":revision}
        q=dict(cycle=cycle,stage=stage,context=ctx,request_sha256=digest(ctx))
        template=trading_lab_template(q)
        value=dict(template,assessments={axis:{"status":"supported","evidence":"Check saved receipt."} for axis in REVIEW_AXES})
        field="improvement" if stage=="CRITIQUE" else "conclusion"
        value[field]="Verify the discarded tails against the saved receipt."
        return q,template,value,field

    def test_qa01_review_length_boundaries_and_prompt_margin(self):
        from app.hlt_local import acceptance_prompt,validate_acceptance_payload,validate_review_measurement_boundary
        for stage in ("CRITIQUE","REASSESS"):
            q,t,v,field=self.fixture(stage)
            prompt=acceptance_prompt(q,t)
            self.assertIn("at most 180 characters",prompt)
            self.assertIn("aim for 120 characters",prompt)
            self.assertIn("does not contain a verified measurement receipt",prompt)
            self.assertIn("no numeric characters",prompt)
            for length in (299,300):
                candidate=dict(v,**{field:"a"*length})
                validate_acceptance_payload(candidate,t,q)
                validate_review_measurement_boundary(candidate,q)
            with self.assertRaisesRegex(HLTError,"HLT_PROVIDER_REVIEW_TEXT"):
                validate_acceptance_payload(dict(v,**{field:"a"*301}),t,q)

    def test_qa01_review_no_unverified_numeric_glyphs_or_rewrite(self):
        from app.hlt_local import validate_acceptance_payload,validate_review_measurement_boundary
        from copy import deepcopy
        for stage in ("CRITIQUE","REASSESS"):
            for cycle in (1,2):
                q,t,v,field=self.fixture(stage,cycle)
                before=deepcopy(v)
                validate_review_measurement_boundary(v,q)
                self.assertEqual(v,before)
                for phrase in ("Tail 8 minutes","Tail ８ minutes","Tail Ⅷ minutes"):
                    candidate=dict(v,**{field:phrase})
                    validate_acceptance_payload(candidate,t,q) # historical wire acceptance unchanged
                    with self.assertRaisesRegex(HLTError,"HLT_REVIEW_NUMERIC_TEXT"):
                        validate_review_measurement_boundary(candidate,q)
                candidate=deepcopy(v)
                candidate["assessments"]["efficiency"]["evidence"]="Volume 10."
                with self.assertRaisesRegex(HLTError,"HLT_REVIEW_NUMERIC_TEXT"):
                    validate_review_measurement_boundary(candidate,q)
                # Text is not semantically proven by the glyph guard.
                validate_review_measurement_boundary(dict(v,**{field:"Tail eight minutes"}),q)
        validate_review_measurement_boundary({"observed":{"metric":1}},{"stage":"ANALYSIS"})
