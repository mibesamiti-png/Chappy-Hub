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
            execution_lock=f.lock,cancel=cancel,app_version="0.8.50")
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
            end=time.monotonic()+15
            while rid in scheduler.jobs and time.monotonic()<end:time.sleep(.01)
        self.assertNotIn(rid,scheduler.jobs)
        saved=store.read()["runs"][rid]
        self.assertEqual(saved["hlt_terminal"]["completed_cycles"],2)
        self.assertEqual(saved["hlt_terminal"]["reason"],"EVALUATOR_STOP")
        self.assertEqual(len(calls),8)
        self.assertEqual(f.computations,1)
        self.assertEqual(saved["requests"],8)
        self.assertEqual(len(store.read()["hlt_sessions"][sid]["ticks"]),18)
        # A duplicate submit cannot create a new run or a new model attempt.
        with self.assertRaises(ValueError):service.submit()
        self.assertEqual(len(calls),8)
