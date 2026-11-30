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
