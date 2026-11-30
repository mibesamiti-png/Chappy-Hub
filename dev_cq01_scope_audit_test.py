"""Independent confirmation of CQ1 audit harness closure. Test-only, no product change."""
import ast
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

LAB=os.environ.get("CHAPPY_HLT_LAB")

@unittest.skipUnless(LAB,"exact Lab audit checkout required")
class CQ01ScopeAudit(unittest.TestCase):
    def test_candidate_revalidation_uses_one_isolated_namespace(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq01_capacity_candidates as audit
        import test_runner_zip_plan_proposals as old
        import test_runner_zip_synthetic_cycles as fixture
        import runner_synthetic_cycles as cycles
        import runner_hlt_wire as wire
        names={"plan_validate","plan_review","critique_evaluate","revision_evaluate",
               "reassess_evaluate","pilot_analysis_evaluate"}
        class Limits(ast.NodeTransformer):
            def visit_Constant(self,node):
                if type(node.value) is int and node.value in (300,4096,8192):
                    return ast.copy_location(ast.Constant(65536),node)
                return node
        def isolated():
            nodes=deepcopy(old.nodes)
            for i,node in enumerate(nodes):
                if isinstance(node,ast.FunctionDef) and node.name in names:
                    nodes[i]=Limits().visit(node)
            scope=dict(old.scope)
            exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),
                         str(old.SOURCE),"exec"),scope)
            for name in names-{"plan_review"}:
                original=scope[name]
                def bounded(raw,*a,_fn=original,**kw):
                    if len(wire.canonical(json.loads(raw)))>32768:raise ValueError("CQ_STAGE_BYTES")
                    return _fn(raw,*a,**kw)
                scope[name]=bounded
            for name in ("critique_record","revision_record","reassess_record","plan_evaluate",
                         "pilot_analysis_record","plan_review"):
                self.assertIs(scope[name].__globals__,scope)
                self.assertIs(old.scope[name].__globals__,old.scope)
            return scope
        cases=[]
        for stage in audit.STAGES:
            for alphabet in ("ascii","jp"):
                f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
                f.setUp()
                try:
                    f.s=isolated()
                    original=f.s["pilot_compare"]
                    def compute():
                        f.computations+=1
                        return original()
                    f.s["pilot_compare"]=compute
                    def once(path,value):
                        raw=json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()
                        if len(raw)>65536:raise ValueError("CQ_RECORD_BYTES")
                        with path.open("xb") as stream:
                            stream.write(raw);stream.flush();os.fsync(stream.fileno())
                    def read(path):
                        with path.open("rb") as stream:raw=stream.read(65537)
                        if len(raw)>65536:raise ValueError("CQ_RECORD_BYTES")
                        return json.loads(raw)
                    changed=False;steps=[];target=None;largest=0
                    with patch.object(cycles,"_once",side_effect=once),patch.object(cycles,"_read",side_effect=read):
                        for seq in range(1,41):
                            out=f.run_tick()
                            largest=max(largest,len(wire.sign_response(audit.request(seq,None),out,key=audit.KEY)))
                            if out["state"] in ("STOPPED","COMPLETE"):
                                self.assertEqual(out["completed_cycles"],2)
                                break
                            if out["state"]!="NEED_DECISION":continue
                            q=out["request"];answer=f.answer(out)
                            if q["stage"]==stage and q["cycle"]==1:
                                self.assertFalse(changed)
                                # Keep PLAN questions distinct and follow-up equality intact.
                                for obj,k in audit.fields(answer["payload"],stage):
                                    obj[k]=audit.sample(audit.ALPHABETS[alphabet],600)
                                changed=True
                                target=f.root/("synthetic_cycle_%02d"%q["cycle"])/(stage.lower()+".local.json")
                            if stage=="ANALYSIS" and q["cycle"]==2 and q["stage"]=="PLAN":
                                prior=q["context"]["previous"]["response"]
                                for k in ("question","method","expected_evidence","stop_condition"):
                                    answer["payload"][k]=prior["next_"+k]
                            # Revision fixture appends text to prior method; preserve exact semantics.
                            self.assertEqual(f.run_tick(answer)["state"],"SAVED")
                            steps.append((q["cycle"],q["stage"]))
                            if target is not None and q["cycle"]==1 and q["stage"]==stage:
                                saved=read(target)["value"]
                                self.assertEqual(saved.get("response",saved),answer["payload"])
                        else:self.fail("finite fixture did not terminate")
                        self.assertTrue(changed)
                        self.assertEqual(f.computations,1)
                        before={p:p.read_bytes() for p in f.root.rglob("*.json")}
                        self.assertEqual(f.run_tick(),out)
                        self.assertEqual(before,{p:p.read_bytes() for p in before})
                    cases.append(dict(stage=stage,alphabet=alphabet,saved_bytes=target.stat().st_size,
                        max_signed_response_bytes=largest,steps=len(steps),computations=f.computations))
                    print("CQ01_SCOPE_CASE "+json.dumps(cases[-1],sort_keys=True),flush=True)
                finally:f.doCleanups()
        self.assertEqual(len(cases),10)
        # Explicitly confirm legacy scope still rejects a 600-char PLAN field.
        f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp()
        try:
            q=f.run_tick();v=f.answer(q)["payload"];v["method"]="a"*600
            with self.assertRaisesRegex(ValueError,"PLAN_TEXT"):
                old.scope["plan_validate"](json.dumps(v),q["request"]["context"]["record"])
        finally:f.doCleanups()


    def test_chained_hub_context_capacity(self):
        """Candidate-only full chain. No provider, RPC journal, or product changes."""
        import inspect
        import textwrap
        from app import hlt_local as hub
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq01_capacity_candidates as audit
        import test_runner_zip_synthetic_cycles as fixture
        import runner_synthetic_cycles as cycles
        import runner_hlt_wire as wire

        # Isolate only candidate text limits; all other semantic checks remain.
        def candidate_validator(limit, cap):
            class Limits(ast.NodeTransformer):
                def visit_Constant(self,node):
                    if type(node.value) is int and node.value in (300,4096,8192):
                        return ast.copy_location(ast.Constant(limit if node.value==300 else 65536),node)
                    return node
            env=dict(vars(hub))
            node=ast.parse(textwrap.dedent(inspect.getsource(hub.validate_acceptance_payload)))
            exec(compile(ast.fix_missing_locations(Limits().visit(node)),"<cq01-only>","exec"),env)
            check=env["validate_acceptance_payload"]
            def validate(payload,template,q):
                if len(wire.canonical(payload))>cap:
                    raise ValueError("CQ_STAGE_BYTES")
                check(payload,template,q)
            return validate

        cases=[("B1000","ascii",1000),("B1000","jp",1000),
               ("C32K","ascii",600),("C32K","jp",600),
               ("C32K","supplementary",1000),("C32K","escaped",1000)]
        reports=[]
        for profile,alphabet,n in cases:
            with self.subTest(profile=profile,alphabet=alphabet):
                f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
                f.setUp()
                try:
                    limit,cap=audit.PROFILES[profile]
                    f.s=audit.experiment_scope(limit,cap)
                    original=f.s["pilot_compare"]
                    def compute():
                        f.computations+=1
                        return original()
                    f.s["pilot_compare"]=compute
                    def once(path,value):
                        raw=json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()
                        if len(raw)>65536:raise ValueError("CQ_RECORD_BYTES")
                        with path.open("xb") as stream:
                            stream.write(raw);stream.flush();os.fsync(stream.fileno())
                    def read(path):
                        with path.open("rb") as stream:raw=stream.read(65537)
                        if len(raw)>65536:raise ValueError("CQ_RECORD_BYTES")
                        return json.loads(raw)
                    validate=candidate_validator(limit,cap)
                    steps=[];status="INCOMPLETE";seq=0
                    with patch.object(cycles,"_once",side_effect=once),patch.object(cycles,"_read",side_effect=read):
                        for _ in range(40):
                            out=f.run_tick();seq+=1
                            if out["state"] in ("STOPPED","COMPLETE"):
                                self.assertEqual(out["completed_cycles"],2)
                                self.assertEqual(out["reason"],"EVALUATOR_STOP")
                                self.assertEqual(f.computations,1)
                                before={p:p.read_bytes() for p in f.root.rglob("*.json")}
                                self.assertEqual(f.run_tick(),out)
                                self.assertEqual(before,{p:p.read_bytes() for p in before})
                                status="COMPLETE";break
                            if out["state"]!="NEED_DECISION":continue
                            q=out["request"];stage=q["stage"];cycle=q["cycle"]
                            answer=f.answer(out);p=answer["payload"]
                            for obj,k in audit.fields(p,stage):
                                # Stage/cycle/field markers preserve distinct questions and revision changes.
                                marker="%s:%s:%s:"%(cycle,stage,k)
                                obj[k]=marker+audit.sample(audit.ALPHABETS[alphabet],n-len(marker))
                            if stage=="PLAN" and cycle==2:
                                prior=q["context"]["previous"]["response"]
                                for k in ("question","method","expected_evidence","stop_condition"):
                                    p[k]=prior["next_"+k]
                            t=hub.trading_lab_template(q)
                            prompt=hub.acceptance_prompt(q,t,typed_analysis=(stage=="ANALYSIS"))
                            # Candidate prompt projection: same complete context and instructions,
                            # not a new wire codec or an active provider prompt.
                            instruction,encoded=prompt.rsplit("\n",1)
                            context=json.loads(encoded)
                            self.assertEqual(context["context"],q["context"])
                            candidate_json=json.dumps(context,ensure_ascii=False,sort_keys=True,
                                allow_nan=False,separators=(",",":"))
                            candidate_prompt=instruction+"\n"+candidate_json
                            self.assertEqual(json.loads(candidate_json),context)
                            self.assertEqual(candidate_prompt.rsplit("\n",1)[0],instruction)
                            model=hub.model_response_template(t,q)
                            if stage=="PLAN" and cycle==2:
                                self.assertEqual(hub.assemble_provider_payload(
                                    {"kind":"proposal","novelty":p["novelty"]},t,q),p)
                            row=dict(cycle=cycle,stage=stage,context_bytes=len(wire.canonical(q["context"])),
                                prompt_chars=len(prompt),prompt_utf8_bytes=len(prompt.encode("utf-8")),
                                projected_prompt_chars=len(candidate_prompt),
                                projected_prompt_utf8_bytes=len(candidate_prompt.encode("utf-8")),
                                old_prompt_fits=len(prompt)<=30000,
                                projected_prompt_fits=len(candidate_prompt)<=30000,
                                payload_bytes=len(wire.canonical(p)),
                                model_template_bytes=len(wire.canonical(model)),
                                signed_request_bytes=len(wire.canonical(dict(audit.request(seq,answer),mac="c"*64))),
                                signed_response_bytes=len(wire.canonical(dict(v=1,kind="response",
                                    pairing_id="a"*32,session_id="e"*32,request_id="b"*32,
                                    request_sha256="c"*64,op="tick",seq=seq,body=out,mac="d"*64))))
                            steps.append(row)
                            before={x:x.read_bytes() for x in f.root.rglob("*.json")}
                            # Preflight candidate; current prompt cap measured separately,
                            # not silently widened or treated as a negotiated limit.
                            try:
                                hub.validate_provider_payload(p,t)
                                validate(p,t,q)
                                if row["signed_request_bytes"]>wire.LIMIT:
                                    raise ValueError("CQ_WIRE_BYTES")
                                if row["signed_response_bytes"]>wire.LIMIT:
                                    raise ValueError("CQ_CONTEXT_WIRE_BYTES")
                            except (ValueError,hub.HLTError) as exc:
                                status="PREFLIGHT_REJECTED";row["reason"]=str(exc)
                                self.assertEqual(before,{x:x.read_bytes() for x in f.root.rglob("*.json")})
                                break
                            self.assertEqual(f.run_tick(answer)["state"],"SAVED")
                            target=f.root/("synthetic_cycle_%02d"%cycle)/(stage.lower()+".local.json")
                            saved=read(target)["value"]
                            self.assertEqual(saved.get("response",saved),p)
                            row["saved_bytes"]=target.stat().st_size
                        else:self.fail("finite chain did not stop")
                    self.assertNotEqual(status,"INCOMPLETE")
                    if alphabet=="ascii":
                        self.assertEqual(status,"COMPLETE")
                        self.assertEqual(len(steps),8)
                    if profile=="C32K" and alphabet=="jp":
                        self.assertEqual(status,"COMPLETE")
                        self.assertTrue(any(not row["old_prompt_fits"] for row in steps))
                        self.assertTrue(all(row["projected_prompt_fits"] for row in steps))
                    reports.append(dict(profile=profile,alphabet=alphabet,length=n,status=status,
                        computations=f.computations,steps=steps))
                    print("CQ01_CHAIN_HUB "+json.dumps(reports[-1],sort_keys=True),flush=True)
                finally:f.doCleanups()
        self.assertEqual(len(reports),len(cases))
        self.assertTrue(any(r["status"]=="PREFLIGHT_REJECTED" for r in reports))


