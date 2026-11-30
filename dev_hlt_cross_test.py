"""Cross-repository synthetic acceptance against pinned real Lab source.
No installed PC, credentials, actual API, private data or scientific evaluation.
Run with CHAPPY_HLT_LAB pointing at reviewed public candidate checkout.
"""
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from functools import partial

from app.hlt_local import Client,Pairing,StoreJournal,DecisionJournal,ProviderDecision,run_finite_controller,trading_lab_template,SavedProjectBinding,STAGES
from app.foundation_store import Store
from app.foundation_runtime import Runtime,Budget,Control
from app.collaboration_ledger import Ledger

class Vault:
    def __init__(self):self.state={}
    def load(self):
        from copy import deepcopy
        return deepcopy(self.state)
    def save(self,s):
        from copy import deepcopy
        self.state=deepcopy(s)

@unittest.skipUnless(os.environ.get("CHAPPY_HLT_LAB"),"pinned Lab checkout required")
class CrossRepositoryTests(unittest.TestCase):
    def wait_for_fixture_run(self,scheduler,store,rid):
        """Bounded CI watchdog, not a production runtime limit.

        Stay inside the mocked provider context until completion or cancellation.
        Slow hosted Windows durable writes previously exceeded 15 seconds.
        Report only synthetic progress counters on timeout, never response text.
        """
        import time
        def pending():
            with scheduler.lock:return rid in scheduler.jobs
        started=time.monotonic()
        deadline=started+60
        while pending() and time.monotonic()<deadline:time.sleep(.02)
        elapsed=round(time.monotonic()-started,3)
        saved=store.read()["runs"][rid]
        progress={k:saved.get(k) for k in ("state","phase","requests","tools","turns")}
        print("HLT_FIXTURE_WAIT",json.dumps({"seconds":elapsed,**progress}),flush=True)
        if pending():
            scheduler.stop(rid)
            drain=time.monotonic()+15
            while pending() and time.monotonic()<drain:time.sleep(.02)
            self.fail("HLT fixture watchdog exceeded 60s; cancellation drain="+str(not pending())+
                      "; progress="+json.dumps(progress))

    def test_two_cycles_real_lab_http_kernel_and_existing_providers(self):
        from unittest.mock import patch
        root=Path(os.environ["CHAPPY_HLT_LAB"]).resolve()
        sys.path[:0]=[str(root/"operations"),str(root/"tests")]
        import runner_hlt_host as host
        import runner_hlt_journal as lj
        import test_runner_zip_synthetic_cycles as labtest
        from app import gpt_collaboration_provider as gpt
        f=labtest.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        pair="a"*32;sid=f.session["session_id"];key=b"x"*32
        # Kernel's synthetic clock is already fixed to 101.
        now=lambda:f.now
        lj.provision(f.root,pair,sid,40)
        cancel=threading.Event();mutation=threading.Lock()
        binding_host=host.LocalCycleHost(f.root,f.s,key=key,pairing_id=pair,session_id=sid,now=now,
            pairing_valid=lambda:True,execution_allowed=lambda _:f.allow,context_allowed=lambda _:f.allow,
            execution_lock=f.lock,cancel=cancel,app_version="0.8.49")
        # Reserve a loopback port for this test only, then use the real Lab listener.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        with binding_host.listener(port) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                store=Store(Vault());p=Pairing(port,pair,sid,key)
                store.change(lambda s:s.update(projects={"fixture":{"root":str(f.root)}}))
                roles={stage:dict(provider="DeepSeek",model="deepseek-flash") if stage in ("CRITIQUE","REASSESS") else dict(provider="GPT",model="fixture-model") for stage in STAGES}
                binding=SavedProjectBinding.provision(store,"fixture",p,issued=now(),deadline=600,max_ticks=40,
                    max_decisions=10,tokens=30000,roles=roles,approved=True)
                binding=SavedProjectBinding(store,"fixture",sid)
                j,rt,dj=binding.prepare(Control(),now=now())
                c=Client(binding.pairing(),allowed=lambda _:binding.active(now()) and not cancel.is_set(),
                    record_intent=j.record_intent,record_receipt=j.record_receipt,now=now)
                ledger=Ledger(Vault());calls=[];pending=[]
                def template(q):
                    ctx=q["context"];stage=q["stage"]
                    # Existing Lab fixture supplies valid synthetic answers, not actual AI judgments.
                    value=f.answer({"request":q})["payload"]
                    pending[:]=[value]
                    result=trading_lab_template(q)
                    self.assertEqual(set(result),set(value))
                    for key in ('schema','request_id','proposal_sha256','critique_sha256','revision_sha256','revision','result_sha256','observed'):
                        if key in result:self.assertEqual(result[key],value[key])
                    return result
                def fake_response(name):
                    calls.append(name)
                    return {"status":"completed","output":[{"type":"message","role":"assistant",
                        "content":[{"type":"output_text","text":json.dumps(pending[0])}]}],
                        "usage":{"input_tokens":7,"output_tokens":3}}
                class FakeDeepSeek:
                    def response(self,*args,**kwargs):return fake_response("DeepSeek")
                provider=ProviderDecision(ledger,threading.RLock(),
                    select=binding.select,
                    template=template,egress=lambda name,model,q:binding.egress(name,model,q,now()),vault=Vault(),
                    catalog=[{"slug":"fixture-model"}],deepseek_client=FakeDeepSeek())
                with patch.object(gpt,"ensure_session",return_value=object()),patch.object(gpt,"text_request",return_value={}),\
                     patch.object(gpt,"infer_once",side_effect=lambda *args,**kw:fake_response("GPT")):
                    result=run_finite_controller(c,j,dj,rt,now=now,allowed=lambda:binding.active(now()),egress=lambda q:binding.active(now()),decide=provider)
                self.assertEqual(result["state"],"STOPPED")
                self.assertEqual(result["reason"],"EVALUATOR_STOP")
                self.assertEqual(result["completed_cycles"],2)
                self.assertEqual(f.computations,1);self.assertEqual(f.f.comments,[])
                self.assertEqual(len(calls),8);self.assertEqual(rt.data["requests"],8)
                self.assertEqual(rt.data["input_tokens"],56);self.assertEqual(rt.data["output_tokens"],24)
                self.assertEqual(len(dj.snapshot()["decisions"]),8)
                self.assertEqual(len(j.snapshot()["ticks"]),18)
                _,rows=ledger._rows()
                self.assertEqual(len(rows),8);self.assertTrue(all(row["state"]=="reported" for row in rows.values()))
                self.assertEqual(set(calls),{"GPT","DeepSeek"})
                self.assertEqual(result["independent_review"],"UNVERIFIED")
                self.assertEqual(result["scientific_evaluation"],"NOT_PERFORMED")
            finally:server.shutdown();worker.join(timeout=5)

    def test_bound_run_uses_existing_scheduler_and_saved_terminal_without_replay(self):
        import time
        from unittest.mock import patch
        from app.hlt_local import BoundRun,digest
        from app.foundation_runtime import Scheduler
        from app import gpt_collaboration_provider as gpt
        root=Path(os.environ["CHAPPY_HLT_LAB"]).resolve()
        sys.path[:0]=[str(root/"operations"),str(root/"tests")]
        import runner_hlt_host as host
        import runner_hlt_journal as lj
        import test_runner_zip_synthetic_cycles as labtest
        f=labtest.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        pairid="e"*32;sid=f.session["session_id"];key=b"z"*32
        now=lambda:f.now
        lj.provision(f.root,pairid,sid,40)
        cancel=threading.Event()
        lab=host.LocalCycleHost(f.root,f.s,key=key,pairing_id=pairid,session_id=sid,now=now,
            pairing_valid=lambda:True,execution_allowed=lambda _:f.allow,context_allowed=lambda _:f.allow,
            execution_lock=f.lock,cancel=cancel,app_version="0.8.61" if os.environ.get("CHAPPY_JI01")=="1" else "0.8.50")
        ji01=os.environ.get("CHAPPY_JI01")=="1"
        if ji01:
            import runner_research_store as lab_store
            import test_runner_migration_preflight as migration
            source=migration.PreflightTests("test_lab_owned_store_direct_pair_no_intermediate")
            source.setUp();self.addCleanup(source.doCleanups)
            outputs,data=source.output_pair()
            db_path=f.root/"research_store.sqlite"
            baseline=lab_store.import_pair(source.path,outputs,db_path,approved=True,approved_artifacts=list(data))
            storage_binding=lab_store.store_binding(db_path)
            lab.bind_lab_storage(db_path,storage_allowed=lambda:f.allow,expected_binding=storage_binding)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        server=lab.listener(port)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        store=Store(Vault());p=Pairing(port,pairid,sid,key)
        store.change(lambda s:s.update(projects={"fixture":{"root":str(f.root)}}))
        roles={stage:dict(provider="GPT",model="fixture-model") for stage in STAGES}
        identity={"GPT":"d"*64}
        binding=SavedProjectBinding.provision(store,"fixture",p,issued=101,deadline=600,
            max_ticks=40,max_decisions=10,tokens=30000,roles=roles,approved=True,
            provider_identity=identity)
        scheduler=Scheduler()
        ledger=Ledger(Vault());calls=[]
        def infer(_session,prompt,**_kw):
            context=json.loads(prompt.split("\n")[-1])
            q={k:context[k] for k in ("cycle","stage","context")}
            q["request_sha256"]=digest(q["context"])
            calls.append(q["stage"])
            value=f.answer({"request":q})["payload"]
            if q["stage"]=="ANALYSIS":
                from app.hlt_local import HLT_MEASUREMENT_UNITS
                self.assertIn("silently self-check each field/value/unit",prompt)
                self.assertIn("CURRENT receipt",prompt)
                self.assertNotIn("applicable_fields",prompt)
                self.assertNotIn("history_status",prompt)
                value=dict(value,numeric_claims=[{"field":k,"value":v,"unit":HLT_MEASUREMENT_UNITS[k]}
                                                for k,v in value["observed"].items()])
            return {"output":[{"type":"message","role":"assistant",
                "content":[{"type":"output_text","text":json.dumps(value)}]}],
                "usage":{"input_tokens":7,"output_tokens":3}}
        service=BoundRun(binding,scheduler,ledger,threading.RLock(),vault=Vault(),
            catalog=[{"slug":"fixture-model"}],deepseek_key=None,
            current_identity=lambda _:identity,now=now)
        with patch.object(gpt,"ensure_session",return_value=object()),\
             patch.object(gpt,"text_request",side_effect=lambda model,messages,catalog:messages[-1]["content"]),\
             patch.object(gpt,"infer_once",side_effect=infer):
            rid=service.submit()
            self.wait_for_fixture_run(scheduler,store,rid)
        self.assertNotIn(rid,scheduler.jobs)
        saved=store.read()["runs"][rid]
        self.assertEqual(saved["hlt_terminal"]["completed_cycles"],2)
        self.assertEqual(saved["hlt_terminal"]["reason"],"EVALUATOR_STOP")
        self.assertEqual(len(calls),8)
        self.assertEqual(f.computations,1)
        self.assertEqual(saved["requests"],8)
        self.assertEqual(len(store.read()["hlt_sessions"][sid]["ticks"]),18)
        analyses=[x for x in saved["hlt_provider_attempts"] if x["stage"]=="ANALYSIS"]
        self.assertEqual(len(analyses),2)
        self.assertTrue(all(x["numeric_review"]["status"]=="ALL_TYPED_VALUES_MATCH" for x in analyses))
        self.assertTrue(all(len(x["numeric_review"]["comparisons"])==7 for x in analyses))
        self.assertTrue(all(x["prevention_preflight"]["rule"]=="RECEIPT_SELF_CHECK_V1" for x in analyses))
        self.assertTrue(all(x["prevention_preflight"]["fields_checked"]==7 for x in analyses))
        self.assertTrue(all(x["prevention_preflight"]["history_status"]=="CHECKED" for x in analyses))
        self.assertTrue(all(x["prevention_preflight"]["applicable_fields"]==[] for x in analyses))
        self.assertTrue(all(x["prevention_preflight"]["external_egress"]=="NOT_AUTHORIZED" for x in analyses))
        from app.hlt_local import capture_verified_terminal_memory,local_knowledge_facts
        from app.foundation_store import LocalKnowledge
        captured=saved["hlt_memory_capture"]
        self.assertEqual((captured["status"],captured["count"]),("CAPTURED",7))
        self.assertEqual(captured["external_egress"],"NOT_AUTHORIZED")
        rows=LocalKnowledge(store,"fixture").inspect(local_knowledge_facts)
        self.assertEqual({r["id"] for r in rows},set(captured["knowledge_ids"]))
        self.assertTrue(all(r["verification"]=="RECEIPT_BOUND" for r in rows))
        stable=store.read()
        self.assertEqual(capture_verified_terminal_memory(store,"fixture",rid),captured)
        self.assertEqual(store.read(),stable)
        from copy import deepcopy
        old=Vault();old.save(stable)
        for item in old.state["runs"][rid]["hlt_provider_attempts"]:item.pop("numeric_review",None)
        old_before=old.load()
        self.assertEqual(capture_verified_terminal_memory(Store(old),"fixture",rid)["status"],"NOT_ELIGIBLE")
        self.assertEqual(old.load(),old_before)
        old.save(stable)
        item=next(x for x in old.state["runs"][rid]["hlt_provider_attempts"] if x["stage"]=="ANALYSIS")
        item["provider_response_sha256"]="0"*64
        from app.hlt_local import HLTError
        old_before=old.load()
        with self.assertRaisesRegex(HLTError,"HLT_TYPED_CAPTURE_RESPONSE"):
            capture_verified_terminal_memory(Store(old),"fixture",rid)
        self.assertEqual(old.load(),old_before)
        from app.hlt_local import verify_hlt_analysis_claims,HLTError,HLT_MEASUREMENT_UNITS
        before=store.read()
        q=next(t["result"]["request"] for t in before["hlt_sessions"][sid]["ticks"]
               if (t["result"] or {}).get("request",{}).get("stage")=="ANALYSIS")
        good=[{"field":k,"value":v,"unit":HLT_MEASUREMENT_UNITS[k]} for k,v in q["context"]["record"]["public"]["result"].items()]
        wrong=[{**c,"value":4} if c["field"]=="joined_tail_minutes" else c for c in good]
        check=verify_hlt_analysis_claims(before,rid,q,wrong)
        self.assertEqual(check["status"],"HOLD_MISMATCH")
        self.assertEqual(next(x["status"] for x in check["comparisons"] if x["field"]=="joined_tail_minutes"),"VALUE_MISMATCH")
        with self.assertRaisesRegex(HLTError,"HLT_TYPED_CLAIMS_FORMAT"):
            verify_hlt_analysis_claims(before,rid,q,good[:-1])
        self.assertEqual(store.read(),before)
        # A duplicate submit cannot create a new run or a new model attempt.
        with self.assertRaises(ValueError):service.submit()
        self.assertEqual(len(calls),8)
        if ji01:
            # Compare full signed receipt, not the smaller display projection.
            import contextlib,sqlite3,subprocess
            ticks=store.read()["hlt_sessions"][sid]["ticks"]
            terminal=ticks[-1]["result"]
            self.assertEqual(terminal["completed_cycles"],2)
            self.assertEqual(lab.lab_storage_state,"SAVED")
            with contextlib.closing(sqlite3.connect(db_path.as_uri()+"?mode=ro",uri=True)) as db:
                saved_rows=db.execute("SELECT session_id,raw FROM lab_terminals").fetchall()
            self.assertEqual([(x,json.loads(y)) for x,y in saved_rows],[(sid,terminal)])
            self.assertEqual(lab_store.inspect_store(db_path,verify_artifacts=True),baseline)
            self.assertEqual(lab_store.store_binding(db_path),storage_binding)
            child="""import json,sqlite3,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import runner_research_store as store
path=Path(sys.argv[2]).resolve()
store.inspect_store(path,verify_artifacts=True)
with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
    print(json.dumps([(sid,json.loads(raw)) for sid,raw in db.execute('SELECT session_id,raw FROM lab_terminals')],sort_keys=True))
"""
            reopened=json.loads(subprocess.check_output([sys.executable,"-c",child,str(root/"operations"),str(db_path)],
                                                        text=True,timeout=30))
            self.assertEqual(reopened,[[sid,terminal]])
            committed=db_path.read_bytes()
            peer_before=lj.status(f.root,pairid,sid)
            restored=host.LocalCycleHost(f.root,f.s,key=key,pairing_id=pairid,session_id=sid,now=now,
                pairing_valid=lambda:True,execution_allowed=lambda _:f.allow,context_allowed=lambda _:f.allow,
                execution_lock=f.lock,cancel=threading.Event(),app_version="0.8.61")
            restored.bind_lab_storage(db_path,storage_allowed=lambda:f.allow,expected_binding=storage_binding)
            self.assertEqual(restored.recover_lab_terminal(),"SAVED")
            self.assertEqual(db_path.read_bytes(),committed)
            self.assertEqual(lj.status(f.root,pairid,sid),peer_before)
            self.assertEqual(f.computations,1)
            self.assertEqual(len(calls),8)
            self.assertEqual(store.read(),before)
            f.allow=False
            self.assertEqual(restored.recover_lab_terminal(),"NEEDS_REVIEW")
            self.assertEqual(db_path.read_bytes(),committed)
            self.assertEqual(lj.status(f.root,pairid,sid),peer_before)
            print("JI01_CROSS_TERMINAL",json.dumps({"cycles":2,"ticks":18,"mock_decisions":8,
                "computations":1,"typed_facts":7,"lab_terminal_rows":1,
                "terminal_digest":digest(terminal),"fresh_process_readback":"MATCH",
                "same_grant_recovery":"IDEMPOTENT","inactive_authority_recovery":"REFUSED",
                "baseline":"UNCHANGED","real_ai":0},sort_keys=True),flush=True)


    def test_new_trial_after_uncertain_revoked_legacy_preserves_both_histories(self):
        import time
        from unittest.mock import patch
        from app.hlt_local import BoundRun,digest,send_signed_stop,import_pairing_record
        from app.foundation_runtime import Scheduler
        from app import gpt_collaboration_provider as gpt
        root=Path(os.environ["CHAPPY_HLT_LAB"]).resolve()
        sys.path[:0]=[str(root/"operations"),str(root/"tests")]
        import runner_hlt_desktop as ld
        import runner_hlt_pairing as lp
        import runner_synthetic_cycles as lc
        import runner_hlt_journal as lj
        import test_runner_zip_synthetic_cycles as labtest
        f=labtest.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        payloads={}
        class PairVault:
            def __init__(self,path):self.path=path
            def save(self,raw):self.path.write_bytes(b"protected artificial fixture");payloads[self.path]=raw
            def load(self):return payloads[self.path]
        def port():
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));return sock.getsockname()[1]
        now=lambda:101
        queue=f.session["queue_record"]
        def provision(first):
            fn=ld.provision if first else ld.provision_next
            return fn(base,f.s,queue,"artificial-token",now=100,approved=True,port=port(),vault_factory=PairVault)
        def connect(path):
            p=import_pairing_record(PairVault(path).load())
            host,_=lp.restore_host(path.parent,PairVault,f.s,now=now,
                execution_allowed=lambda _:True,context_allowed=lambda _:True,execution_lock=threading.Lock(),
                cancel=threading.Event(),app_version="0.8.51")
            return p,host
        store=Store(Vault());store.change(lambda s:s.update(projects={"fixture":{"root":str(base)}}))
        roles={stage:dict(provider="GPT",model="fixture-model") for stage in STAGES}
        identity={"GPT":"d"*64}
        def bind(p):
            return SavedProjectBinding.provision(store,"fixture",p,issued=101,deadline=600,max_ticks=40,
                max_decisions=10,tokens=30000,roles=roles,approved=True,provider_identity=identity)
        oldpath=provision(True);oldp,oldhost=connect(oldpath);old=bind(oldp)
        j,rt,dj=old.prepare(Control(),now=101)
        with oldhost.listener(oldp.port) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            try:
                c=Client(oldp,allowed=lambda _:True,record_intent=j.record_intent,record_receipt=j.record_receipt,now=now)
                q=c.call("tick",{"response":None},seq=1)["request"]
                # Reproduce previous release's malformed abstention without any provider call.
                value=trading_lab_template(q);value["stop_condition"]="invalid explanation in abstention"
                rejected=c.call("tick",{"response":dict(cycle=1,stage="PLAN",request_sha256=q["request_sha256"],payload=value)},seq=2)
                self.assertEqual(rejected["state"],"NEEDS_REVIEW")
                self.assertIsNotNone(j.pending());self.assertEqual(j.pending()["seq"],2)
                old.revoke();self.assertEqual(send_signed_stop(old,now=now),"STOPPED")
            finally:server.shutdown();th.join(timeout=5)
        old_state=store.read()
        old_bytes={p:p.read_bytes() for p in base.iterdir() if p.is_file()}
        freshpath=provision(False);freshp,host=connect(freshpath);fresh=bind(freshp)
        self.assertNotEqual(oldp.session_id,freshp.session_id)
        self.assertEqual(ld.current_root(base),freshpath.parent)
        scheduler=Scheduler();ledger=Ledger(Vault());calls=[]
        def infer(_session,prompt,**kw):
            self.assertIn("KNOWN engineering test",prompt)
            context=json.loads(prompt.split("\n")[-1]);q={k:context[k] for k in ("cycle","stage","context")}
            q["request_sha256"]=digest(q["context"]);calls.append(q["stage"])
            from app.hlt_local import model_response_template
            full=f.answer({"request":q})["payload"]
            def project(v,t):
                out={k:v[k] for k in t}
                if "kind" in out and out["kind"]=="synthetic_method":out["kind"]="proposal"
                if "proposal" in out:out["proposal"]=project(out["proposal"],t["proposal"])
                return out
            reply=project(full,{k:v for k,v in context["response_template"].items() if k!="numeric_claims"})
            if q["stage"]=="ANALYSIS":
                from app.hlt_local import HLT_MEASUREMENT_UNITS
                reply["numeric_claims"]=[{"field":k,"value":v,"unit":HLT_MEASUREMENT_UNITS[k]} for k,v in full["observed"].items()]
            return {"output":[{"type":"message","role":"assistant","content":[{"type":"output_text",
                "text":json.dumps(reply)}]}],
                "usage":{"input_tokens":7,"output_tokens":3}}
        with host.listener(freshp.port) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            try:
                svc=BoundRun(fresh,scheduler,ledger,threading.RLock(),vault=Vault(),
                    catalog=[{"slug":"fixture-model"}],deepseek_key=None,current_identity=lambda _:identity,now=now)
                with patch.object(gpt,"ensure_session",return_value=object()),\
                     patch.object(gpt,"text_request",side_effect=lambda model,messages,catalog:messages[-1]["content"]),\
                     patch.object(gpt,"infer_once",side_effect=infer):
                    rid=svc.submit()
                    self.wait_for_fixture_run(scheduler,store,rid)
                self.assertNotIn(rid,scheduler.jobs)
                self.assertEqual(store.read()["runs"][rid]["hlt_terminal"]["completed_cycles"],2)
                self.assertEqual(len(calls),8);self.assertEqual(f.computations,1)
                attempts=store.read()["runs"][rid]["hlt_provider_attempts"]
                self.assertEqual(len(attempts),8)
                self.assertTrue(all(a["response_mapping"]==("EXPLICIT_FOLLOWUP_COPY_V1" if a["cycle"]==2 and a["stage"]=="PLAN" else "EXPLICIT_MODEL_TO_WIRE_V1") for a in attempts))
            finally:server.shutdown();th.join(timeout=5)
        self.assertEqual(old_bytes,{p:p.read_bytes() for p in old_bytes})
        current=store.read()
        for key in ("hlt_project_bindings","hlt_sessions","hlt_decisions","hlt_stop_observations"):
            self.assertEqual(current[key][oldp.session_id],old_state[key][oldp.session_id])
        self.assertEqual(current["runs"][rt.id],old_state["runs"][rt.id])
        self.assertTrue(current["hlt_project_bindings"][oldp.session_id]["revoked"])
        self.assertEqual(current["hlt_sessions"][oldp.session_id]["ticks"][1]["result"],None)
        from app.foundation_runtime import local_run_memory
        from app.hlt_local import local_memory_projection,HLTError
        view=local_run_memory(store,rid,project="fixture",conversation="hlt:"+freshp.session_id,
            evidence_projector=local_memory_projection)
        self.assertEqual(view["measurements"]["status"],"RECEIPT_BOUND")
        self.assertEqual(view["measurements"]["fixed_computation_receipts"],1)
        rows=view["measurements"]["results"]
        self.assertEqual([x["cycle"] for x in rows],[1,2])
        self.assertEqual(rows[0]["result_sha256"],rows[1]["result_sha256"])
        self.assertEqual(rows[0]["observed"]["joined_tail_minutes"],0)
        self.assertEqual(view["last_judgment"]["provenance"],"SAVED_DECISION_UNVERIFIED_CLAIM")
        self.assertEqual(view["last_judgment"]["stage"],"ANALYSIS")
        self.assertEqual(view["authority"],"NOT_ESTABLISHED")
        self.assertNotIn(freshp.key.hex(),json.dumps(view))
        self.assertEqual(store.read(),current)
        # A tampered stored receipt is rejected even if its outer tick digest
        # and request-context digest have been recomputed.
        from copy import deepcopy
        changed=deepcopy(current)
        tick=next(t for t in changed["hlt_sessions"][freshp.session_id]["ticks"]
            if (t["result"] or {}).get("request",{}).get("stage")=="ANALYSIS")
        q=tick["result"]["request"]
        q["context"]["receipt"]["result"]["joined_tail_minutes"]=4
        q["request_sha256"]=digest(q["context"]);tick["result_sha256"]=digest(tick["result"])
        with self.assertRaisesRegex(HLTError,"MEMORY_HLT_RECEIPT"):
            local_memory_projection(changed,changed["runs"][rid])
        self.assertEqual(store.read(),current)
        from app.foundation_store import LocalKnowledge
        from app.hlt_local import capture_local_knowledge,local_knowledge_facts
        from app.siwc_protocol import ProtocolError
        ids=capture_local_knowledge(store,"fixture",rid)
        self.assertEqual(len(ids),7)
        first=store.read()
        self.assertEqual(capture_local_knowledge(store,"fixture",rid),ids)
        self.assertEqual(store.read(),first)
        for k,v in current.items():self.assertEqual(first[k],v)
        kb=LocalKnowledge(Store(store.vault),"fixture")
        rows=kb.inspect(local_knowledge_facts)
        self.assertEqual(len(rows),7)
        self.assertTrue(all(x["verification"]=="RECEIPT_BOUND" and x["external_egress"]=="NOT_AUTHORIZED" for x in rows))
        item=next(x for x in rows if x["history"][0]["fact"]["field"]=="joined_tail_minutes")
        self.assertEqual(item["history"][0]["fact"]["value"],0)
        self.assertEqual(item["history"][0]["fact"]["unit"],"minutes")
        from app.foundation_store import LocalFailure
        failures=LocalFailure(Store(store.vault),"fixture")
        params=dict(knowledge_id=item["id"],expected_revision=item["history"][0]["sha256"],unit="minutes")
        self.assertEqual(failures.record_synthetic_mismatch(local_knowledge_facts,value=0,**params)["status"],"MATCH")
        self.assertEqual(failures.inspect(local_knowledge_facts),[])
        with self.assertRaisesRegex(ProtocolError,"FAILURE_UNIT"):
            failures.record_synthetic_mismatch(local_knowledge_facts,value=4,**dict(params,unit="bars"))
        event=failures.record_synthetic_mismatch(local_knowledge_facts,value=4,**params)
        self.assertEqual(event["status"],"RECORDED")
        row=failures.inspect(local_knowledge_facts)[0]
        self.assertEqual(row["verification"],"RECEIPT_BOUND_MISMATCH")
        self.assertEqual(row["record"]["event"]["cause"],"UNDETERMINED")
        self.assertEqual(row["record"]["event"]["origin"],"SYNTHETIC_ASSERTION")
        self.assertEqual(row["record"]["event"]["observed"]["value"],0)
        self.assertEqual(failures.record_synthetic_mismatch(local_knowledge_facts,value=4,**params)["status"],"EXISTING")
        with self.assertRaisesRegex(ProtocolError,"FAILURE_STALE"):failures.disable(event["id"],"0"*64)
        failures.disable(event["id"],row["record"]["event_sha256"])
        self.assertEqual(failures.record_synthetic_mismatch(local_knowledge_facts,value=4,**params)["status"],"DISABLED")
        self.assertEqual(failures.inspect(local_knowledge_facts)[0]["verification"],"DISABLED")
        # The existing M2 state assertions now include these separate local records.
        first=store.read()

        self.assertEqual(kb.find(local_knowledge_facts,field="joined_tail_minutes")["items"][0]["fact"]["value"],0)
        self.assertEqual(kb.find(local_knowledge_facts,limit=2)["total"],7)
        self.assertTrue(kb.find(local_knowledge_facts,limit=2)["truncated"])
        with self.assertRaises(ProtocolError):kb.disable(item["id"],"0"*64)
        self.assertEqual(store.read(),first)
        kb.disable(item["id"],item["history"][0]["sha256"])
        disabled=store.read()
        capture_local_knowledge(store,"fixture",rid)
        self.assertEqual(store.read(),disabled)
        item2=next(x for x in kb.inspect(local_knowledge_facts) if x["id"]==item["id"])
        self.assertEqual(item2["verification"],"DISABLED")
        self.assertEqual(len(item2["history"]),2)
        self.assertEqual(kb.find(local_knowledge_facts,field="joined_tail_minutes")["items"],[])
        store.change(lambda s:s["projects"].update(other={"root":"synthetic-other"}))
        self.assertEqual(LocalKnowledge(store,"other").inspect(local_knowledge_facts),[])
        with self.assertRaises(ProtocolError):capture_local_knowledge(store,"other",rid)
        self.assertNotIn(freshp.key.hex(),json.dumps(kb.inspect(local_knowledge_facts)))
        # A changed underlying source cannot be returned as current evidence.
        bad=Vault();bad.save(store.read())
        bad.state["hlt_sessions"][freshp.session_id]=changed["hlt_sessions"][freshp.session_id]
        stale=LocalKnowledge(Store(bad),"fixture").inspect(local_knowledge_facts)
        self.assertTrue(all(x["verification"] in ("DISABLED","EVIDENCE_UNAVAILABLE_OR_CHANGED") for x in stale))
        self.assertTrue(any(x["verification"]=="EVIDENCE_UNAVAILABLE_OR_CHANGED" for x in stale))
        self.assertEqual(LocalKnowledge(Store(bad),"fixture").find(local_knowledge_facts)["items"],[])
        before=store.read()
        with self.assertRaisesRegex(ProtocolError,"KNOWLEDGE_HLT_NOT_TERMINAL"):
            capture_local_knowledge(store,"fixture",rt.id)
        self.assertEqual(store.read(),before)



    def test_invalid_provider_response_kept_locally_and_peer_revoked_without_mutation(self):
        import time
        from unittest.mock import patch
        from app.hlt_local import BoundRun
        from app.foundation_runtime import Scheduler
        from app import gpt_collaboration_provider as gpt
        root=Path(os.environ["CHAPPY_HLT_LAB"]).resolve()
        sys.path[:0]=[str(root/"operations"),str(root/"tests")]
        import runner_hlt_host as host
        import runner_hlt_journal as lj
        import runner_synthetic_cycles as lc
        import test_runner_zip_synthetic_cycles as labtest
        f=labtest.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        pairid="d"*32;sid=f.session["session_id"];key=b"w"*32
        now=lambda:f.now
        lj.provision(f.root,pairid,sid,40)
        lab=host.LocalCycleHost(f.root,f.s,key=key,pairing_id=pairid,session_id=sid,now=now,
            pairing_valid=lambda:True,execution_allowed=lambda _:f.allow,context_allowed=lambda _:f.allow,
            execution_lock=f.lock,cancel=threading.Event(),app_version="0.8.51")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        server=lab.listener(port)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        store=Store(Vault());p=Pairing(port,pairid,sid,key)
        store.change(lambda s:s.update(projects={"fixture":{"root":str(f.root)}}))
        roles={stage:dict(provider="GPT",model="fixture-model") for stage in STAGES}
        identity={"GPT":"d"*64}
        binding=SavedProjectBinding.provision(store,"fixture",p,issued=101,deadline=600,
            max_ticks=40,max_decisions=10,tokens=30000,roles=roles,approved=True,provider_identity=identity)
        scheduler=Scheduler();ledger=Ledger(Vault());calls=[]
        def infer(_session,prompt,**_kw):
            ctx=json.loads(prompt.split("\n")[-1]);calls.append(1)
            bad=dict(ctx["response_template"],kind="no_proposal",budget_minutes=0,max_tests=0,stop_condition="invalid explanation")
            return {"output":[{"type":"message","role":"assistant",
                "content":[{"type":"output_text","text":json.dumps(bad)}]}],
                "usage":{"input_tokens":281,"output_tokens":158}}
        svc=BoundRun(binding,scheduler,ledger,threading.RLock(),vault=Vault(),
            catalog=[{"slug":"fixture-model"}],deepseek_key=None,current_identity=lambda _:identity,now=now)
        with patch.object(gpt,"ensure_session",return_value=object()),\
             patch.object(gpt,"text_request",side_effect=lambda model,messages,catalog:messages[-1]["content"]),\
             patch.object(gpt,"infer_once",side_effect=infer):
            rid=svc.submit()
            self.wait_for_fixture_run(scheduler,store,rid)
        self.assertNotIn(rid,scheduler.jobs)
        state=store.read();run=state["runs"][rid]
        self.assertEqual(calls,[1]);self.assertEqual(run["requests"],1)
        self.assertEqual(run["input_tokens"],281);self.assertEqual(run["output_tokens"],158)
        self.assertEqual(run["state"],"needs_review")
        self.assertEqual(run["error"],"HLT_PROVIDER_NO_PROPOSAL")
        self.assertEqual(len(state["hlt_sessions"][sid]["ticks"]),1)
        self.assertIsNone(state["hlt_decisions"][sid]["decisions"][0]["answer"])
        a=run["hlt_provider_attempts"][0]
        self.assertEqual(a["response_validation"],"REJECTED")
        self.assertEqual(a["validation_error"],"HLT_PROVIDER_NO_PROPOSAL")
        self.assertIn("invalid explanation",a["rejected_response"])
        self.assertTrue(state["hlt_project_bindings"][sid]["revoked"])
        self.assertEqual(state["hlt_stop_observations"][sid]["state"],"STOPPED")
        self.assertTrue((f.root/lc.REVOKED).is_file())
        self.assertEqual(f.computations,0)

    def test_numeric_mismatch_blocks_analysis_and_next_cycle(self):
        import time
        from unittest.mock import patch
        from app.hlt_local import BoundRun,digest,HLT_MEASUREMENT_UNITS
        from app.foundation_runtime import Scheduler
        from app import gpt_collaboration_provider as gpt
        root=Path(os.environ["CHAPPY_HLT_LAB"]).resolve()
        sys.path[:0]=[str(root/"operations"),str(root/"tests")]
        import runner_hlt_host as host
        import runner_hlt_journal as lj
        import runner_synthetic_cycles as lc
        import test_runner_zip_synthetic_cycles as labtest
        f=labtest.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        pairid="d"*32;sid=f.session["session_id"];key=b"w"*32
        now=lambda:f.now
        lj.provision(f.root,pairid,sid,40)
        lab=host.LocalCycleHost(f.root,f.s,key=key,pairing_id=pairid,session_id=sid,now=now,
            pairing_valid=lambda:True,execution_allowed=lambda _:f.allow,context_allowed=lambda _:f.allow,
            execution_lock=f.lock,cancel=threading.Event(),app_version="0.8.51")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        server=lab.listener(port)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        store=Store(Vault());p=Pairing(port,pairid,sid,key)
        store.change(lambda s:s.update(projects={"fixture":{"root":str(f.root)}}))
        roles={stage:dict(provider="GPT",model="fixture-model") for stage in STAGES}
        identity={"GPT":"d"*64}
        binding=SavedProjectBinding.provision(store,"fixture",p,issued=101,deadline=600,
            max_ticks=40,max_decisions=10,tokens=30000,roles=roles,approved=True,provider_identity=identity)
        scheduler=Scheduler();ledger=Ledger(Vault());calls=[]
        def infer(_session,prompt,**_kw):
            ctx=json.loads(prompt.split("\n")[-1])
            q={k:ctx[k] for k in ("cycle","stage","context")};q["request_sha256"]=digest(q["context"])
            calls.append(q["stage"])
            bad=f.answer({"request":q})["payload"]
            if q["stage"]=="ANALYSIS":
                bad=dict(bad,numeric_claims=[{"field":k,"value":4 if k=="joined_tail_minutes" else v,
                    "unit":HLT_MEASUREMENT_UNITS[k]} for k,v in bad["observed"].items()])
            return {"output":[{"type":"message","role":"assistant",
                "content":[{"type":"output_text","text":json.dumps(bad)}]}],
                "usage":{"input_tokens":281,"output_tokens":158}}
        svc=BoundRun(binding,scheduler,ledger,threading.RLock(),vault=Vault(),
            catalog=[{"slug":"fixture-model"}],deepseek_key=None,current_identity=lambda _:identity,now=now)
        with patch.object(gpt,"ensure_session",return_value=object()),\
             patch.object(gpt,"text_request",side_effect=lambda model,messages,catalog:messages[-1]["content"]),\
             patch.object(gpt,"infer_once",side_effect=infer):
            rid=svc.submit()
            self.wait_for_fixture_run(scheduler,store,rid)
        self.assertNotIn(rid,scheduler.jobs)
        state=store.read();run=state["runs"][rid]
        self.assertEqual(calls,["PLAN","CRITIQUE","REVISION","REASSESS","ANALYSIS"])
        self.assertEqual(run["requests"],5)
        self.assertEqual(run["state"],"needs_review")
        self.assertEqual(run["error"],"HLT_TYPED_CLAIM_MISMATCH")
        self.assertEqual(f.computations,1)
        decisions=state["hlt_decisions"][sid]["decisions"]
        self.assertEqual(len(decisions),5)
        self.assertIsNone(decisions[-1]["answer"])
        self.assertEqual(decisions[-1]["stage"],"ANALYSIS")
        self.assertTrue(all(d["cycle"]==1 for d in decisions))
        attempt=run["hlt_provider_attempts"][-1]
        self.assertEqual(attempt["response_validation"],"REJECTED")
        self.assertEqual(attempt["numeric_review"]["status"],"HOLD_MISMATCH")
        self.assertEqual(attempt["prevention_preflight"]["rule"],"RECEIPT_SELF_CHECK_V1")
        self.assertEqual(attempt["prevention_preflight"]["fields_checked"],7)
        self.assertEqual(attempt["prevention_preflight"]["history_status"],"CHECKED")
        self.assertEqual(attempt["prevention_preflight"]["applicable_fields"],[])
        self.assertEqual(attempt["prevention_preflight"]["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(attempt["failure_recurrence"]["repeated_fields"],[])
        self.assertEqual(next(c["status"] for c in attempt["numeric_review"]["comparisons"]
                              if c["field"]=="joined_tail_minutes"),"VALUE_MISMATCH")
        self.assertNotIn("hlt_memory_capture",run)
        self.assertEqual(state.get("local_knowledge_v1",{}),{})
        from app.hlt_local import capture_rejected_claim_lessons,validated_rejected_claim_recurrence,HLTError
        captured=attempt["failure_capture"]
        self.assertEqual((captured["status"],captured["count"]),("RECORDED",1))
        self.assertEqual(captured["external_egress"],"NOT_AUTHORIZED")
        lessons=state["hlt_rejected_claim_lessons_v1"]["fixture"]
        self.assertEqual(set(lessons),set(captured["lesson_ids"]))
        lesson=next(iter(lessons.values()))["event"]
        self.assertEqual(lesson["field"],"joined_tail_minutes")
        self.assertEqual(lesson["claim"]["value"],4)
        self.assertEqual(lesson["observed"]["value"],0)
        self.assertEqual(lesson["cause"],"UNDETERMINED")
        self.assertEqual(capture_rejected_claim_lessons(store,"fixture",rid,attempt["request_sha256"]),captured)
        self.assertEqual(store.read(),state)
        review=attempt["numeric_review"]
        result=validated_rejected_claim_recurrence(state,"fixture",review,exclude_run_id="f"*32)
        self.assertEqual(result["repeated_fields"],["joined_tail_minutes"])
        self.assertEqual(result["applicable_lessons"],1)
        self.assertEqual(validated_rejected_claim_recurrence(state,"fixture",review,
            exclude_run_id=rid)["applicable_lessons"],0)
        from copy import deepcopy
        changed=deepcopy(state)
        changed["runs"][rid]["hlt_provider_attempts"][-1]["rejected_sha256"]="0"*64
        self.assertEqual(validated_rejected_claim_recurrence(changed,"fixture",review,
            exclude_run_id="f"*32)["applicable_lessons"],0)
        changed=deepcopy(state)
        next(iter(changed["hlt_rejected_claim_lessons_v1"]["fixture"].values()))["disabled"]=True
        self.assertEqual(validated_rejected_claim_recurrence(changed,"fixture",review,
            exclude_run_id="f"*32)["applicable_lessons"],0)
        corrected=deepcopy(review)
        c=next(c for c in corrected["comparisons"] if c["field"]=="joined_tail_minutes")
        c["claim"]["value"]=0
        self.assertEqual(validated_rejected_claim_recurrence(state,"fixture",corrected,
            exclude_run_id="f"*32)["repeated_fields"],[])
        self.assertEqual(store.read(),state)
        self.assertTrue(state["hlt_project_bindings"][sid]["revoked"])
        self.assertEqual(state["hlt_stop_observations"][sid]["state"],"STOPPED")
        self.assertTrue((f.root/lc.REVOKED).is_file())

