"""CQ-01 baseline audit. Existing synthetic fixtures only; no product modification.
Run against an exact Lab checkout. Every case has an isolated temporary fixture.
"""
import json, os, sys, unittest
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from app import hlt_local as h

LAB=os.environ.get("CHAPPY_HLT_LAB")
STAGES=("PLAN","CRITIQUE","REVISION","REASSESS","ANALYSIS")
LENGTHS=(299,300,301,309,600,1000)
ALPHABETS={"ascii":"a","jp":"判","supplementary":"😀"}

def fields(payload,stage):
    if stage=="PLAN":return [(payload,k) for k in h.PLAN_TEXT]
    if stage in ("CRITIQUE","REASSESS"):
        return [(x,"evidence") for x in payload["assessments"].values()]+[(payload,"improvement" if stage=="CRITIQUE" else "conclusion")]
    if stage=="REVISION":
        # Keep proposal relationship and change rule intact; audit responses.
        return [(payload["proposal"],k) for k in h.PLAN_TEXT if k!="question"]+[(payload["responses"],k) for k in payload["responses"]]
    return [(payload,k) for k in ("interpretation","limitations",*h.FOLLOWUP_TEXT) if payload[k]]

def size(v,ascii=True,compact=True):
    return len(json.dumps(v,ensure_ascii=ascii,allow_nan=False,sort_keys=True,
        separators=(",",":") if compact else None).encode("utf-8"))

@unittest.skipUnless(LAB,"exact synthetic Lab checkout required")
class CommunicationCapacityAudit(unittest.TestCase):
    def test_cq01_actual_stage_capacity(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import test_runner_zip_synthetic_cycles as lt
        import runner_synthetic_cycles as cycles
        rows=[]
        def run_case(stage,n,alphabet,mode):
            f=lt.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
            f.setUp()
            try:
                for _ in range(30):
                    out=f.run_tick()
                    if out["state"]!="NEED_DECISION":continue
                    q=out["request"];answer=f.answer(out)
                    if q["stage"]!=stage or q["cycle"]!=1:
                        f.run_tick(answer);continue
                    p=answer["payload"];selected=fields(p,stage)
                    if mode=="single":selected=selected[-1:]
                    for obj,key in selected:obj[key]=ALPHABETS[alphabet]*n
                    before={x:x.read_bytes() for x in f.root.rglob("*.json")}
                    row=dict(stage=stage,length=n,alphabet=alphabet,mode=mode,
                        fields=len(selected),utf8=size(p,False),ascii=size(p),
                        legacy_raw_chars=len(json.dumps(p)),decision_bytes=len(h.canonical(answer)))
                    # Measure exact signed Hub request shape with fixed test-only IDs/key.
                    req=dict(v=1,kind="request",pairing_id="a"*32,session_id="e"*32,
                        request_id="b"*32,issued=101,op="tick",seq=1,body={"response":answer})
                    row["signed_tick_bytes"]=len(h.canonical(dict(req,mac="c"*64)))
                    try:
                        template=h.trading_lab_template(q)
                        h.validate_provider_payload(p,template)
                        h.validate_acceptance_payload(p,template,q)
                        row["hub"]="PASS"
                    except Exception as exc:row["hub"]=str(exc)[:100]
                    captured=[]
                    old=cycles._once
                    def observe(path,v):
                        captured.append((path.name,size(v,True,False)))
                        return old(path,v)
                    try:
                        with patch.object(cycles,"_once",side_effect=observe):
                            result=f.run_tick(answer)
                        row["lab"]=result["state"]
                        saved=f.root/("synthetic_cycle_%02d"%q["cycle"])/(stage.lower()+".local.json")
                        self.assertTrue(saved.exists())
                        actual=json.loads(saved.read_text(encoding="utf-8"))["value"]
                        raw=actual["response"] if "response" in actual else actual
                        self.assertEqual(raw,p)
                        row["actual_saved_bytes"]=saved.stat().st_size
                        nxt=f.run_tick()
                        row["next_state"]=nxt["state"]
                        # exact signed response/receipt envelope byte estimates using actual next kernel result
                        env=dict(v=1,kind="response",pairing_id="a"*32,session_id="e"*32,
                            request_id="b"*32,request_sha256="c"*64,op="tick",seq=1,body=nxt,mac="d"*64)
                        row["next_response_bytes"]=size(env)
                        env.update(op="receipt",seq=None,body={"state":"FOUND","seq":1,
                            "request_sha256":"c"*64,"result":nxt})
                        row["next_receipt_bytes"]=size(env)
                    except (ValueError,FileExistsError) as exc:
                        row["lab"]=str(exc)[:100]
                        # If mutation was accepted but next stage cannot be read, label separately.
                        row["files_changed"]=any(not x.exists() or x.read_bytes()!=v for x,v in before.items()) or any(x not in before for x in f.root.rglob("*.json"))
                    row["attempted_wrappers"]=captured
                    return row
                self.fail("missing stage "+stage)
            finally:f.doCleanups()
        for stage in STAGES:
            for n in LENGTHS:
                for alphabet in ALPHABETS:
                    for mode in ("single","all"):
                        row=run_case(stage,n,alphabet,mode)
                        rows.append(row)
                        print("CQ01_STAGE "+json.dumps(row,ensure_ascii=True,sort_keys=True),flush=True)
        self.assertEqual(len(rows),180)
        self.assertTrue(any(x["hub"]=="PASS" and x["lab"]!="SAVED" for x in rows),"expected cross-layer size mismatch")
        self.assertTrue(any(x["lab"]=="SAVED" for x in rows))
        self.assertTrue(all(x["hub"]!="PASS" for x in rows if x["length"]>300))
        print("CQ01_SUMMARY "+json.dumps({"cases":len(rows),"hub":dict(Counter(x["hub"] for x in rows)),
             "lab":dict(Counter(x["lab"] for x in rows)),"real_ai":0,"market":0},sort_keys=True),flush=True)