class CQ01BudgetAudit(unittest.TestCase):
    """Artificial reservation model; not production authorization or token estimation."""
    def test_existing_accounting_and_candidate_reservation(self):
        from dev_foundation_test import Vault
        from app.foundation_store import Store
        from app.foundation_runtime import Runtime, Budget, Control
        from app.siwc_protocol import text_request
        from app.deepseek_provider import request_body
        # Actual existing runtime: last request may cross the configured limit.
        store=Store(Vault())
        rt=Runtime(store,"fixture","project",Budget(tokens=100),Control())
        rt.before_request()
        rt.on_response({"usage":{"input_tokens":90,"output_tokens":5}})
        rt.before_request()
        rt.on_response({"usage":{"input_tokens":10,"output_tokens":10}})
        self.assertEqual(rt.data["input_tokens"]+rt.data["output_tokens"],115)
        gpt=text_request("fixture",[{"role":"user","content":"test"}],[{"slug":"fixture"}])
        deepseek=request_body([],"test","deepseek-flash",max_output=4096)
        self.assertNotIn("max_output_tokens",gpt)
        self.assertEqual(deepseek["max_output_tokens"],4096)

        # Prototype using existing transaction interface and a synthetic namespace.
        # 'input_bound' must be an independently established upper bound; bytes,
        # guessed token ratios and a model name are NOT such evidence.
        vault=Vault()
        ledger=Store(vault)
        ledger.change(lambda s:s.update(cq_fixture={"rows":{},"blocked":False}))
        def reserve(store,ident,project,run,input_bound,output_bound):
            if any(type(v) is not int or v<=0 for v in (input_bound,output_bound)):
                raise ValueError("UNPROVEN_BOUND")
            total=input_bound+output_bound
            def transaction(s):
                state=s["cq_fixture"];rows=state["rows"]
                if state["blocked"] or ident in rows:raise ValueError("BLOCKED_OR_REPLAY")
                def charge(row):
                    return row["actual"] if row["state"]=="SETTLED" else row["reserved"]
                for cap,select in ((100,lambda r:r["run"]==run),
                                   (150,lambda r:r["project"]==project),
                                   (180,lambda r:True)):
                    if sum(charge(r) for r in rows.values() if select(r))+total>cap:
                        raise ValueError("INSUFFICIENT_BUDGET")
                rows[ident]=dict(project=project,run=run,reserved=total,
                    input_bound=input_bound,output_bound=output_bound,state="PENDING")
            store.change(transaction)
        def settle(store,ident,usage):
            def transaction(s):
                state=s["cq_fixture"];row=state["rows"][ident]
                if row["state"]!="PENDING":raise ValueError("NO_PENDING")
                if not isinstance(usage,dict) or any(type(usage.get(k)) is not int or usage[k]<0
                    for k in ("input_tokens","output_tokens")):
                    row["state"]="UNKNOWN";state["blocked"]=True;return "UNKNOWN"
                i,o=usage["input_tokens"],usage["output_tokens"]
                row["actual"]=i+o
                row["state"]="SETTLED"
                if i>row["input_bound"] or o>row["output_bound"]:
                    state["blocked"]=True;return "BOUND_VIOLATION"
                return "SETTLED"
            return store.change(transaction)
        def denied(ident,project,run,i,o,reason):
            before=ledger.read()
            with self.assertRaisesRegex(ValueError,reason):reserve(ledger,ident,project,run,i,o)
            self.assertEqual(before,ledger.read())
        denied("unknown","p","a",None,40,"UNPROVEN_BOUND")
        denied("gpt","p","a",40,None,"UNPROVEN_BOUND")
        reserve(ledger,"a","p","a",30,40)
        denied("a","p","a",1,1,"BLOCKED_OR_REPLAY")
        denied("b","p","a",20,20,"INSUFFICIENT_BUDGET")
        reserve(ledger,"b","p","b",40,40)
        denied("c","p","c",1,1,"INSUFFICIENT_BUDGET")
        denied("d","q","d",20,20,"INSUFFICIENT_BUDGET")
        reopened=Store(vault)
        self.assertEqual(reopened.read(),ledger.read())
        self.assertEqual(settle(reopened,"a",{"input_tokens":20,"output_tokens":20}),"SETTLED")
        reserve(ledger,"c","p","a",10,20)
        self.assertEqual(settle(ledger,"c",None),"UNKNOWN")
        denied("e","q","e",1,1,"BLOCKED_OR_REPLAY")
        self.assertEqual(Store(vault).read()["cq_fixture"]["rows"]["c"]["reserved"],30)
        # An over-bound response must be recorded, not silently capped or retried.
        separate=Store(Vault())
        separate.change(lambda s:s.update(cq_fixture={"rows":{},"blocked":False}))
        reserve(separate,"x","p","a",20,20)
        self.assertEqual(settle(separate,"x",{"input_tokens":21,"output_tokens":20}),"BOUND_VIOLATION")
        self.assertEqual(separate.read()["cq_fixture"]["rows"]["x"]["actual"],41)
        self.assertTrue(separate.read()["cq_fixture"]["blocked"])
        print("CQ01_BUDGET "+json.dumps(dict(old_limit=100,old_measured=115,
            gpt_output_bound="UNPROVEN",deepseek_requested_output_cap=4096,
            prototype="PASS",actual_tokenizer="UNVERIFIED",real_ai=0),sort_keys=True),flush=True)
