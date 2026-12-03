"""G3 finite candidate tests; no network, provider, or live research."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest

from app import hlt_v2_provider as g3
from app import hlt_v2_codec as codec
from app import hlt_local as legacy
from app.foundation_store import Store
from app.foundation_runtime import Runtime, Budget, Control

LAB=os.environ.get("CHAPPY_HLT_LAB")


class FileFixtureVault:
    """Disposable on-disk fixture, not production DPAPI or live vault."""
    def __init__(self,path):
        self.path=Path(path)
    def load(self):
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
    def save(self,value):
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")
        os.replace(tmp,self.path)


def fixture_bound(provider,model,body):
    assert provider=="fixture" and model=="fixture-bounded"
    return dict(input_bound=30,output_bound=40,
                request_sha256=hashlib.sha256(body).hexdigest(),
                evidence="ARTIFICIAL_EXACT_BOUND_NOT_PROVIDER_PROOF")


class G3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"accounting.json"
        self.store=Store(FileFixtureVault(self.path))
        self.rt=Runtime(self.store,"fixture-chat","fixture-project",
                        Budget(tokens=100,requests=4),Control())
        self.day="2026-12-01"
        self.kw=dict(run_id=self.rt.id,provider="fixture",model="fixture-bounded",
                     decision_sha256="a"*64,request_body=b"exact fixture provider request",
                     day=self.day,authorized=lambda:True)
        self.r=g3.Reservations(self.store,bound_adapter=fixture_bound)

    def test_unsupported_installed_providers_fail_before_mutation(self):
        before=self.store.read()
        for provider,model in (("GPT","gpt-6-sol"),("DeepSeek","deepseek-flash")):
            with self.assertRaisesRegex(g3.BudgetError,"UNSUPPORTED_CAPABILITY"):
                g3.Reservations(self.store).reserve(**dict(self.kw,provider=provider,model=model))
        self.assertEqual(self.store.read(),before)

    def test_durable_exact_settlement_and_no_replay(self):
        rid=self.r.reserve(**self.kw)
        reopened=Store(FileFixtureVault(self.path))
        s=reopened.read()
        self.assertEqual(s[g3.ROOT][rid]["state"],"PENDING")
        self.assertEqual(s["runs"][self.rt.id]["phase"],"request_in_flight")
        self.assertEqual(s["usage_daily"][self.day]["requests"],1)
        r=g3.Reservations(reopened,bound_adapter=fixture_bound)
        self.assertEqual(r.settle(rid,{"input_tokens":10,"output_tokens":15}),"SETTLED")
        s=Store(FileFixtureVault(self.path)).read()
        self.assertEqual(s["runs"][self.rt.id]["phase"],"response_received")
        for target in (s["runs"][self.rt.id],s["usage_daily"][self.day],
                       s["usage_project_daily"][self.day+" / fixture-project"]):
            self.assertEqual((target["requests"],target["input_tokens"],target["output_tokens"]),(1,10,15))
        self.assertEqual(s[g3.ROOT][rid]["actual_output"],15)
        with self.assertRaisesRegex(g3.BudgetError,"NO_PENDING"):
            r.settle(rid,{"input_tokens":1,"output_tokens":1})
        self.assertEqual(reopened.read(),s)
        # Simulate trusted host checkpoint only; no automatic replay.
        reopened.change(lambda d:d["runs"][self.rt.id].update(phase="checkpoint"))
        s=reopened.read()
        with self.assertRaisesRegex(g3.BudgetError,"REPLAY"):
            r.reserve(**self.kw)
        self.assertEqual(reopened.read(),s)
        rid2=r.reserve(**dict(self.kw,decision_sha256="b"*64,day="2026-12-02"))
        self.assertEqual(r.settle(rid2,{"input_tokens":20,"output_tokens":30}),"SETTLED")
        s=reopened.read()
        self.assertEqual(s["usage_daily"][self.day]["output_tokens"],15)
        self.assertEqual(s["usage_daily"]["2026-12-02"]["output_tokens"],30)
        self.assertEqual(s["runs"][self.rt.id]["input_tokens"],30)

    def test_missing_usage_keeps_pending_evidence_and_blocks(self):
        rid=self.r.reserve(**self.kw)
        self.assertEqual(self.r.settle(rid,None),"UNKNOWN")
        reopened=Store(FileFixtureVault(self.path))
        s=reopened.read()
        self.assertEqual(s[g3.ROOT][rid]["state"],"UNKNOWN")
        self.assertEqual(s["runs"][self.rt.id]["usage_missing"],1)
        self.assertEqual(s["usage_daily"][self.day]["usage_missing"],1)
        self.assertEqual(s["runs"][self.rt.id]["phase"],"request_in_flight")
        with self.assertRaises(g3.BudgetError):
            g3.Reservations(reopened,bound_adapter=fixture_bound).reserve(
                **dict(self.kw,decision_sha256="b"*64,day="2026-12-02"))
        self.assertEqual(reopened.read(),s)

    def test_bound_violation_records_actual_and_prevents_repeat(self):
        rid=self.r.reserve(**self.kw)
        self.assertEqual(self.r.settle(rid,{"input_tokens":31,"output_tokens":40}),"BOUND_VIOLATION")
        s=self.store.read()
        self.assertEqual(s["runs"][self.rt.id]["input_tokens"],31)
        self.assertEqual(s["runs"][self.rt.id]["output_tokens"],40)
        self.assertEqual(s[g3.ROOT][rid]["state"],"BOUND_VIOLATION")
        self.assertEqual(s["runs"][self.rt.id]["phase"],"request_in_flight")
        with self.assertRaises(g3.BudgetError):self.r.settle(rid,{"input_tokens":0,"output_tokens":0})
        self.assertEqual(self.store.read(),s)

    def test_limits_auth_request_identity_and_concurrent_reservation(self):
        for limits in ({"daily_tokens":69},{"project_tokens":69}):
            self.store.change(lambda s:s.update(usage_limits=limits))
            before=self.store.read()
            with self.assertRaisesRegex(g3.BudgetError,"INSUFFICIENT"):
                self.r.reserve(**self.kw)
            self.assertEqual(self.store.read(),before)
        self.store.change(lambda s:s.update(usage_limits={}))
        before=self.store.read()
        with self.assertRaisesRegex(g3.BudgetError,"UNAUTHORIZED"):
            self.r.reserve(**dict(self.kw,authorized=lambda:False))
        invalid=lambda p,m,b:dict(fixture_bound(p,m,b),request_sha256="0"*64)
        with self.assertRaisesRegex(g3.BudgetError,"UNPROVEN_BOUND"):
            g3.Reservations(self.store,bound_adapter=invalid).reserve(**self.kw)
        self.assertEqual(self.store.read(),before)
        other=Runtime(self.store,"other-chat","other-project",Budget(tokens=100),Control())
        def attempt(run_id,decision):
            try:
                return g3.Reservations(Store(FileFixtureVault(self.path)),bound_adapter=fixture_bound).reserve(
                    **dict(self.kw,run_id=run_id,decision_sha256=decision))
            except g3.BudgetError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(attempt,self.rt.id,"a"*64)
            b=pool.submit(attempt,other.id,"b"*64)
            ids=[a.result(),b.result()]
        self.assertEqual(sum(x is not None for x in ids),1)
        self.assertEqual(self.store.read()["usage_daily"][self.day]["requests"],1)

    def test_model_output_is_not_wire_canonical_but_strict(self):
        self.assertEqual(g3.parse_model_output(' { "z": "日本語", "a": 1 } '),{"z":"日本語","a":1})
        for raw in ('{"x":1,"x":2}','{"x":NaN}','{"x":1.0}','{"x":9223372036854775808}',
                    '{"x":"\\ud800"}','[]','```json {} ```','{"x":"'+("a"*65536)+'"}'):
            with self.subTest(raw=raw[:40]),self.assertRaises((g3.BudgetError,codec.CodecError)):
                g3.parse_model_output(raw)

    @unittest.skipUnless(LAB,"exact Lab fixture required")
    def test_stage_prompts_and_long_model_judgment(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import test_runner_zip_synthetic_cycles as fixture
        f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp()
        seen=[]
        try:
            for step in range(40):
                out=f.run_tick()
                if out["state"] in ("COMPLETE","STOPPED"):
                    self.assertEqual(out["completed_cycles"],2);break
                if out["state"]!="NEED_DECISION":continue
                q=out["request"];template=legacy.trading_lab_template(q)
                old=legacy.acceptance_prompt(q,template,typed_analysis=q["stage"]=="ANALYSIS")
                prompt=g3.prepare_prompt(q,template,typed_analysis=q["stage"]=="ANALYSIS")
                a,b=old.rsplit("\n",1);c,d=prompt.rsplit("\n",1)
                self.assertEqual(c,a.replace(g3.OLD_RULE,g3.NEW_RULE,1))
                self.assertEqual(json.loads(b),json.loads(d))
                answer=f.answer(out);p=answer["payload"]
                if q["cycle"]==1 and q["stage"]=="PLAN":
                    long=copy.deepcopy(p);long["method"]="根拠"+"判"*600+"結論"
                    parsed=g3.parse_model_output(json.dumps(long,ensure_ascii=False))
                    self.assertEqual(g3.assemble_payload(parsed,template,q),long)
                    with self.assertRaises(legacy.HLTError):
                        legacy.validate_acceptance_payload(long,template,q)
                    p["method"]="判"*180
                if q["stage"]=="ANALYSIS":
                    typed=dict(p,numeric_claims=[{"field":k,"value":v,"unit":legacy.HLT_MEASUREMENT_UNITS[k]}
                                                for k,v in p["observed"].items()])
                    with self.assertRaisesRegex(g3.BudgetError,"TYPED_CLAIMS_NOT_CHECKED"):
                        g3.assemble_payload(typed,template,q,typed_analysis=True)
                    with self.assertRaisesRegex(g3.BudgetError,"TYPED_CLAIMS_MISMATCH"):
                        g3.assemble_payload(typed,template,q,typed_analysis=True,
                                            receipt_verifier=lambda *_:{"status":"HOLD_MISMATCH"})
                    calls=[]
                    def trusted_fixture_verifier(request,claims):
                        calls.append((request,claims))
                        self.assertEqual(request,q)
                        self.assertEqual({x["field"]:x["value"] for x in claims},p["observed"])
                        return {"status":"ALL_TYPED_VALUES_MATCH"}
                    self.assertEqual(g3.assemble_payload(typed,template,q,typed_analysis=True,
                        receipt_verifier=trusted_fixture_verifier),p)
                    self.assertEqual(len(calls),1)
                self.assertEqual(g3.assemble_payload(p,template,q),p)
                self.assertEqual(f.run_tick(answer)["state"],"SAVED")
                seen.append((q["cycle"],q["stage"]))
            else:self.fail("finite fixture did not stop")
            self.assertEqual(len(seen),8)
            self.assertEqual(f.computations,1)
        finally:f.doCleanups()


    def test_runtime_ledger_adapter_and_exclusive_accounting(self):
        import threading
        from app.collaboration_ledger import Ledger
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"ledger.json"))
        lock=threading.RLock()
        other=Runtime(self.store,"other","other-project",Budget(tokens=100),Control())
        sent=[]
        def send(raw):
            sent.append(raw)
            with self.assertRaisesRegex(g3.BudgetError,"STRICT_RESERVATION_IN_FLIGHT"):
                other.before_request()
            with self.assertRaisesRegex(g3.BudgetError,"STRICT_RUNTIME_NO_LEGACY_ACCOUNTING"):
                self.rt.on_response({"usage":{"input_tokens":1,"output_tokens":1}})
            return {"usage":{"input_tokens":10,"output_tokens":15}}
        kw=dict(provider="fixture",model="fixture-bounded",decision_sha256="a"*64,
                request_body=b"exact fixture bytes",authorized=lambda:True,send=send,
                bound_adapter=fixture_bound,day=self.day)
        def execute(prompt,rt):
            response=g3.execute_bounded_request(rt,ledger,lock,**kw)
            self.assertEqual(response["usage"]["output_tokens"],15)
            return "done"
        self.rt.run("fixture",execute,lambda *_:None,objective=lambda:True)
        state=self.store.read()
        run=state["runs"][self.rt.id]
        self.assertEqual(run["state"],"completed")
        self.assertEqual((run["requests"],run["input_tokens"],run["output_tokens"]),(1,10,15))
        self.assertEqual(sent,[kw["request_body"]])
        row=state[g3.ROOT][run["strict_reservation_id"]]
        self.assertEqual(row["state"],"SETTLED")
        self.assertEqual(run["hlt_provider_attempts"][0]["ledger_id"],row["ledger_id"])
        self.assertEqual(ledger._rows()[1][row["ledger_id"]]["usage"]["output_tokens"],15)
        with self.assertRaisesRegex(g3.BudgetError,"STRICT_RUNTIME_NO_LEGACY_ACCOUNTING"):
            self.rt.before_request()
        other.before_request()
        other.on_response({"usage":{"input_tokens":1,"output_tokens":2}})
        self.assertEqual(other.data["output_tokens"],2)

    def test_runtime_transport_failure_counts_uncertainty_once(self):
        import threading
        from app.collaboration_ledger import Ledger
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"ledger.json"))
        lock=threading.RLock();sent=[]
        def fail(raw):
            sent.append(raw)
            raise OSError("fixture transport uncertain")
        def execute(prompt,rt):
            return g3.execute_bounded_request(rt,ledger,lock,provider="fixture",
                model="fixture-bounded",decision_sha256="a"*64,request_body=b"fixture",
                authorized=lambda:True,send=fail,bound_adapter=fixture_bound,day=self.day)
        with self.assertRaises(OSError):
            self.rt.run("fixture",execute,lambda *_:None)
        state=self.store.read();run=state["runs"][self.rt.id]
        row=state[g3.ROOT][run["strict_reservation_id"]]
        self.assertEqual(run["state"],"needs_review")
        self.assertEqual(run["usage_missing"],1)
        # Runtime and the strict adapter must not independently count uncertainty.
        self.assertEqual(state["usage_daily"][self.day]["usage_missing"],1)
        self.assertEqual(state["usage_project_daily"][self.day+" / fixture-project"]["usage_missing"],1)
        self.assertEqual(row["state"],"UNKNOWN")
        self.assertEqual(ledger._rows()[1][row["ledger_id"]]["state"],"unknown")
        self.assertEqual(sent,[b"fixture"])
        from app.siwc_protocol import ProtocolError
        with self.assertRaisesRegex(ProtocolError,'API利用量が不明'):
            g3.execute_bounded_request(self.rt,ledger,lock,provider="fixture",
                model="fixture-bounded",decision_sha256="b"*64,request_body=b"fixture",
                authorized=lambda:True,send=fail,bound_adapter=fixture_bound,day=self.day)
        self.assertEqual(sent,[b"fixture"])


    def test_rcv01_boundary_fault_matrix_persists_without_replay(self):
        import threading
        from unittest.mock import patch
        from app.collaboration_ledger import Ledger
        cases=("before_send","during_send","before_settlement","before_ledger","complete")
        for k,case in enumerate(cases):
            with self.subTest(case=case):
                path=Path(self.tmp.name)/("rcv-%d.json"%k)
                store=Store(FileFixtureVault(path))
                rt=Runtime(store,"fixture-chat","fixture-project",
                           Budget(tokens=100,requests=4),Control())
                ledger=Ledger(FileFixtureVault(path.with_suffix(".ledger")))
                calls=[]
                response=dict(status="completed",output=[],usage=dict(input_tokens=10,output_tokens=15))
                def send(raw):
                    calls.append(raw)
                    if case=="during_send":raise OSError("fixture")
                    return response
                kw=dict(provider="fixture",model="fixture-bounded",decision_sha256="a"*64,
                    request_body=b"fixture",authorized=lambda:True,send=send,
                    bound_adapter=fixture_bound,day=self.day)
                from contextlib import ExitStack
                with ExitStack() as stack:
                    if case=="before_send":
                        stack.enter_context(patch.object(ledger,"begin",side_effect=OSError("fixture")))
                    elif case=="before_settlement":
                        stack.enter_context(patch.object(g3.Reservations,"settle",side_effect=OSError("fixture")))
                    elif case=="before_ledger":
                        stack.enter_context(patch.object(ledger,"record",side_effect=OSError("fixture")))
                    if case=="complete":
                        g3.execute_bounded_request(rt,ledger,threading.RLock(),**kw)
                    else:
                        with self.assertRaises(OSError):
                            g3.execute_bounded_request(rt,ledger,threading.RLock(),**kw)
                saved=Store(FileFixtureVault(path)).read()
                run=saved["runs"][rt.id];row=saved[g3.ROOT][run["strict_reservation_id"]]
                marker=row["recovery"]
                self.assertEqual(marker["phase"],dict(before_send="PREPARED",
                    during_send="DISPATCH_INTENT",before_settlement="RESPONSE_CAPTURED",
                    before_ledger="ACCOUNTING_RECORDED",complete="LEDGER_RECORDED")[case])
                self.assertEqual(len(calls),0 if case=="before_send" else 1)
                if case in ("before_settlement","before_ledger","complete"):
                    self.assertEqual(marker["response"],response)
                else:self.assertNotIn("response",marker)
                self.assertEqual(run["usage_missing"],1 if case in (
                    "before_send","during_send","before_settlement") else 0)
                self.assertEqual(run["input_tokens"],10 if case in ("before_ledger","complete") else 0)
                self.assertEqual(run["requests"],1)
                view=g3.recovery_assessment(saved,run,ledger._rows()[1])
                self.assertFalse(view["automatic_retry"])
                self.assertTrue(view["attempt_count_matches"])
                item=view["reservations"][0]
                self.assertEqual(item["diagnosis"],dict(before_send="REVIEW_PROVEN_PRE_DISPATCH",
                    during_send="HOLD_DELIVERY_UNKNOWN",before_settlement="REVIEW_SAVED_RESPONSE_AND_ACCOUNTING",
                    before_ledger="REVIEW_SAVED_RESPONSE_AND_ACCOUNTING",complete="REVIEW_SAVED_RESPONSE")[case])
                self.assertEqual(item["usage_reconciled"],case=="complete")
                if case=="complete":
                    bad=copy.deepcopy(saved)
                    bad[g3.ROOT][run["strict_reservation_id"]]["recovery"]["response"]["output"]=["changed"]
                    with self.assertRaisesRegex(g3.BudgetError,"RECOVERY_RESPONSE_CHANGED"):
                        g3.recovery_assessment(bad,bad["runs"][rt.id],ledger._rows()[1])
                self.assertEqual(Store(FileFixtureVault(path)).read(),saved)
        self.assertEqual(g3.recovery_response({"output":["x"*(129*1024)]})["capture"],"DIGEST_ONLY")

    def test_rcv01_saved_ledger_reconciliation_is_local_and_idempotent(self):
        import threading
        from unittest.mock import patch
        from app.collaboration_ledger import Ledger
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"ledger-recovery.json"))
        lock=threading.RLock();calls=[]
        response=dict(status="completed",output=[],usage=dict(input_tokens=10,output_tokens=15))
        def send(raw):
            calls.append(raw)
            return response
        def execute(prompt,rt):
            return g3.execute_bounded_request(rt,ledger,lock,provider="fixture",
                model="fixture-bounded",decision_sha256="a"*64,request_body=b"fixture",
                authorized=lambda:True,send=send,bound_adapter=fixture_bound,day=self.day)
        with patch.object(ledger,"record",side_effect=OSError("fixture ledger failure")):
            with self.assertRaises(OSError):self.rt.run("fixture",execute,lambda *_:None)
        state=self.store.read();run=state["runs"][self.rt.id];rid=run["strict_reservation_id"]
        row=state[g3.ROOT][rid];lid=row["ledger_id"]
        self.assertEqual(row["state"],"SETTLED")
        self.assertEqual(ledger._rows()[1][lid]["state"],"unknown")
        def reconcile(allowed=True):
            return g3.reconcile_saved_ledger(self.store,ledger,lock,run_id=self.rt.id,
                reservation_id=rid,quiescent=lambda:allowed)
        before=ledger._rows()[0]
        with self.assertRaisesRegex(g3.BudgetError,"RECOVERY_BUSY"):reconcile(False)
        self.assertEqual(ledger._rows()[0],before)
        self.assertEqual(reconcile(),"RECONCILED")
        after=ledger._rows()[0]
        self.assertEqual(after["requests"][lid]["usage"]["input_tokens"],10)
        self.assertEqual(after["requests"][lid]["recovery"]["previous_state"],"unknown")
        self.assertEqual(reconcile(),"ALREADY_RECONCILED")
        self.assertEqual(ledger._rows()[0],after)
        self.assertEqual(self.store.read(),state)
        self.assertEqual(calls,[b"fixture"])
        self.assertEqual(len(ledger._rows()[1]),1)
        view=g3.recovery_assessment(state,run,ledger._rows()[1])
        self.assertTrue(view["reservations"][0]["usage_reconciled"])
        bad=copy.deepcopy(after)
        bad["requests"][lid]["usage"]["input_tokens"]=11
        ledger.vault.save(bad)
        with self.assertRaisesRegex(g3.BudgetError,"RECOVERY_LEDGER_CONFLICT"):reconcile()
        self.assertEqual(ledger._rows()[0],bad)
        self.assertEqual(self.store.read(),state)
        self.assertEqual(calls,[b"fixture"])

    def test_rcv01_common_prefix_canonical_and_exact(self):
        entries=[dict(seq=1,request_sha256="a"*64,result_sha256="b"*64),
                 dict(seq=2,request_sha256="c"*64,result_sha256="d"*64)]
        kw=dict(pairing_id="1"*32,session_id="2"*32,contract_sha256="3"*64)
        local=g3.common_prefix_proof(**kw,entries=entries)
        payload=dict(schema=1,profile_sha256=codec.PROFILE_SHA256,**kw,entries=entries)
        expected=hashlib.sha256(b"RCV01-COMMITTED-PREFIX-V1"+bytes([0])+
            json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        self.assertEqual(local,dict(schema=1,committed=2,common_prefix_sha256=expected))
        self.assertEqual(g3.compare_common_prefix(local,local)["state"],"MATCH")
        for peer in (g3.common_prefix_proof(**kw,entries=entries[:1]),
            g3.common_prefix_proof(**dict(kw,session_id="4"*32),entries=entries),
            g3.common_prefix_proof(**kw,entries=[dict(entries[0],result_sha256="f"*64),entries[1]])):
            self.assertEqual(g3.compare_common_prefix(local,peer)["state"],"HOLD_REVIEW")
        self.assertFalse(g3.compare_common_prefix(local,local)["automatic_retry"])
        for bad in (entries[::-1],[dict(entries[0],result_sha256=None)],
                    [dict(entries[0],seq=True)],[dict(entries[0],extra=1)]):
            with self.assertRaises(g3.BudgetError):g3.common_prefix_proof(**kw,entries=bad)

    def test_old_foundation_distribution_without_v2_modules(self):
        import subprocess
        import zipfile
        from build_foundation_package import build
        root=Path(__file__).resolve().parent
        tmp=Path(self.tmp.name)
        archive=build(root,tmp/"foundation.zip")
        dest=tmp/"installed"
        with zipfile.ZipFile(archive) as z:
            self.assertNotIn("app/hlt_v2_provider.py",z.namelist())
            z.extractall(dest)
        script=r"""
