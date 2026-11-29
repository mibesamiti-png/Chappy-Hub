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

from app.hlt_local import Client,Pairing,StoreJournal,DecisionJournal,ProviderDecision,run_finite_controller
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
        import runner_hlt_http as http
        import runner_hlt_rpc as rpc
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
        dispatch=partial(rpc.dispatch,root=f.root,key=key,pairing_id=pair,session_id=sid,now=now,
            accept_fresh=lambda q:lj.accept_fresh(f.root,q,now=now()),
            authorized=lambda:f.allow,can_read=lambda:f.allow,
            snapshot=lambda:dict(state="WAITING",reason=None,expires=f.session["expires"],completed_cycles=0),
            transition=f.run_tick,cancel=cancel,revoke=lambda:True,mutation_lock=mutation,app_version="0.8.49")
        # Reserve a loopback port for this test only, then use the real Lab listener.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        with http.LoopbackServer(port,dispatch) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                store=Store(Vault());p=Pairing(port,pair,sid,key)
                j=StoreJournal(store,p,"fixture",create=True,max_ticks=40)
                rt=Runtime(store,"hlt-cross","fixture",Budget(turns=40,requests=11,tools=40,
                    seconds=180,early_done=False,interval=0),Control())
                dj=DecisionJournal(j,rt,create=True,max_decisions=10,deadline=600)
                c=Client(p,allowed=lambda _:not cancel.is_set(),record_intent=j.record_intent,
                    record_receipt=j.record_receipt,now=now)
                ledger=Ledger(Vault());calls=[];pending=[]
                def template(q):
                    ctx=q["context"];stage=q["stage"]
                    # Existing Lab fixture supplies valid synthetic answers, not actual AI judgments.
                    value=f.answer({"request":q})["payload"]
                    pending[:]=[value]
                    return value
                def fake_response(name):
                    calls.append(name)
                    return {"status":"completed","output":[{"type":"message","role":"assistant",
                        "content":[{"type":"output_text","text":json.dumps(pending[0])}]}],
                        "usage":{"input_tokens":7,"output_tokens":3}}
                class FakeDeepSeek:
                    def response(self,*args,**kwargs):return fake_response("DeepSeek")
                provider=ProviderDecision(ledger,threading.RLock(),
                    select=lambda stage:("DeepSeek","deepseek-flash") if stage in ("CRITIQUE","REASSESS") else ("GPT","fixture-model"),
                    template=template,egress=lambda name,model,q:True,vault=Vault(),
                    catalog=[{"slug":"fixture-model"}],deepseek_client=FakeDeepSeek())
                with patch.object(gpt,"ensure_session",return_value=object()),patch.object(gpt,"text_request",return_value={}),\
                     patch.object(gpt,"infer_once",side_effect=lambda *args,**kw:fake_response("GPT")):
                    result=run_finite_controller(c,j,dj,rt,now=now,allowed=lambda:True,egress=lambda q:True,decide=provider)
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