import importlib.util
import sys
from copy import deepcopy
sys.path.insert(0,sys.argv[1])
from app.foundation_runtime import Runtime,Budget,Control,BudgetError,STRICT_ROOT
from app.foundation_store import Store
assert importlib.util.find_spec('app.hlt_v2_provider') is None
class Vault:
    def __init__(self): self.data={}
    def load(self):return deepcopy(self.data)
    def save(self,s):self.data=deepcopy(s)
store=Store(Vault())
rt=Runtime(store,'a','p',Budget(tokens=100),Control())
rt.before_request()
rt.on_response({'usage':{'input_tokens':2,'output_tokens':3}})
assert rt.data['requests']==1 and rt.data['output_tokens']==3
bad=Runtime(store,'b','p',Budget(tokens=100),Control())
def fail(_,r):
    r.before_request()
    raise OSError('fixture')
try: bad.run('fixture',fail,lambda *_:None)
except OSError:pass
else:raise AssertionError('missing exception')
assert bad.data['state']=='needs_review' and bad.data['usage_missing']==1
blocked=Runtime(store,'c','p',Budget(tokens=100),Control())
store.change(lambda s:s.setdefault(STRICT_ROOT,{}).update({'fixture':{'state':'PENDING'}}))
try:blocked.before_request()
except BudgetError as e:assert str(e)=='STRICT_RESERVATION_IN_FLIGHT'
else:raise AssertionError('missing strict interlock')
assert blocked.data['requests']==0
assert 'app.hlt_v2_provider' not in sys.modules
"""
        result=subprocess.run([sys.executable,"-I","-c",script,str(dest)],
                              cwd=dest,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


    def test_provider_transport_interlock(self):
        """Actual installed transport entry points, fake HTTP only."""
        import threading
        import time
        from unittest.mock import patch
        from app.siwc_protocol import ProtocolError
        from app.siwc_login import Session
        from app.siwc_transport import infer_once
        from app.deepseek_provider import DeepSeekClient,DeepSeekError
        from app.collaboration_ledger import Ledger
        session=Session("fixture","subject","secret","id","refresh",
                        "resource.invoke chatgpt.tokens.use.direct",time.time()+100)
        request=dict(model="fixture",input=[],store=False,stream=True)
        ds=DeepSeekClient("sk-syntheticfixture")
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"egress-ledger.json"))
        lock=threading.RLock()
        kw=dict(provider="fixture",model="fixture-bounded",decision_sha256="a"*64,
                request_body=b"fixture",authorized=lambda:True,bound_adapter=fixture_bound,day=self.day)
        entered=threading.Barrier(3)
        release=threading.Event()
        def interrupted(*args,**kwargs):
            entered.wait(timeout=5)
            if not release.wait(5):raise AssertionError("fixture deadline")
            raise OSError("fixture")
        # Normal GPT and DeepSeek calls can still overlap. Strict acquisition
        # must refuse before either Store reservation or Ledger mutation.
        with patch("app.siwc_transport.build_opener") as gpt,patch("app.deepseek_provider.build_opener") as deep:
            gpt.return_value.open.side_effect=interrupted
            deep.return_value.open.side_effect=interrupted
            with ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(infer_once,session,request)
                b=pool.submit(ds.response,[],"fixture")
                try:
                    entered.wait(timeout=5)
                    before=self.store.read()
                    with self.assertRaisesRegex(ProtocolError,"PROVIDER_EGRESS_BUSY"):
                        g3.execute_bounded_request(self.rt,ledger,lock,send=lambda _:self.fail("sent"),**kw)
                    self.assertEqual(self.store.read(),before)
                    self.assertFalse(ledger._rows()[1])
                finally:release.set()
                with self.assertRaisesRegex(ProtocolError,"transport interrupted"):a.result(timeout=5)
                with self.assertRaisesRegex(DeepSeekError,"通信エラー"):b.result(timeout=5)
        # While strict reservation is in flight, neither real provider
        # entry point may reach the HTTP opener, even from the same thread.
        with patch("app.siwc_transport.build_opener") as gpt,patch("app.deepseek_provider.build_opener") as deep:
            def send(raw):
                with self.assertRaisesRegex(ProtocolError,"STRICT_PROVIDER_EGRESS_BUSY"):
                    infer_once(session,request)
                with self.assertRaisesRegex(DeepSeekError,"STRICT_PROVIDER_EGRESS_BUSY"):
                    ds.response([],"fixture")
                with self.assertRaisesRegex(ProtocolError,"PROVIDER_EGRESS_BUSY"):
                    g3.execute_bounded_request(self.rt,ledger,lock,send=lambda _:self.fail("sent"),**kw)
                gpt.assert_not_called();deep.assert_not_called()
                return {"usage":{"input_tokens":10,"output_tokens":15}}
            g3.execute_bounded_request(self.rt,ledger,lock,send=send,**kw)
            self.assertEqual(self.rt.data["requests"],1)
            # Verify the gate releases after settlement; no actual network.
            gpt.return_value.open.side_effect=OSError("fixture")
            deep.return_value.open.side_effect=OSError("fixture")
            with self.assertRaisesRegex(ProtocolError,"transport interrupted"):infer_once(session,request)
            with self.assertRaisesRegex(DeepSeekError,"通信エラー"):ds.response([],"fixture")
            self.assertEqual(gpt.call_count,1);self.assertEqual(deep.call_count,1)
        print("CQ02_EGRESS PASS ordinary_concurrency strict_exclusion both_transports release",flush=True)


    def test_accounted_transport_exact_body_single_dispatch(self):
        """Existing HTTP paths, fake openers; no real authentication or network."""
        import threading
        import time
        from unittest.mock import patch
        from app.siwc_protocol import ProtocolError,text_request
        from app.siwc_login import Session
        from app.siwc_transport import infer_accounted_once,infer_once
        from app.deepseek_provider import DeepSeekClient,DeepSeekError,request_body
        from app.collaboration_ledger import Ledger
        session=Session("fixture","subject","secret","id","refresh",
                        "resource.invoke chatgpt.tokens.use.direct",time.time()+100)
        ds=DeepSeekClient("sk-syntheticfixture")
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"accounted-transport-ledger.json"))
        lock=threading.RLock()
        gpt_req=text_request("fixture-gpt",[dict(role="user",content="fixture")],[dict(slug="fixture-gpt")])
        for name,model,request,call,err,opener,parser in (
            ("GPT","fixture-gpt",gpt_req,lambda raw:infer_accounted_once(session,raw),ProtocolError,
             "app.siwc_transport.build_opener","app.siwc_transport.parse_http_response"),
            ("DeepSeek","deepseek-flash",request_body([],"fixture","deepseek-flash"),ds.accounted_response,
             DeepSeekError,"app.deepseek_provider.build_opener","app.deepseek_provider.parse_sse")):
            rt=Runtime(self.store,"fixture-"+name,"fixture-project",Budget(tokens=100),Control())
            body=json.dumps(request,ensure_ascii=False).encode("utf-8")
            result=dict(usage=dict(input_tokens=10,output_tokens=15))
            with patch(opener) as net,patch(parser,return_value=result):
                net.return_value.open.return_value.__enter__.return_value.headers.get_content_type.return_value="text/event-stream"
                with self.assertRaisesRegex(err,"ACCOUNTED_DISPATCH_UNAVAILABLE"):call(body)
                net.assert_not_called()
                def send(raw):
                    modified=dict(request,input=[dict(role="user",content="changed")])
                    with self.assertRaisesRegex(err,"ACCOUNTED_DISPATCH_UNAVAILABLE"):
                        call(json.dumps(modified,ensure_ascii=False).encode("utf-8"))
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        with self.assertRaisesRegex(err,"ACCOUNTED_DISPATCH_UNAVAILABLE"):
                            pool.submit(call,raw).result(timeout=5)
                    with self.assertRaisesRegex(ProtocolError,"STRICT_PROVIDER_EGRESS_BUSY"):
                        infer_once(session,gpt_req)
                    with self.assertRaisesRegex(DeepSeekError,"STRICT_PROVIDER_EGRESS_BUSY"):
                        ds.response([],"fixture")
                    net.assert_not_called()
                    actual=call(raw)
                    with self.assertRaisesRegex(err,"ACCOUNTED_DISPATCH_UNAVAILABLE"):call(raw)
                    self.assertEqual(net.return_value.open.call_count,1)
                    self.assertEqual(net.return_value.open.call_args.args[0].data,raw)
                    return actual
                g3.execute_reported_request(rt,ledger,lock,provider=name,model=model,
                    decision_sha256="a"*64,request_body=body,authorized=lambda:True,
                    approved_policy=g3.REPORTED_POLICY,capability_ready=lambda:True,send=send,day=self.day)
                self.assertEqual((rt.data["requests"],rt.data["input_tokens"],rt.data["output_tokens"]),(1,10,15))
                with self.assertRaisesRegex(err,"ACCOUNTED_DISPATCH_UNAVAILABLE"):call(body)
                self.assertEqual(net.return_value.open.call_count,1)
        print("CQ02_ACCOUNTED_TRANSPORT PASS two_providers exact_body one_dispatch thread_bound no_ordinary_bypass",flush=True)

    def test_settled_invalid_response_is_recorded_without_retry(self):
        import threading
        from app.collaboration_ledger import Ledger
        from unittest.mock import patch
        cases=[(None,"PLAN","MODEL_FORMAT",False),
               ("not JSON","PLAN","MODEL_FORMAT",True),
               ("x"*(codec.FRAME_BYTES+1),"PLAN","MODEL_FORMAT",False),
               ("\ud800","PLAN","MODEL_FORMAT",False),
               ("{}","ANALYSIS","TYPED_EVIDENCE",True)]
        for i,(raw,stage,reason,retained) in enumerate(cases):
            with self.subTest(i=i):
                store=Store(FileFixtureVault(Path(self.tmp.name)/("invalid-"+str(i)+".json")))
                rt=Runtime(store,"fixture","fixture-project",Budget(tokens=100),Control())
                ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/("invalid-ledger-"+str(i)+".json")))
                q=dict(cycle=1,stage=stage,request_sha256="a"*64)
                calls=[]
                def send(body):
                    calls.append(body)
                    return dict(text=raw,usage=dict(input_tokens=10,output_tokens=15))
                def execute(_,runtime):
                    response=g3.execute_bounded_request(runtime,ledger,threading.RLock(),
                        provider="fixture",model="fixture-bounded",decision_sha256=q["request_sha256"],
                        request_body=b"fixture",authorized=lambda:True,send=send,
                        bound_adapter=fixture_bound,day=self.day)
                    return g3.validate_decision_response(q,runtime,response)
                with self.assertRaises(g3.BudgetError):
                    rt.run("fixture",execute,lambda *_:self.fail("unexpected commit"))
                saved=store.read()["runs"][rt.id]
                a=saved["hlt_provider_attempts"][0]
                self.assertEqual((a["response_validation"],a["validation_error"]),("REJECTED",reason))
                self.assertEqual(a["response_text_retained"],retained)
                self.assertEqual(a["provider_response"],raw if retained else None)
                if type(raw) is str and raw!="\ud800":
                    self.assertEqual(a["provider_response_sha256"],hashlib.sha256(raw.encode()).hexdigest())
                self.assertEqual((saved["requests"],saved["input_tokens"],saved["output_tokens"],saved["usage_missing"]),(1,10,15,0))
                self.assertEqual(saved["state"],"needs_review")
                self.assertEqual(calls,[b"fixture"])
        print("CQ02_INVALID_RESPONSE PASS 5_rejected exact_or_hash_only settled_usage no_retry",flush=True)

    def test_installed_readiness_is_closed_and_read_only(self):
        from app import hlt_v2_contract as c
        from copy import deepcopy
        state=dict(projects={"fixture":{"root":"private fixture root"}})
        self.assertIn("NO_CONFIRMED_LOCAL_CONTRACT",g3.installed_execution_readiness(state,"fixture")["blockers"])
        pair="a"*32;sid="b"*32;key=b"x"*32
        hub=c.offer("HUB","c"*32);lab=c.offer("LAB","d"*32)
        ids=dict(pairing_id=pair,session_id=sid)
        t=c.transcript(hub,lab,**ids)
        pin=c.pin_candidate(key,"HUB",hub,lab,**ids,
            hub_confirmation=c.confirmation(key,"HUB",t),lab_confirmation=c.confirmation(key,"LAB",t))
        state[c.PIN_KEY]={sid:pin}
        state[c.CONTROL_INTENTS]={sid:dict(state="CONFIRMED",project="fixture",**ids,
            profile_sha256=codec.PROFILE_SHA256,contract_sha256=c.digest(t),
            project_root_sha256=c.digest(state["projects"]["fixture"]["root"]))}
        before=deepcopy(state)
        out=g3.installed_execution_readiness(state,"fixture")
        self.assertEqual(out["local_confirmed_contracts"],1)
        self.assertEqual(out["live_peer"],"NOT_CHECKED")
        self.assertEqual(out["state"],"BLOCKED")
        self.assertFalse(out["production_execution"])
        self.assertEqual(out["authority"],"NOT_ESTABLISHED")
        self.assertIn("PROVIDER_HARD_TOKEN_BOUND_UNPROVEN",out["blockers"])
        self.assertIn("INSTALLED_EXECUTION_GRANT_UNAVAILABLE",out["blockers"])
        self.assertNotIn("private fixture root",str(out))
        self.assertNotIn(sid,str(out))
        self.assertEqual(state,before)
        state["projects"]["fixture"]["root"]="changed"
        state[g3.ROOT]={"fixture":{"state":"UNKNOWN"}}
        out=g3.installed_execution_readiness(state,"fixture")
        self.assertEqual(out["local_confirmed_contracts"],0)
        self.assertIn("CONTROL_STATE_NEEDS_REVIEW",out["blockers"])
        self.assertIn("STRICT_ACCOUNTING_NEEDS_REVIEW",out["blockers"])
        print("CQ02_READINESS PASS saved_not_live blocked no_authority no_mutation",flush=True)


    def test_finite_v2_consent_separate_from_control(self):
        from app import hlt_v2_contract as c
        from copy import deepcopy
        store=self.store
        p=legacy.Pairing(47831,"a"*32,"b"*32,b"x"*32)
        ids=dict(pairing_id=p.pairing_id,session_id=p.session_id)
        hub=c.offer("HUB","c"*32);lab=c.offer("LAB","d"*32)
        t=c.transcript(hub,lab,**ids)
        pin=c.pin_candidate(p.key,"HUB",hub,lab,**ids,
            hub_confirmation=c.confirmation(p.key,"HUB",t),lab_confirmation=c.confirmation(p.key,"LAB",t))
        project="fixture-project";root=str(Path(self.tmp.name).resolve())
        def setup(s):
            s.setdefault("projects",{})[project]={"root":root}
            s[c.PIN_KEY]={p.session_id:pin}
            s[c.CONTROL_INTENTS]={p.session_id:dict(state="CONFIRMED",project=project,**ids,
                profile_sha256=codec.PROFILE_SHA256,contract_sha256=c.digest(t),
                project_root_sha256=c.digest(root))}
        store.change(setup)
        roles={stage:dict(provider="DeepSeek",model="deepseek-flash") if stage in ("CRITIQUE","REASSESS")
               else dict(provider="GPT",model="fixture-gpt") for stage in legacy.STAGES}
        identities={"GPT":"1"*64,"DeepSeek":"2"*64}
        current=[dict(identities)];ready=[True]
        kw=dict(issued=100,deadline=700,roles=roles,provider_identity=identities,
                catalog=[{"slug":"fixture-gpt"}],current_identity=lambda:current[0],approved=True)
        before=store.read()
        with self.assertRaisesRegex(g3.BudgetError,"UNSUPPORTED_CAPABILITY"):
            g3.ExecutionConsent.provision(store,p,project,**kw)
        for changes in (dict(approved=False),dict(policy="REPORTED_USAGE_STOP"),dict(tokens=30001),
                        dict(deadline=1901),dict(max_decisions=11),dict(catalog=[])):
            with self.assertRaises(g3.BudgetError):
                g3.ExecutionConsent.provision(store,p,project,capability_ready=lambda:True,**dict(kw,**changes))
            self.assertEqual(store.read(),before)
        consent=g3.ExecutionConsent.provision(store,p,project,capability_ready=lambda:ready[0],**kw)
        row=consent.snapshot()
        self.assertNotIn("key",row)
        self.assertNotIn(p.key.hex(),str(row))
        self.assertTrue(consent.active(100))
        self.assertFalse(consent.active(99));self.assertFalse(consent.active(700))
        self.assertNotIn("hlt_v2_sessions",store.read())
        self.assertEqual(store.read()["runs"],before["runs"])
        self.assertEqual(store.read()[c.CONTROL_INTENTS],before[c.CONTROL_INTENTS])
        reopened=Store(FileFixtureVault(self.path))
        cc=g3.ExecutionConsent(reopened,p,project,current_identity=lambda:current[0],
                               capability_ready=lambda:ready[0])
        self.assertTrue(cc.active(101))
        current[0]={"GPT":"3"*64,"DeepSeek":"2"*64}
        self.assertFalse(cc.active(101))
        current[0]=dict(identities);ready[0]=False
        self.assertFalse(cc.active(101))
        ready[0]=True
        with self.assertRaisesRegex(g3.BudgetError,"EXECUTION_CONSENT_EXISTS"):
            g3.ExecutionConsent.provision(reopened,p,project,capability_ready=lambda:True,**kw)
        # A changed project must stop execution but not prevent local revocation.
        reopened.change(lambda s:s["projects"][project].update(root=root+"/changed"))
        self.assertFalse(cc.active(101))
        cc.revoke()
        reopened.change(lambda s:s["projects"][project].update(root=root))
        self.assertFalse(cc.active(101))
        self.assertTrue(reopened.read()[g3.EXECUTION_CONSENTS][p.session_id]["revoked"])
        print("CQ02_EXECUTION_CONSENT PASS strict_default_refusal finite_identity expiry revoke no_grant_from_control",flush=True)


    def test_installed_host_requires_explicit_consent_and_capability(self):
        from app.foundation_runtime import Scheduler
        before=self.store.read()
        kw=dict(roles={},provider_identity={},current_identity=lambda:{},catalog=[],
                session_for=lambda:self.fail("session access"),
                deepseek_client=None,now=lambda:100,allowed=lambda:True)
        for approved,ready,reason in ((False,True,"EXECUTION_CONSENT"),
                                      (True,False,"UNSUPPORTED_CAPABILITY")):
            with self.assertRaisesRegex(g3.BudgetError,reason):
                g3.start_reported_host(self.store,None,"fixture-project",Scheduler(),Control(),
                    None,None,approved=approved,capability_ready=lambda:ready,**kw)
            self.assertEqual(self.store.read(),before)

    def test_reported_usage_candidate_records_actual_crossing_and_stops(self):
        import threading
        from app.collaboration_ledger import Ledger
        from app.siwc_protocol import ProtocolError
        ledger=Ledger(FileFixtureVault(Path(self.tmp.name)/"reported-ledger.json"))
        lock=threading.RLock()
        store=self.store;rt=self.rt;calls=[]
        kw=dict(provider="fixture",model="fixture-bounded",decision_sha256="a"*64,
                request_body=b"exact",authorized=lambda:True,day=self.day)
        def send(raw):
            calls.append(raw);return dict(text="fixture",usage=dict(input_tokens=95,output_tokens=20))
        before=store.read()
        with self.assertRaisesRegex(g3.BudgetError,"UNSUPPORTED_CAPABILITY"):
            g3.execute_reported_request(rt,ledger,lock,approved_policy=g3.REPORTED_POLICY,send=send,**kw)
        with self.assertRaisesRegex(g3.BudgetError,"EXECUTION_BUDGET_POLICY"):
            g3.execute_reported_request(rt,ledger,lock,approved_policy=g3.STRICT_POLICY,
                capability_ready=lambda:True,send=send,**kw)
        self.assertEqual(store.read(),before);self.assertFalse(calls)
        g3.execute_reported_request(rt,ledger,lock,approved_policy=g3.REPORTED_POLICY,
            capability_ready=lambda:True,send=send,**kw)
        saved=store.read()["runs"][rt.id];row=store.read()[g3.ROOT][saved["strict_reservation_id"]]
        self.assertEqual((saved["requests"],saved["input_tokens"],saved["output_tokens"]),(1,95,20))
        self.assertEqual(row["state"],"SETTLED")
        self.assertEqual(row["budget_policy"],g3.REPORTED_POLICY)
        self.assertEqual(saved["provider_budget_policy"],g3.REPORTED_POLICY)
        self.assertTrue(row["threshold_reached"])
        self.assertIsNone(row["input_bound"]);self.assertIsNone(row["output_bound"])
        self.assertEqual(calls,[b"exact"])
        rt.data["phase"]="checkpoint";rt.save()
        before=store.read()
        with self.assertRaises(ProtocolError):
            g3.execute_reported_request(rt,ledger,lock,approved_policy=g3.REPORTED_POLICY,
                capability_ready=lambda:True,send=send,**dict(kw,decision_sha256="b"*64))
        self.assertEqual(store.read(),before)
        self.assertEqual(calls,[b"exact"])
        self.assertEqual(len(ledger._rows()[1]),1)
        print("CQ02_REPORTED_POLICY PASS actual_115_over_100 next_send_refused default_disabled",flush=True)

    def test_reported_policy_no_switch_or_unknown_replay(self):
        r=g3.ReportedReservations(self.store,approved_policy=g3.REPORTED_POLICY)
        rid=r.reserve(**self.kw)
        before=self.store.read()
        with self.assertRaisesRegex(g3.BudgetError,"EXECUTION_BUDGET_POLICY_CHANGED"):
            self.r.settle(rid,{"input_tokens":1,"output_tokens":1})
        self.assertEqual(self.store.read(),before)
        self.assertEqual(r.settle(rid,{"input_tokens":10,"output_tokens":15}),"SETTLED")
        self.store.change(lambda s:s["runs"][self.rt.id].update(phase="checkpoint"))
        before=self.store.read()
        with self.assertRaisesRegex(g3.BudgetError,"EXECUTION_BUDGET_POLICY_CHANGED"):
            self.r.reserve(**dict(self.kw,decision_sha256="b"*64))
        self.assertEqual(self.store.read(),before)
        rid2=r.reserve(**dict(self.kw,decision_sha256="b"*64))
        self.assertEqual(r.settle(rid2,None),"UNKNOWN")
        s=self.store.read()
        self.assertEqual(s["runs"][self.rt.id]["usage_missing"],1)
        with self.assertRaises(g3.BudgetError):
            r.reserve(**dict(self.kw,decision_sha256="c"*64))
        self.assertEqual(self.store.read(),s)
        print("CQ02_REPORTED_POLICY PASS policy_immutable unknown_no_replay",flush=True)
