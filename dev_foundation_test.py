import asyncio
from copy import deepcopy
from dataclasses import asdict
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app.foundation_store import Store
from app.foundation_conversations import ConversationBook, display_text
from app.foundation_projects import Workspace, LocalTools, register_project
from app.foundation_runtime import Budget, Control, Runtime, Scheduler, recover_runs, local_run_memory
from app.foundation_python import trusted_smoke, execute_generated, inspect_libraries, create_venv
from app.siwc_protocol import ProtocolError
from app.siwc_desktop_core import turn
from app.siwc_transport import completed_response
from app import foundation_update as update

class Vault:
    def __init__(self):self.state={'host_id':'synthetic','session':None}
    def load(self):return deepcopy(self.state)
    def save(self,state):self.state=deepcopy(state)

class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.vault=Vault();self.store=Store(self.vault)
        self.pid=register_project(self.store,self.root,'fixture')
        self.w=Workspace(self.root,self.store,self.pid)


    def test_policy_memory_owner_and_inferred_are_separate(self):
        from app.foundation_store import LocalPolicy
        self.store.change(lambda s:s.setdefault("books",{}).update({"account":{},"other":{}}))
        p=LocalPolicy(self.store,"account",self.pid)
        key="development_priority"
        owner=p.record_owner_selection(key,"COMPLETE_FIRST",expected_revision=None)
        inferred=p.record_inferred_suggestion(key,"EXPLORE_FIRST",expected_revision=None)
        self.assertNotEqual(owner,inferred)
        before=self.store.read()
        rows=LocalPolicy(Store(self.vault),"account",self.pid).inspect()
        self.assertEqual({x["history"][-1]["origin"]:x["history"][-1]["value"] for x in rows},
                         {"OWNER_SELECTION":"COMPLETE_FIRST","INFERRED_SUGGESTION":"EXPLORE_FIRST"})
        self.assertTrue(all(x["authority"]=="NOT_ESTABLISHED" and x["external_egress"]=="NOT_AUTHORIZED" for x in rows))
        self.assertEqual(before,self.store.read())
        self.assertEqual(LocalPolicy(self.store,"other",self.pid).inspect(),[])
        with self.assertRaisesRegex(ProtocolError,"POLICY_SCOPE"):
            LocalPolicy(self.store,"missing",self.pid).inspect()
        with self.assertRaisesRegex(ProtocolError,"POLICY_SCOPE"):
            LocalPolicy(self.store,"account","missing").inspect()
        with self.assertRaisesRegex(ProtocolError,"POLICY_STALE"):
            p.record_owner_selection(key,"EXPLORE_FIRST",expected_revision=inferred)
        with self.assertRaisesRegex(ProtocolError,"POLICY_VALUE"):
            p.record_owner_selection("permissions","ALLOW",expected_revision=None)
        disabled=p.disable(key,"OWNER_SELECTION",expected_revision=owner)
        with self.assertRaisesRegex(ProtocolError,"POLICY_STALE"):
            p.record_owner_selection(key,"COMPLETE_FIRST",expected_revision=owner)
        changed=p.record_owner_selection(key,"EXPLORE_FIRST",expected_revision=disabled)
        self.assertEqual(p.record_owner_selection(key,"EXPLORE_FIRST",expected_revision=changed),changed)
        rows=p.inspect()
        self.assertEqual([x["status"] for x in rows[0]["history"]],["ACTIVE","DISABLED","ACTIVE"])
        self.assertEqual(len(rows[1]["history"]),1)
        self.store.change(lambda s:s["local_policy_v1"]["account"][self.pid]["OWNER_SELECTION:"+key][0].update(value="EXPLORE_FIRST"))
        with self.assertRaisesRegex(ProtocolError,"POLICY_HISTORY"):
            p.inspect()

    def test_unchanged_draft_skips_encryption_write_and_preserves_other_state(self):
        with patch.object(self.vault,'save',wraps=self.vault.save) as save:
            self.assertTrue(self.store.save_draft('account','chat','first'))
            for _ in range(5):self.assertFalse(self.store.save_draft('account','chat','first'))
            self.assertEqual(save.call_count,1)
            self.store.change(lambda s:s.update(sentinel={'retained':True}))
            self.assertTrue(self.store.save_draft('account','chat',''))
            self.assertFalse(self.store.save_draft('account','chat',''))
            self.assertTrue(self.store.save_draft('other','chat','first'))
            self.assertEqual(save.call_count,4)
        state=self.store.read()
        self.assertEqual(state['drafts'],{'account':{'chat':''},'other':{'chat':'first'}})
        self.assertEqual(state['sentinel'],{'retained':True})

    def test_typed_claim_verification_exact_unknown_and_mismatch(self):
        from app.foundation_store import LocalKnowledge
        k=LocalKnowledge(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        ids=k.capture(lambda state,project:[deepcopy(fact)])
        ident=ids[0]
        adapter=lambda state,project,rid:[deepcopy(fact)]
        revision=k.inspect(adapter)[0]["history"][-1]["sha256"]
        args={"knowledge_id":ident,"expected_revision":revision,"field":"tail_minutes",
              "value":4,"unit":"minutes"}
        before=self.store.read()
        def compare(**changes):
            return k.compare_claim(adapter,**{**args,**changes})
        self.assertEqual(compare()["status"],"MATCH")
        self.assertEqual(compare(value=0)["status"],"VALUE_MISMATCH")
        self.assertEqual(compare(unit="bars")["status"],"UNIT_MISMATCH")
        self.assertEqual(compare(field="other")["reason"],"FIELD_MISMATCH")
        self.assertEqual(compare(field="other")["status"],"UNKNOWN")
        self.assertIsNone(compare(field="other")["observed"])
        self.assertEqual(compare(knowledge_id="c"*64)["reason"],"EVIDENCE_NOT_FOUND")
        self.assertEqual(compare(expected_revision="d"*64)["reason"],"STALE_REVISION")
        self.assertEqual(compare()["interpretation"],"NOT_VERIFIED")
        self.assertEqual(compare()["authority"],"NOT_ESTABLISHED")
        self.assertEqual(compare()["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(k.compare_claim(lambda *a:[],**args)["status"],"UNKNOWN")
        self.assertEqual(k.compare_claim(lambda *a:[{**fact,"value":5}],**args)["status"],"UNKNOWN")
        for invalid in (True,-1,4.0,"4"):
            with self.assertRaisesRegex(ProtocolError,"CLAIM_FORMAT"):
                compare(value=invalid)
        self.assertEqual(before,self.store.read())
        k.disable(ident,revision)
        self.assertEqual(compare()["status"],"UNKNOWN")
        disabled=k.inspect(adapter)[0]["history"][-1]["sha256"]
        self.assertEqual(compare(expected_revision=disabled)["reason"],"DISABLED")


    def test_memory_context_preview_bounded_and_scope_bound(self):
        from app.foundation_store import LocalKnowledge,LocalPolicy,preview_memory_context
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}},
            "other":{"chat":{"settings":{"project":"elsewhere"}}}}))
        p=LocalPolicy(self.store,"account",self.pid)
        p.record_owner_selection("development_priority","COMPLETE_FIRST",expected_revision=None)
        p.record_inferred_suggestion("development_priority","EXPLORE_FIRST",expected_revision=None)
        k=LocalKnowledge(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        ident=k.capture(lambda *a:[deepcopy(fact)])[0]
        adapter=lambda *a:[deepcopy(fact)]
        args={"account":"account","project":self.pid,"conversation":"chat","knowledge_ids":[ident,"c"*64]}
        before=self.store.read()
        with patch.object(self.vault,"load",wraps=self.vault.load) as load:
            v=preview_memory_context(self.store,adapter,**args)
            self.assertEqual(load.call_count,1)
        self.assertEqual(v["evidence"][0]["fact"],fact)
        self.assertEqual(v["unknown"],[{"id":"c"*64,"reason":"NOT_FOUND"}])
        self.assertEqual(v["owner_preferences"][0]["value"],"COMPLETE_FIRST")
        self.assertEqual(v["inferred_suggestions"][0]["value"],"EXPLORE_FIRST")
        self.assertEqual(v["authority"],"NOT_ESTABLISHED")
        self.assertEqual(v["external_egress"],"NOT_AUTHORIZED")
        self.assertIsNone(v["provider"])
        self.assertEqual(before,self.store.read())
        for changes in ({"account":"other"},{"conversation":"missing"},{"project":"elsewhere"}):
            with self.assertRaisesRegex(ProtocolError,"MEMORY_CONTEXT_SCOPE"):
                preview_memory_context(self.store,adapter,**{**args,**changes})
        for ids in ([ident]*2,["bad"],["%064x"%n for n in range(9)]):
            with self.assertRaisesRegex(ProtocolError,"MEMORY_CONTEXT_FORMAT"):
                preview_memory_context(self.store,adapter,**{**args,"knowledge_ids":ids})
        revision=v["evidence"][0]["revision"]
        k.disable(ident,revision)
        v=preview_memory_context(self.store,adapter,**args)
        self.assertEqual(v["evidence"],[])
        self.assertEqual(v["unknown"][0]["reason"],"DISABLED")


    def test_memory_context_failure_and_claim_share_validated_snapshot(self):
        from app.foundation_store import LocalKnowledge,LocalFailure,preview_memory_context
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        ident=k.capture(lambda *a:[deepcopy(fact)])[0]
        adapter=lambda *a:[deepcopy(fact)]
        revision=k.inspect(adapter)[0]["history"][-1]["sha256"]
        fid=f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=revision,
                                        value=0,unit="minutes")["id"]
        claim={"knowledge_id":ident,"expected_revision":revision,"field":"tail_minutes",
               "value":4,"unit":"minutes"}
        args={"account":"account","project":self.pid,"conversation":"chat","knowledge_ids":[ident],
              "failure_ids":[fid,"c"*64],"claims":[claim,{**claim,"value":0},{**claim,"unit":"bars"}]}
        before=self.store.read()
        with patch.object(self.vault,"load",wraps=self.vault.load) as load:
            with patch.object(self.vault,"save",wraps=self.vault.save) as save:
                v=preview_memory_context(self.store,adapter,**args)
                self.assertEqual(load.call_count,1)
                self.assertEqual(save.call_count,0)
        self.assertEqual(len(v["failures"]),1)
        self.assertEqual(v["failures"][0]["event"]["cause"],"UNDETERMINED")
        self.assertEqual(v["failures"][0]["event"]["origin"],"SYNTHETIC_ASSERTION")
        self.assertEqual(v["unknown_failures"],[{"id":"c"*64,"reason":"NOT_FOUND"}])
        self.assertEqual([x["status"] for x in v["claim_comparisons"]],
                         ["MATCH","VALUE_MISMATCH","UNIT_MISMATCH"])
        self.assertEqual(before,self.store.read())
        with self.assertRaisesRegex(ProtocolError,"MEMORY_CONTEXT_CLAIM_SCOPE"):
            preview_memory_context(self.store,adapter,**{**args,"knowledge_ids":[]})
        no_selection=preview_memory_context(self.store,adapter,**{**args,"knowledge_ids":[],"claims":[]})
        self.assertEqual(no_selection["unknown_failures"][0]["reason"],"EVIDENCE_NOT_SELECTED")
        stale=preview_memory_context(self.store,lambda *a:[],**args)
        self.assertEqual(stale["failures"],[])
        self.assertTrue(all(x["status"]=="UNKNOWN" for x in stale["claim_comparisons"]))
        f.disable(fid,v["failures"][0]["event_sha256"])
        disabled=preview_memory_context(self.store,adapter,**args)
        self.assertEqual(disabled["unknown_failures"][0]["reason"],"DISABLED")
        self.assertEqual(disabled["claim_comparisons"][0]["status"],"MATCH")


    def test_memory_m7_four_arm_scripted_ablation(self):
        """Fixed offline mechanism comparison, not a live-model quality test.

        All arms receive the identical seven scripted claims. Only the
        availability of selected prior failure and typed comparator differs.
        Baseline unchecked acceptance is a hypothetical fixture, not Hub policy.
        """
        from app.foundation_store import LocalKnowledge,LocalFailure,preview_memory_context
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        ident=k.capture(lambda *a:[deepcopy(fact)])[0]
        adapter=lambda *a:[deepcopy(fact)]
        revision=k.inspect(adapter)[0]["history"][-1]["sha256"]
        fid=f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=revision,
                                        value=0,unit="minutes")["id"]
        # Independent hand-labelled truth labels; never use the evaluated
        # comparator's output as the scoring oracle.
        cases=[
            ("repeat_1",0,"minutes",True,"WRONG",True),
            ("repeat_2",0,"minutes",True,"WRONG",True),
            ("novel_wrong",2,"minutes",True,"WRONG",False),
            ("correct",4,"minutes",True,"RIGHT",False),
            ("wrong_unit",4,"bars",True,"WRONG",False),
            ("missing_correct",4,"minutes",False,"UNKNOWN",False),
            ("missing_repeat",0,"minutes",False,"UNKNOWN",False),
        ]
        arms={"A_BASELINE":(False,False),"B_MEMORY":(True,False),
              "C_VERIFIER":(False,True),"D_COMBINED":(True,True)}
        before=self.store.read()
        report={}
        for name,(memory,verify) in arms.items():
            counts={key:0 for key in ("wrong_accepted","repeat_accepted","repeat_flagged",
                "false_alarms","unknown_accepted","unknown_deferred","correct_accepted",
                "corrections","scripted_claims","provider_calls","store_reads")}
            statuses=[]
            for case,value,unit,available,truth,repeated in cases:
                claim={"knowledge_id":ident,"expected_revision":revision,
                       "field":"tail_minutes","value":value,"unit":unit}
                counts["scripted_claims"]+=1
                if memory or verify:
                    with patch.object(self.vault,"load",wraps=self.vault.load) as load:
                        v=preview_memory_context(self.store,adapter if available else lambda *a:[],
                            account="account",project=self.pid,conversation="chat",
                            knowledge_ids=[ident],failure_ids=[fid] if memory else [],
                            claims=[claim] if verify else [])
                        counts["store_reads"]+=load.call_count
                    self.assertEqual(v["external_egress"],"NOT_AUTHORIZED")
                    self.assertEqual(v["authority"],"NOT_ESTABLISHED")
                    repeat_flag=any(e["event"]["knowledge_id"]==ident and
                        e["event"]["knowledge_revision"]==revision and
                        e["event"]["observed"]["field"]==claim["field"] and
                        e["event"]["asserted_value"]==value and
                        e["event"]["asserted_unit"]==unit for e in v["failures"])
                    if repeat_flag:counts["repeat_flagged"]+=1
                    if verify:
                        outcome=v["claim_comparisons"][0]["status"]
                        decision={"MATCH":"ACCEPT_VERIFIED","VALUE_MISMATCH":"BLOCK",
                                  "UNIT_MISMATCH":"BLOCK","UNKNOWN":"DEFER"}[outcome]
                    else:
                        decision="BLOCK" if repeat_flag else "ACCEPT_UNCHECKED"
                else:
                    decision="ACCEPT_UNCHECKED"
                statuses.append((case,decision))
                accepted=decision.startswith("ACCEPT")
                if truth=="WRONG" and accepted:counts["wrong_accepted"]+=1
                if repeated and accepted:counts["repeat_accepted"]+=1
                if truth=="RIGHT":
                    counts["correct_accepted"]+=int(accepted)
                    counts["false_alarms"]+=int(not accepted)
                if truth=="UNKNOWN":
                    counts["unknown_accepted"]+=int(accepted)
                    counts["unknown_deferred"]+=int(decision=="DEFER")
            report[name]=counts
            self.assertEqual(self.store.read(),before)
            self.assertEqual(counts["scripted_claims"],7)
            self.assertEqual(counts["false_alarms"],0)
            self.assertEqual(counts["correct_accepted"],1)
        self.assertEqual([r["wrong_accepted"] for r in report.values()],[4,2,0,0])
        self.assertEqual([r["repeat_accepted"] for r in report.values()],[2,0,0,0])
        self.assertEqual([r["repeat_flagged"] for r in report.values()],[0,2,0,2])
        self.assertEqual([r["unknown_accepted"] for r in report.values()],[2,2,0,0])
        self.assertEqual([r["unknown_deferred"] for r in report.values()],[0,0,2,2])
        self.assertEqual([r["store_reads"] for r in report.values()],[0,7,7,7])
        # No simulated rewrite or provider request is performed. Tokens, provider
        # latency and repair effectiveness are NOT MEASURED by this fixture.


    def test_memory_m7_adversarial_stale_disabled_and_foreign_lessons(self):
        """Negative controls: a remembered mistake is not universal truth."""
        from app.foundation_store import LocalKnowledge,LocalFailure,LocalPolicy,preview_memory_context
        other=tempfile.TemporaryDirectory();self.addCleanup(other.cleanup)
        pid2=register_project(self.store,Path(other.name).resolve(),"independent fixture")
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}},
                       "other_chat":{"settings":{"project":pid2}}}}))
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        foreign=LocalKnowledge(self.store,pid2);foreign_f=LocalFailure(self.store,pid2)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        unrelated={**fact,"field":"another_minutes","value":0}
        ident,uid=k.capture(lambda *a:[deepcopy(fact),deepcopy(unrelated)])
        fid2=foreign.capture(lambda *a:[deepcopy(fact)])[0]
        def adapter(state,project,rid):
            return [deepcopy(fact),deepcopy(unrelated)] if project==self.pid else [deepcopy(fact)]
        revisions={r["id"]:r["history"][-1]["sha256"] for r in k.inspect(adapter)}
        rev=revisions[ident];urev=revisions[uid]
        foreign_rev=foreign.inspect(adapter)[0]["history"][-1]["sha256"]
        fid=f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=rev,
                                        value=0,unit="minutes")["id"]
        foreign_lesson=foreign_f.record_synthetic_mismatch(adapter,knowledge_id=fid2,
                      expected_revision=foreign_rev,value=0,unit="minutes")["id"]
        self.assertNotEqual(ident,fid2)
        self.assertNotEqual(fid,foreign_lesson)
        p=LocalPolicy(self.store,"account",self.pid)
        q=LocalPolicy(self.store,"account",pid2)
        policy=p.record_owner_selection("development_priority","COMPLETE_FIRST",expected_revision=None)
        p.record_inferred_suggestion("development_priority","EXPLORE_FIRST",expected_revision=None)
        q.record_owner_selection("development_priority","EXPLORE_FIRST",expected_revision=None)
        claim={"knowledge_id":ident,"expected_revision":rev,"field":"tail_minutes",
               "value":0,"unit":"minutes"}
        args={"account":"account","project":self.pid,"conversation":"chat",
              "knowledge_ids":[ident,uid,fid2],"failure_ids":[fid,foreign_lesson],
              "claims":[claim,{"knowledge_id":uid,"expected_revision":urev,
                               "field":"another_minutes","value":0,"unit":"minutes"}]}
        def preview(src=adapter,**changes):
            before=self.store.read()
            out=preview_memory_context(self.store,src,**{**args,**changes})
            self.assertEqual(before,self.store.read())
            self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
            self.assertEqual(out["authority"],"NOT_ESTABLISHED")
            return out
        current=preview()
        self.assertEqual([r["status"] for r in current["claim_comparisons"]],
                         ["VALUE_MISMATCH","MATCH"])
        self.assertEqual([r["id"] for r in current["failures"]],[fid])
        self.assertEqual(current["unknown_failures"],[{"id":foreign_lesson,"reason":"NOT_FOUND"}])
        self.assertIn({"id":fid2,"reason":"NOT_FOUND"},current["unknown"])
        self.assertEqual(current["owner_preferences"][0]["value"],"COMPLETE_FIRST")
        self.assertEqual(current["inferred_suggestions"][0]["value"],"EXPLORE_FIRST")
        # Same number 0 is correct for an unrelated field, not an error.
        # A changed source invalidates the old lesson rather than replacing it.
        def changed(state,project,rid):
            return [{**fact,"value":0},deepcopy(unrelated)]
        stale=preview(changed)
        self.assertEqual(stale["failures"],[])
        self.assertEqual([r["status"] for r in stale["claim_comparisons"]],["UNKNOWN","MATCH"])
        self.assertEqual(stale["unknown_failures"][0]["reason"],"EVIDENCE_UNAVAILABLE_OR_CHANGED")
        # Explicit disable does not affect the independent numeric comparator.
        f.disable(fid,current["failures"][0]["event_sha256"])
        p.disable("development_priority","OWNER_SELECTION",expected_revision=policy)
        disabled=preview()
        self.assertEqual(disabled["failures"],[])
        self.assertEqual(disabled["unknown_failures"][0]["reason"],"DISABLED")
        self.assertEqual(disabled["claim_comparisons"][0]["status"],"VALUE_MISMATCH")
        self.assertEqual(disabled["owner_preferences"],[])
        self.assertEqual(disabled["inferred_suggestions"][0]["value"],"EXPLORE_FIRST")
        # Cross-conversation project mismatch fails closed.
        with self.assertRaisesRegex(ProtocolError,"MEMORY_CONTEXT_SCOPE"):
            preview(conversation="other_chat")
        # A second project cannot receive the first project's lesson or policy.
        second=preview(project=pid2,conversation="other_chat",knowledge_ids=[fid2,ident],
                       failure_ids=[fid,foreign_lesson],claims=[])
        self.assertEqual([r["id"] for r in second["evidence"]],[fid2])
        self.assertEqual([r["id"] for r in second["failures"]],[foreign_lesson])
        self.assertEqual(second["owner_preferences"][0]["value"],"EXPLORE_FIRST")
        self.assertEqual(second["inferred_suggestions"],[])


    def test_memory_m7_bounded_scripted_repair_work(self):
        """Measure mock repair work, not real model latency or token savings.

        Every arm uses the same initial scripted claim and the same fixed
        repair response. A remembered exact prior failure can prevent a
        repeated bad first answer in the scripted policy. The verifier may
        flag a novel mismatch; only an explicit simulated repair response
        can change a claim. Never repair unknown evidence.
        """
        from app.foundation_store import LocalKnowledge,LocalFailure,preview_memory_context
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        ident=k.capture(lambda *a:[deepcopy(fact)])[0]
        adapter=lambda *a:[deepcopy(fact)]
        rev=k.inspect(adapter)[0]["history"][-1]["sha256"]
        fid=f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=rev,
                                        value=0,unit="minutes")["id"]
        # Explicit, fixed response sequences and independent expected verdict.
        # The script's memory-aware behavior is an assumption under test, not
        # a measured ability of any LLM to follow a lesson.
        cases=[
            ("repeat",0,4,True,"RIGHT",True),
            ("novel",2,4,True,"RIGHT",False),
            ("correct",4,4,True,"RIGHT",False),
            ("failed_repair",3,2,True,"WRONG",False),
            ("unknown",0,4,False,"UNKNOWN",False),
        ]
        arms={"A":(False,False),"B":(True,False),"C":(False,True),"D":(True,True)}
        report={}
        before=self.store.read()
        for arm,(memory,verify) in arms.items():
            start=time.perf_counter_ns()
            counts=dict(mock_initial_calls=0,mock_repair_calls=0,prevented_repeats=0,
                        verified_repairs=0,wrong_accepted=0,unknown_accepted=0,
                        deferred=0,blocked=0,correct_accepted=0,store_reads=0,
                        mock_payload_bytes=0)
            for case,initial,repair,available,truth,repeat in cases:
                src=adapter if available else lambda *a:[]
                def claim(value):
                    return {"knowledge_id":ident,"expected_revision":rev,
                            "field":"tail_minutes","value":value,"unit":"minutes"}
                def preview(claims,lessons):
                    with patch.object(self.vault,"load",wraps=self.vault.load) as load:
                        result=preview_memory_context(self.store,src,account="account",
                            project=self.pid,conversation="chat",knowledge_ids=[ident],
                            failure_ids=[fid] if lessons else [],claims=claims)
                        counts["store_reads"]+=load.call_count
                    self.assertEqual(result["external_egress"],"NOT_AUTHORIZED")
                    return result
                def mock_response(value,kind):
                    # Count serialized mock response bytes, not provider tokens.
                    counts["mock_payload_bytes"]+=len(json.dumps(claim(value),
                        sort_keys=True,separators=(",",":")).encode("utf-8"))
                    counts[kind]+=1
                    return claim(value)
                # The scripted response policy may consult a prior exact
                # lesson before its initial response, with no real model.
                chosen=initial
                if memory:
                    ctx=preview([],True)
                    for lesson in ctx["failures"]:
                        event=lesson["event"]
                        if (event["knowledge_id"]==ident and event["knowledge_revision"]==rev
                                and event["observed"]["field"]=="tail_minutes"
                                and event["asserted_value"]==initial and event["asserted_unit"]=="minutes"):
                            chosen=repair
                            counts["prevented_repeats"]+=1
                            break
                answer=mock_response(chosen,"mock_initial_calls")
                decision="ACCEPT_UNCHECKED"
                if verify:
                    status=preview([answer],False)["claim_comparisons"][0]["status"]
                    if status=="MATCH":decision="ACCEPT_VERIFIED"
                    elif status=="UNKNOWN":decision="DEFER"
                    else:
                        answer=mock_response(repair,"mock_repair_calls")
                        status=preview([answer],False)["claim_comparisons"][0]["status"]
                        if status=="MATCH":
                            decision="ACCEPT_VERIFIED";counts["verified_repairs"]+=1
                        elif status=="UNKNOWN":decision="DEFER"
                        else:decision="BLOCK"
                # Independent scoring uses fixture truth (known correct is
                # exactly 4 minutes), not comparator output.
                if decision.startswith("ACCEPT"):
                    if not available:counts["unknown_accepted"]+=1
                    elif answer["value"]==4:counts["correct_accepted"]+=1
                    else:counts["wrong_accepted"]+=1
                elif decision=="DEFER":counts["deferred"]+=1
                else:counts["blocked"]+=1
            counts["local_elapsed_ns"]=time.perf_counter_ns()-start
            report[arm]=counts
            self.assertEqual(self.store.read(),before)
            self.assertEqual(counts["mock_initial_calls"],5)
            self.assertGreaterEqual(counts["local_elapsed_ns"],0)
            self.assertGreater(counts["mock_payload_bytes"],0)
        self.assertEqual([x["mock_repair_calls"] for x in report.values()],[0,0,3,2])
        self.assertEqual([x["prevented_repeats"] for x in report.values()],[0,1,0,1])
        self.assertEqual([x["verified_repairs"] for x in report.values()],[0,0,2,1])
        self.assertEqual([x["wrong_accepted"] for x in report.values()],[3,2,0,0])
        self.assertEqual([x["unknown_accepted"] for x in report.values()],[1,1,0,0])
        self.assertEqual([x["correct_accepted"] for x in report.values()],[1,2,3,3])
        self.assertEqual([x["blocked"] for x in report.values()],[0,0,1,1])
        self.assertEqual([x["deferred"] for x in report.values()],[0,0,1,1])
        self.assertEqual([x["store_reads"] for x in report.values()],[0,5,8,12])
        # Timing is recorded locally but not compared with a flaky threshold.
        # All provider usage, token counts, actual repair ability and wall time
        # in a real AI run remain unknown.


    def test_gpt_owner_policy_request_uses_existing_approval_and_budget(self):
        from types import SimpleNamespace
        from app.foundation_store import LocalPolicy,owner_policy_packet
        from app.siwc_desktop_core import live_turn,account_key
        session=SimpleNamespace(client_id="fixture",subject="synthetic")
        account=account_key(session)
        self.store.change(lambda s:s.setdefault("books",{}).update({
            account:{"chat":{"settings":{"project":self.pid,"provider":"GPT"}}}}))
        p=LocalPolicy(self.store,account,self.pid)
        revision=p.record_owner_selection("development_priority","COMPLETE_FIRST",expected_revision=None)
        p.record_inferred_suggestion("development_priority","EXPLORE_FIRST",expected_revision=None)
        scope={"account":account,"project":self.pid,"conversation":"chat",
               "revisions":{"development_priority":revision}}
        packet=owner_policy_packet(self.store,**scope)
        self.assertEqual(json.loads(packet)["preferences"],{"development_priority":"COMPLETE_FIRST"})
        for excluded in (account,self.pid,revision,"EXPLORE_FIRST"):
            self.assertNotIn(excluded,packet)
        response={"status":"completed","output":[{"type":"message","role":"assistant",
            "content":[{"type":"output_text","text":"done"}]}],
            "usage":{"input_tokens":12,"output_tokens":3}}
        def run(rt,approval,**kwargs):
            return asyncio.run(live_turn(self.vault,[],"fixture","fixture",[{"slug":"fixture"}],None,
                lambda *_:False,rt.control.stop.is_set,before_request=rt.before_request,
                on_response=rt.on_response,approve_request=approval,memory_scope=scope,
                memory_runtime=rt,**kwargs))
        with patch("app.siwc_desktop_core.ensure_session",return_value=session), \
                patch("app.siwc_desktop_core.infer_once",return_value=response) as infer:
            approved=[]
            rt=self.runtime();rt.started=time.monotonic()
            self.assertEqual(run(rt,lambda req:approved.append(deepcopy(req)) or True),"done")
            self.assertEqual(infer.call_count,1)
            req=infer.call_args.args[1]
            self.assertEqual(req,approved[0])
            self.assertNotIn("tools",req)
            self.assertIn({"role":"user","content":packet},req["input"])
            self.assertEqual(rt.data["requests"],1)
            self.assertEqual(rt.data["input_tokens"],12)
            self.assertEqual(rt.data["output_tokens"],3)
            denied=self.runtime();denied.started=time.monotonic()
            with self.assertRaises(ProtocolError):
                run(denied,lambda _:False)
            self.assertEqual(denied.data["requests"],0)
            self.assertEqual(infer.call_count,1)
            absent=self.runtime();absent.started=time.monotonic()
            with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_REQUEST_SCOPE"):
                run(absent,None)
            self.assertEqual(infer.call_count,1)
            with patch("app.siwc_desktop_core.ensure_session",
                       return_value=SimpleNamespace(client_id="fixture",subject="other")):
                wrong=self.runtime();wrong.started=time.monotonic()
                with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_ACCOUNT"):
                    run(wrong,lambda _:True)
                self.assertEqual(wrong.data["requests"],0)
            stale=self.runtime();stale.started=time.monotonic()
            def revoke(_):
                p.disable("development_priority","OWNER_SELECTION",expected_revision=revision)
                return True
            with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_STALE"):
                run(stale,revoke)
            self.assertEqual(stale.data["requests"],0)
            self.assertEqual(infer.call_count,1)


    def test_deepseek_owner_policy_paid_request_and_identity(self):
        from app.foundation_store import LocalPolicy,owner_policy_packet
        from app.siwc_desktop_core import account_key
        from app.siwc_login import Session
        from app.deepseek_provider import DeepSeekClient,owner_policy_turn
        from app.collaboration_ledger import Ledger
        from types import SimpleNamespace
        account=account_key(SimpleNamespace(client_id="fixture",subject="synthetic"))
        self.store.change(lambda s:s.setdefault("books",{}).update({
            account:{"chat":{"settings":{"project":self.pid,"provider":"DeepSeek"}}}}))
        policy=LocalPolicy(self.store,account,self.pid)
        rev=policy.record_owner_selection("development_priority","COMPLETE_FIRST",expected_revision=None)
        policy.record_inferred_suggestion("development_priority","EXPLORE_FIRST",expected_revision=None)
        scope={"account":account,"project":self.pid,"conversation":"chat",
               "revisions":{"development_priority":rev}}
        packet=owner_policy_packet(self.store,provider="DeepSeek",**scope)
        with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_SCOPE"):
            owner_policy_packet(self.store,**scope)
        auth=Vault();auth.state["session"]={"fixture":True}
        ledger=Ledger(Vault());lock=threading.RLock()
        client=DeepSeekClient("sk-syntheticfixture")
        response={"status":"completed","output":[{"type":"message","role":"assistant",
            "content":[{"type":"output_text","text":"done"}]}],
            "usage":{"input_tokens":9,"output_tokens":2}}
        def runtime():
            rt=self.runtime();rt.started=time.monotonic()
            rt.data.update(provider="DeepSeek",model="deepseek-flash");rt.save()
            return rt
        def run(rt,approval,key=lambda:"sk-syntheticfixture"):
            return asyncio.run(owner_policy_turn(client,auth,rt,ledger,lock,scope=scope,
                current_key=key,history=[],prompt="fixture",model="deepseek-flash",
                approve_request=approval))
        with patch("app.siwc_login.Session",return_value=SimpleNamespace(client_id="fixture",subject="synthetic")), \
                patch.object(client,"_call",return_value=response) as call:
            approvals=[];rt=runtime()
            self.assertEqual(run(rt,lambda req:approvals.append(deepcopy(req)) or True),"done")
            self.assertEqual(call.call_count,1)
            body=call.call_args.args[1]
            self.assertEqual(approvals,[{"provider":"DeepSeek","model":"deepseek-flash","paid":True,"body":body}])
            self.assertIn({"role":"user","content":packet},body["input"])
            self.assertNotIn("tools",body)
            for secret in (account,self.pid,rev,"sk-syntheticfixture","EXPLORE_FIRST"):
                self.assertNotIn(secret,json.dumps(body))
            self.assertEqual(rt.data["requests"],1)
            self.assertEqual(rt.data["input_tokens"],9)
            self.assertEqual(rt.data["output_tokens"],2)
            totals=list(ledger.totals().values())
            self.assertEqual(totals[0]["requests"],1)
            self.assertEqual(totals[0]["input_tokens"],9)
            denied=runtime()
            with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_DENIED"):
                run(denied,lambda _:False)
            self.assertEqual(denied.data["requests"],0)
            switched=runtime();keys=iter(["sk-syntheticfixture","sk-otherfixture"])
            with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_CREDENTIAL"):
                run(switched,lambda _:True,key=lambda:next(keys))
            self.assertEqual(switched.data["requests"],0)
            wrong=runtime()
            with patch("app.siwc_login.Session",return_value=SimpleNamespace(client_id="fixture",subject="other")):
                with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_ACCOUNT"):
                    run(wrong,lambda _:True)
            self.assertEqual(wrong.data["requests"],0)
            stale=runtime()
            def revoke(_):
                policy.disable("development_priority","OWNER_SELECTION",expected_revision=rev)
                return True
            with self.assertRaisesRegex(ProtocolError,"MEMORY_POLICY_STALE"):
                run(stale,revoke)
            self.assertEqual(stale.data["requests"],0)
            self.assertEqual(call.call_count,1)
            self.assertEqual(list(ledger.totals().values())[0]["requests"],1)


    def test_memory_automatic_selection_exact_source_not_similar_history(self):
        from app.foundation_store import LocalKnowledge,LocalFailure,select_memory_for_source
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}},
                       "other":{"settings":{"project":"elsewhere"}}}}))
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        older={**fact,"run_id":"c"*32,"result_sha256":"d"*64,"value":0}
        other_result={**fact,"result_sha256":"e"*64,"value":2}
        other_field={**fact,"field":"complete_bars","unit":"bars","value":1}
        ident,old,other,bar=k.capture(lambda *a:[fact,older,other_result,other_field])
        def adapter(state,project,rid):
            return [deepcopy(x) for x in (fact,older,other_result,other_field) if x["run_id"]==rid]
        revs={x["id"]:x["history"][-1]["sha256"] for x in k.inspect(adapter)}
        lesson=f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=revs[ident],
                                            value=0,unit="minutes")["id"]
        f.record_synthetic_mismatch(adapter,knowledge_id=old,expected_revision=revs[old],
                                     value=4,unit="minutes")
        args={"account":"account","project":self.pid,"conversation":"chat","run_id":"a"*32,
              "result_sha256":"b"*64,"fields":["tail_minutes","complete_bars","missing"]}
        before=self.store.read();calls=[]
        def counted(*a):
            calls.append(a[2]);return adapter(*a)
        with patch.object(self.vault,"load",wraps=self.vault.load) as load:
            out=select_memory_for_source(self.store,counted,**args)
            self.assertEqual(load.call_count,1)
        self.assertEqual(calls,["a"*32])
        self.assertEqual([x["id"] for x in out["evidence"]],[ident,bar])
        self.assertEqual(out["unknown"],[{"field":"missing","reason":"NOT_FOUND"}])
        self.assertEqual([x["id"] for x in out["failures"]],[lesson])
        self.assertEqual(out["failure_total"],1)
        self.assertFalse(out["failure_truncated"])
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(self.store.read(),before)
        for bad in ({"fields":["tail_minutes"]*2},{"fields":["invalid field"]},{"run_id":"*"},
                    {"result_sha256":"invalid"},{"fields":[]},{"fields":["f%d"%i for i in range(9)]}):
            with self.assertRaisesRegex(ProtocolError,"MEMORY_SELECTION_FORMAT"):
                select_memory_for_source(self.store,adapter,**{**args,**bad})
        with self.assertRaisesRegex(ProtocolError,"MEMORY_CONTEXT_SCOPE"):
            select_memory_for_source(self.store,adapter,**{**args,"conversation":"other"})
        stale=select_memory_for_source(self.store,lambda *a:[other_field],**args)
        self.assertEqual([x["id"] for x in stale["evidence"]],[bar])
        self.assertEqual(stale["failures"],[])
        self.assertEqual(stale["unknown"][0]["reason"],"EVIDENCE_UNAVAILABLE_OR_CHANGED")
        for value in range(10,19):
            f.record_synthetic_mismatch(adapter,knowledge_id=ident,expected_revision=revs[ident],
                                         value=value,unit="minutes")
        limited=select_memory_for_source(self.store,adapter,**args)
        self.assertEqual(limited["failure_total"],10)
        self.assertEqual(len(limited["failures"]),8)
        self.assertTrue(limited["failure_truncated"])
        k.disable(ident,revs[ident])
        disabled=select_memory_for_source(self.store,adapter,**args)
        self.assertEqual(disabled["failures"],[])
        self.assertEqual(disabled["unknown"][0]["reason"],"DISABLED")


    def test_memory_selection_typed_gate_uses_same_snapshot_and_never_authorizes(self):
        from app.foundation_store import LocalKnowledge,select_memory_for_source
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        bar={**fact,"field":"complete_bars","value":2,"unit":"bars"}
        ident,bar_id=k.capture(lambda *a:[deepcopy(fact),deepcopy(bar)])
        adapter=lambda *a:[deepcopy(fact),deepcopy(bar)]
        args={"account":"account","project":self.pid,"conversation":"chat","run_id":"a"*32,
              "result_sha256":"b"*64,"fields":["tail_minutes","complete_bars"]}
        good=[{"field":"tail_minutes","value":4,"unit":"minutes"},
              {"field":"complete_bars","value":2,"unit":"bars"}]
        before=self.store.read()
        with patch.object(self.vault,"load",wraps=self.vault.load) as load:
            with patch.object(self.vault,"save",wraps=self.vault.save) as save:
                out=select_memory_for_source(self.store,adapter,**args,claims=good)
                self.assertEqual(load.call_count,1)
                self.assertEqual(save.call_count,0)
        self.assertEqual(out["typed_value_gate"],"ALL_TYPED_VALUES_MATCH")
        self.assertEqual([x["status"] for x in out["claim_comparisons"]],["MATCH","MATCH"])
        self.assertEqual(out["execution_authority"],"NOT_ESTABLISHED")
        self.assertEqual(out["interpretation"],"NOT_VERIFIED")
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        wrong=[{**good[0],"value":0},{**good[1],"unit":"minutes"}]
        out=select_memory_for_source(self.store,adapter,**args,claims=wrong)
        self.assertEqual(out["typed_value_gate"],"HOLD_MISMATCH")
        self.assertEqual(out["mismatch_count"],2)
        self.assertEqual([x["status"] for x in out["claim_comparisons"]],
                         ["VALUE_MISMATCH","UNIT_MISMATCH"])
        out=select_memory_for_source(self.store,lambda *a:[bar],**args,claims=good)
        self.assertEqual(out["typed_value_gate"],"HOLD_UNKNOWN")
        self.assertEqual(out["unknown_count"],1)
        self.assertEqual(out["claim_comparisons"][0]["reason"],"EVIDENCE_UNAVAILABLE_OR_CHANGED")
        missing={**args,"fields":["tail_minutes","missing"]}
        missing_claim=[good[0],{"field":"missing","value":0,"unit":"minutes"}]
        out=select_memory_for_source(self.store,adapter,**missing,claims=missing_claim)
        self.assertEqual(out["typed_value_gate"],"HOLD_UNKNOWN")
        self.assertEqual(out["claim_comparisons"][1]["reason"],"EVIDENCE_NOT_FOUND")
        self.assertIsNone(out["claim_comparisons"][1]["expected_revision"])
        out=select_memory_for_source(self.store,lambda *a:[bar],**args,claims=wrong)
        self.assertEqual(out["typed_value_gate"],"HOLD_MISMATCH")
        self.assertEqual((out["unknown_count"],out["mismatch_count"]),(1,1))
        for bad in ([],good[:1],[good[0],good[0]],
                    [{**good[0],"value":True},good[1]],
                    [{**good[0],"field":"unknown"},good[1]],
                    [{**good[0],"unit":"unknown"},good[1]]):
            with self.assertRaisesRegex(ProtocolError,"MEMORY_SELECTION_CLAIMS"):
                select_memory_for_source(self.store,adapter,**args,claims=bad)
        self.assertEqual(self.store.read(),before)
        rev=next(x["history"][-1]["sha256"] for x in k.inspect(adapter) if x["id"]==ident)
        k.disable(ident,rev)
        out=select_memory_for_source(self.store,adapter,**args,claims=good)
        self.assertEqual(out["typed_value_gate"],"HOLD_UNKNOWN")
        self.assertEqual(out["claim_comparisons"][0]["reason"],"DISABLED")


    def test_memory_review_bounded_reconsideration_and_changed_evidence(self):
        from app.foundation_store import LocalKnowledge,review_typed_candidate
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid)
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"tail_minutes","value":4,"unit":"minutes"}
        bar={**fact,"field":"complete_bars","value":2,"unit":"bars"}
        ident,bar_id=k.capture(lambda *a:[deepcopy(fact),deepcopy(bar)])
        adapter=lambda *a:[deepcopy(fact),deepcopy(bar)]
        scope={"account":"account","project":self.pid,"conversation":"chat","run_id":"a"*32,
               "result_sha256":"b"*64,"fields":["tail_minutes","complete_bars"]}
        good=[{"field":"tail_minutes","value":4,"unit":"minutes"},
              {"field":"complete_bars","value":2,"unit":"bars"}]
        wrong=[{**good[0],"value":0},good[1]]
        def review(claims,**kw):
            return review_typed_candidate(self.store,adapter,scope=scope,claims=claims,**kw)
        before=self.store.read()
        calls=[]
        def repair(request):
            calls.append(request)
            return deepcopy(good)
        out=review(good,reconsider=repair)
        self.assertEqual(out["status"],"TYPED_VALUES_MATCH")
        self.assertEqual(out["repair_attempts"],0)
        self.assertEqual(calls,[])
        out=review(wrong)
        self.assertEqual(out["status"],"RECONSIDERATION_REQUIRED")
        self.assertEqual(out["local_reconsideration"]["issues"],[{
            "field":"tail_minutes","status":"VALUE_MISMATCH",
            "submitted":{"value":0,"unit":"minutes"},"observed":{"value":4,"unit":"minutes"}}])
        with patch.object(self.vault,"load",wraps=self.vault.load) as load:
            with patch.object(self.vault,"save",wraps=self.vault.save) as save:
                out=review(wrong,reconsider=repair)
                self.assertEqual(load.call_count,2)
                self.assertEqual(save.call_count,0)
        self.assertEqual(out["status"],"REVISED_TYPED_VALUES_MATCH")
        self.assertEqual(out["repair_attempts"],1)
        self.assertEqual(len(calls),1)
        self.assertEqual(out["authority"],"NOT_ESTABLISHED")
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(out["interpretation"],"NOT_VERIFIED")
        failures=[]
        def fail(request):
            failures.append(request)
            return wrong
        out=review(wrong,reconsider=fail)
        self.assertEqual(out["status"],"HOLD_MISMATCH")
        self.assertEqual(len(failures),1)
        self.assertEqual(review(wrong,reconsider=lambda _:[])["status"],"HOLD_REVISION_FAILED")
        self.assertEqual(review(wrong,reconsider=lambda _:None)["status"],"HOLD_REVISION_FAILED")
        unknown=review_typed_candidate(self.store,lambda *a:[bar],scope=scope,
                                      claims=wrong,reconsider=repair)
        self.assertEqual(unknown["status"],"HOLD_UNKNOWN")
        self.assertEqual(len(calls),1)
        self.assertEqual(review(wrong,reconsider=repair,stopped=lambda:True)["status"],"STOPPED")
        stop=threading.Event()
        def stop_during_revision(_):
            stop.set();return good
        self.assertEqual(review(wrong,reconsider=stop_during_revision,stopped=stop.is_set)["status"],"STOPPED")
        self.assertEqual(self.store.read(),before)
        rev=next(x["history"][-1]["sha256"] for x in k.inspect(adapter) if x["id"]==ident)
        def stale(_):
            k.disable(ident,rev)
            return good
        out=review(wrong,reconsider=stale)
        self.assertEqual(out["status"],"HOLD_EVIDENCE_CHANGED")
        self.assertEqual(out["repair_attempts"],1)


    def test_memory_model_text_strict_local_review(self):
        from app.foundation_store import LocalKnowledge,model_review_prompt,review_model_text
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
              "result_sha256":"b"*64,"field":"separate_tail_minutes","value":4,"unit":"minutes"}
        LocalKnowledge(self.store,self.pid).capture(lambda *a:[deepcopy(fact)])
        scope={"account":"account","project":self.pid,"conversation":"chat","run_id":"a"*32,
               "result_sha256":"b"*64,"fields":["separate_tail_minutes"]}
        prompt=model_review_prompt("test task",scope["fields"])
        for private in (scope["run_id"],scope["result_sha256"],self.pid):
            self.assertNotIn(private,prompt)
        good={"schema":"typed_claims_v1","claims":[{"field":"separate_tail_minutes","value":4,"unit":"minutes"}]}
        adapter=lambda *a:[deepcopy(fact)]
        before=self.store.read()
        out=review_model_text(self.store,adapter,scope=scope,answer=json.dumps(good))
        self.assertEqual(out["status"],"TYPED_VALUES_MATCH")
        wrong=deepcopy(good);wrong["claims"][0]["value"]=0
        out=review_model_text(self.store,adapter,scope=scope,answer=json.dumps(wrong))
        self.assertEqual(out["status"],"RECONSIDERATION_REQUIRED")
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        for malformed in ("[DONE]","{}","not JSON","x"*16385,
                           '{"schema":"typed_claims_v1","schema":"typed_claims_v1","claims":[]}',
                           json.dumps({**good,"execute":"danger"}),
                           json.dumps({**good,"claims":[{**good["claims"][0],"value":True}]}),
                           json.dumps({**good,"claims":[{**good["claims"][0],"value":4.0}]})):
            self.assertEqual(review_model_text(self.store,adapter,scope=scope,
                answer=malformed)["status"],"HOLD_MODEL_FORMAT")
        self.assertEqual(review_model_text(self.store,lambda *a:[],scope=scope,
            answer=json.dumps(good))["status"],"HOLD_UNKNOWN")
        self.assertEqual(self.store.read(),before)


    def test_memory_second_independent_fixed_grid_receipt(self):
        from app.foundation_store import (LocalKnowledge,LocalFailure,GRID_MEMORY_SOURCE,
            create_fixed_grid_receipt,fixed_grid_facts,select_memory_for_source,review_typed_candidate)
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid)
        receipt=create_fixed_grid_receipt(self.store,self.pid)
        ids=k.capture(fixed_grid_facts)
        self.assertEqual(len(ids),3)
        self.assertEqual(k.capture(fixed_grid_facts),ids)
        rows=k.inspect(fixed_grid_facts)
        # Independent hand-computed set cardinalities, not the producer result.
        self.assertEqual({r["history"][-1]["fact"]["field"]:r["history"][-1]["fact"]["value"]
                         for r in rows},{"occupied_cells":10,"overlap_cells":2,"grid_cells":16})
        row=next(r for r in rows if r["history"][-1]["fact"]["field"]=="occupied_cells")
        lesson=LocalFailure(self.store,self.pid).record_synthetic_mismatch(fixed_grid_facts,
            knowledge_id=row["id"],expected_revision=row["history"][-1]["sha256"],value=12,unit="cells")
        scope={"account":"account","project":self.pid,"conversation":"chat",
            **receipt,"source":GRID_MEMORY_SOURCE,"fields":["occupied_cells","overlap_cells"]}
        good=[{"field":"occupied_cells","value":10,"unit":"cells"},
              {"field":"overlap_cells","value":2,"unit":"cells"}]
        wrong=[{**good[0],"value":12},good[1]]
        before=self.store.read()
        out=select_memory_for_source(self.store,fixed_grid_facts,**scope,claims=wrong)
        self.assertEqual(out["typed_value_gate"],"HOLD_MISMATCH")
        self.assertEqual([f["id"] for f in out["failures"]],[lesson["id"]])
        out=review_typed_candidate(self.store,fixed_grid_facts,scope=scope,claims=wrong,
                                   reconsider=lambda request:good)
        self.assertEqual(out["status"],"REVISED_TYPED_VALUES_MATCH")
        self.assertEqual(out["repair_attempts"],1)
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(self.store.read(),before)
        old_scope={k:v for k,v in scope.items() if k!="source"}
        out=select_memory_for_source(self.store,fixed_grid_facts,**old_scope,claims=good)
        self.assertEqual(out["typed_value_gate"],"HOLD_UNKNOWN")
        self.assertEqual(out["failures"],[])
        self.store.change(lambda s:s["fixed_grid_receipts_v1"][self.pid][receipt["run_id"]]
                          ["payload"]["measurements"].update(occupied_cells=12))
        out=select_memory_for_source(self.store,fixed_grid_facts,**scope,claims=good)
        self.assertEqual(out["typed_value_gate"],"HOLD_UNKNOWN")
        self.assertEqual(out["failures"],[])


    def test_memory_router_mixed_sources_same_run_id_and_isolated_errors(self):
        from app.foundation_store import (LocalKnowledge,LocalFailure,MemorySourceRouter,
            GRID_MEMORY_SOURCE,HLT_MEMORY_SOURCE,create_fixed_grid_receipt,
            fixed_grid_facts,select_memory_for_source)
        self.store.change(lambda s:s.setdefault("books",{}).update({
            "account":{"chat":{"settings":{"project":self.pid}}}}))
        k=LocalKnowledge(self.store,self.pid)
        receipt=create_fixed_grid_receipt(self.store,self.pid)
        grid_ids=k.capture(fixed_grid_facts)
        # Deliberately collide run IDs across distinct source namespaces.
        fact={"source":HLT_MEMORY_SOURCE,"run_id":receipt["run_id"],
              "result_sha256":"b"*64,"field":"separate_tail_minutes","value":4,"unit":"minutes"}
        hlt_id=k.capture(lambda *_:[deepcopy(fact)])[0]
        hlt_calls=[]
        def hlt(state,project,rid):
            hlt_calls.append((project,rid));return [deepcopy(fact)]
        router=MemorySourceRouter(hlt)
        before=self.store.read()
        rows=k.inspect(router)
        self.assertEqual(len(rows),4)
        self.assertTrue(all(r["verification"]=="RECEIPT_BOUND" for r in rows))
        self.assertEqual(hlt_calls,[(self.pid,receipt["run_id"])])
        self.assertEqual(self.store.read(),before)
        grid=next(r for r in rows if r["history"][-1]["fact"]["field"]=="overlap_cells")
        LocalFailure(self.store,self.pid).record_synthetic_mismatch(router,
            knowledge_id=grid["id"],expected_revision=grid["history"][-1]["sha256"],value=3,unit="cells")
        hrow=next(r for r in rows if r["id"]==hlt_id)
        LocalFailure(self.store,self.pid).record_synthetic_mismatch(router,
            knowledge_id=hlt_id,expected_revision=hrow["history"][-1]["sha256"],value=0,unit="minutes")
        args={"account":"account","project":self.pid,"conversation":"chat"}
        hscope={**args,"run_id":fact["run_id"],"result_sha256":fact["result_sha256"],
                "fields":[fact["field"]]}
        gscope={**args,**receipt,"source":GRID_MEMORY_SOURCE,"fields":["overlap_cells"]}
        hlt_calls.clear()
        gout=select_memory_for_source(self.store,router,**gscope)
        self.assertEqual(hlt_calls,[])
        self.assertEqual([f["event"]["observed"]["source"] for f in gout["failures"]],[GRID_MEMORY_SOURCE])
        hout=select_memory_for_source(self.store,router,**hscope)
        self.assertEqual([f["event"]["observed"]["source"] for f in hout["failures"]],[HLT_MEMORY_SOURCE])
        def unavailable(*a):raise ProtocolError("source unavailable")
        bad=MemorySourceRouter(unavailable)
        rows=k.inspect(bad)
        self.assertEqual(next(r for r in rows if r["id"]==hlt_id)["verification"],"EVIDENCE_UNAVAILABLE_OR_CHANGED")
        self.assertTrue(all(r["verification"]=="RECEIPT_BOUND" for r in rows if r["id"] in grid_ids))
        fake=MemorySourceRouter(lambda *a:fixed_grid_facts(*a))
        self.assertEqual(next(r for r in k.inspect(fake) if r["id"]==hlt_id)["verification"],"EVIDENCE_UNAVAILABLE_OR_CHANGED")
        self.store.change(lambda s:s["fixed_grid_receipts_v1"][self.pid][receipt["run_id"]]
                          ["payload"]["measurements"].update(overlap_cells=3))
        rows=k.inspect(router)
        self.assertEqual(next(r for r in rows if r["id"]==hlt_id)["verification"],"RECEIPT_BOUND")
        self.assertTrue(all(r["verification"]=="EVIDENCE_UNAVAILABLE_OR_CHANGED" for r in rows if r["id"] in grid_ids))


    def test_failure_recurrence_exact_result_current_observation_and_stale_memory(self):
        from app.foundation_store import (LocalKnowledge,LocalFailure,applicable_failure_memory,
            HLT_MEMORY_SOURCE)
        k=LocalKnowledge(self.store,self.pid);f=LocalFailure(self.store,self.pid)
        fact={"source":HLT_MEMORY_SOURCE,"run_id":"a"*32,"result_sha256":"b"*64,
              "field":"joined_tail_minutes","value":0,"unit":"minutes"}
        older={**fact,"run_id":"c"*32,"result_sha256":"d"*64}
        other={**fact,"run_id":"e"*32,"field":"separate_tail_minutes","value":5}
        ids=k.capture(lambda *a:[fact,older,other])
        available=[fact,older,other]
        calls=[]
        def adapter(state,project,rid):
            calls.append(rid);return [deepcopy(x) for x in available if x["run_id"]==rid]
        rows={r["id"]:r for r in k.inspect(adapter)}
        for ident,value in zip(ids,[4,4,4]):
            f.record_synthetic_mismatch(adapter,knowledge_id=ident,
                expected_revision=rows[ident]["history"][-1]["sha256"],value=value,unit="minutes")
        args={"source":HLT_MEMORY_SOURCE,"result_sha256":"b"*64,
              "observed":{"joined_tail_minutes":{"value":0,"unit":"minutes"}},
              "claims":[{"field":"joined_tail_minutes","value":4,"unit":"minutes"}],
              "exclude_run_id":"f"*32}
        before=self.store.read();calls.clear()
        out=applicable_failure_memory(before,self.pid,adapter,**args)
        self.assertEqual(out["applicable_fields"],["joined_tail_minutes"])
        self.assertEqual(out["repeated_fields"],["joined_tail_minutes"])
        self.assertEqual(out["applicable_lessons"],1)
        self.assertEqual(calls,["a"*32])
        self.assertEqual(out["external_egress"],"NOT_AUTHORIZED")
        correct=applicable_failure_memory(before,self.pid,adapter,**{**args,
            "claims":[{"field":"joined_tail_minutes","value":0,"unit":"minutes"}]})
        self.assertEqual(correct["repeated_fields"],[])
        self.assertEqual(correct["applicable_lessons"],1)
        excluded=applicable_failure_memory(before,self.pid,adapter,**{**args,"exclude_run_id":"a"*32})
        self.assertEqual(excluded["applicable_lessons"],0)
        changed=applicable_failure_memory(before,self.pid,adapter,**{**args,
            "observed":{"joined_tail_minutes":{"value":1,"unit":"minutes"}}})
        self.assertEqual(changed["applicable_lessons"],0)
        available.remove(fact)
        self.assertEqual(applicable_failure_memory(before,self.pid,adapter,**args)["applicable_lessons"],0)
        self.assertEqual(self.store.read(),before)
        available.append(fact)
        lesson=next(x for x in f.inspect(adapter) if x["record"]["event"]["knowledge_id"]==ids[0])
        f.disable(lesson["id"],lesson["record"]["event_sha256"])
        self.assertEqual(applicable_failure_memory(self.store.read(),self.pid,adapter,**args)["applicable_lessons"],0)

    def test_short_memory_restores_one_saved_run_without_mutation(self):
        r=self.runtime()
        r.data.update(prompt="目的",last_answer="AIの仮説",error="未確認",phase="checkpoint")
        r.save()
        before=deepcopy(self.vault.state)
        view=local_run_memory(Store(self.vault),r.id,project=self.pid,conversation="chat")
        self.assertEqual(view["purpose"]["text"],"目的")
        self.assertEqual(view["last_judgment"]["provenance"],"UNVERIFIED_MODEL_OUTPUT")
        self.assertEqual(view["last_judgment"]["text"],"AIの仮説")
        self.assertEqual(view["authority"],"NOT_ESTABLISHED")
        self.assertEqual(view["external_egress"],"NOT_AUTHORIZED")
        self.assertEqual(view["stop_conditions"]["limits"]["requests"],12)
        self.assertEqual(view["measurements"]["status"],"NOT_PROJECTED")
        view["progress"]["counters"]["requests"]=99
        self.assertEqual(self.vault.state,before)
        self.assertEqual(local_run_memory(Store(self.vault),r.id,project=self.pid,conversation="chat")["progress"]["counters"]["requests"],0)

    def test_short_memory_scope_unknown_and_uncertain(self):
        r=self.runtime()
        r.data.update(prompt="x"*4100,phase="request_in_flight",last_answer="y"*4200)
        r.save()
        for rid,p,c in ((r.id,"other","chat"),(r.id,self.pid,"other"),("missing",self.pid,"chat")):
            with self.assertRaisesRegex(ProtocolError,"MEMORY_SCOPE"):
                local_run_memory(self.store,rid,project=p,conversation=c)
        v=local_run_memory(self.store,r.id,project=self.pid,conversation="chat")
        self.assertTrue(v["unresolved"]["checkpoint_uncertain"])
        self.assertTrue(v["purpose"]["truncated"])
        self.assertTrue(v["last_judgment"]["truncated"])
        self.assertEqual(len(v["last_judgment"]["text"]),4096)
        self.assertEqual(v["authority"],"NOT_ESTABLISHED")
        r.data.pop("prompt");r.save()
        self.assertIsNone(local_run_memory(self.store,r.id,project=self.pid,conversation="chat")["purpose"]["text"])
        r.data["requests"]=True;r.save()
        with self.assertRaisesRegex(ProtocolError,"MEMORY_COUNTER"):
            local_run_memory(self.store,r.id,project=self.pid,conversation="chat")

    def test_legacy_migration_delete_restore_duplicate_search(self):
        self.vault.state['books']={'account':{'old':{'name':'旧会話','messages':[{'role':'user','content':'needle'}]}}}
        b=ConversationBook(self.vault,'account')
        self.assertIn('old',b.visible('needle'))
        cid=b.duplicate('old');b.update(cid,group='研究',settings={'model':'model'})
        b.update('old',deleted=True);self.assertNotIn('old',b.visible())
        b.update('old',deleted=False);self.assertIn('old',b.visible())
        self.assertEqual(b.chats[cid]['messages'],b.history('old'))
        self.assertEqual(ConversationBook(self.vault,'other').chats,{})
        self.assertEqual(display_text('ok [DONE]'),'ok')

    def test_history_not_discarded_and_context_explicit(self):
        b=ConversationBook(self.vault,'a');cid=b.create('large')
        for _ in range(151):b.commit(cid,'question','answer')
        with self.assertRaises(ProtocolError):b.context(cid)
        b.checkpoint(cid,'確認済み: 完了した項目と次の作業')
        b.commit(cid,'next','new answer')
        self.assertEqual(len(b.history(cid)),304)
        self.assertEqual(len(b.context(cid)),3)

    def test_concurrent_history_writers_no_loss(self):
        b=ConversationBook(self.vault,'a');a=b.create('a');c=b.create('b')
        def write(cid):
            book=ConversationBook(self.vault,'a')
            for i in range(25):book.commit(cid,str(i),'ok')
        threads=[threading.Thread(target=write,args=(cid,)) for cid in (a,c)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(len(b.history(a)),50);self.assertEqual(len(b.history(c)),50)

    def test_failed_save_preserves_original(self):
        b=ConversationBook(self.vault,'a');cid=b.create('a')
        with patch.object(self.vault,'save',side_effect=OSError('fixture')):
            with self.assertRaises(OSError):b.commit(cid,'not saved','answer')
        self.assertEqual(b.history(cid),[])

    def test_paths_devices_links_and_hardlinks(self):
        for name in ('../escape','/abs','a\\b','a:stream','NUL.txt','a/../b','a.','a//b','.git/config','x\x00y'):
            with self.subTest(name=name),self.assertRaises(ProtocolError):self.w.path(name)
        p=self.root/'original';p.write_text('original')
        os.link(p,self.root/'linked')
        with self.assertRaises(ProtocolError):self.w.read('linked')

    @unittest.skipUnless(os.name=='nt','Windows junction regression')
    def test_junction_escape_rejected(self):
        import subprocess
        with tempfile.TemporaryDirectory() as outside:
            junction=self.root/'junction'
            # Native PowerShell only; target is a test-owned empty directory.
            quote=lambda s:"'"+str(s).replace("'","''")+"'"
            script='New-Item -ItemType Junction -Path '+quote(junction)+' -Target '+quote(outside)+' | Out-Null'
            r=subprocess.run(['powershell','-NoProfile','-Command',script],capture_output=True)
            if r.returncode:self.skipTest('junction creation unavailable')
            try:
                with self.assertRaises(ProtocolError):self.w.path('junction/escape.txt')
                self.assertNotIn('junction/',self.w.listing())
            finally:os.rmdir(junction)

    def test_approval_backup_undo_conflict(self):
        approve=lambda *_:True
        with self.assertRaises(ProtocolError):self.w.write('a.py','x=1\n',lambda *_:False)
        first=self.w.write('a.py','x=1\n',approve)
        second=self.w.write('a.py','x=2\n',approve)
        self.assertIn('-x=2',self.w.diff('a.py','x=3\n'))
        self.w.undo(second,approve);self.assertEqual(self.w.read('a.py'),'x=1\n')
        self.w.undo(first,approve);self.assertFalse((self.root/'a.py').exists())
        bid=self.w.write('b','initial',approve);(self.root/'b').write_text('external')
        with self.assertRaises(ProtocolError):self.w.undo(bid,approve)

    def test_registered_multifile_exact_backup_restore(self):
        import hashlib
        from app.foundation_projects import LocalTools
        (self.root/"src").mkdir()
        original={"src/addon.py":b"# original\r\nvalue = 1\r\n",
                  "settings.json":'{"label":"日本語","value":1}\r\n'.encode("utf-8")}
        for name,raw in original.items():(self.root/name).write_bytes(raw)
        self.store.change(lambda s:s["projects"][self.pid]["permissions"].update(send_files=True,write=True))
        local=LocalTools(self.w,{"send_files":True,"write":True},registered=True)
        changes={"src/addon.py":"value = 10\n","settings.json":'{"label":"日本語","value":10}\n',
                 "src/validation.py":"assert 2+3+5==10\n"}
        bids=[]
        for name,content in changes.items():
            out=local.execute({"name":"local_write","arguments":json.dumps({"path":name,"content":content}),
                "call_id":name},lambda *_:True)
            bid=json.loads(out["output"])["untrusted_local_data"];bids.append(bid)
            row=self.store.read()["file_backups"][bid]
            self.assertEqual(row["after"],hashlib.sha256(content.encode()).hexdigest())
            self.assertEqual((self.root/name).read_bytes(),content.encode())
        reopened=Workspace(self.root,Store(self.vault),self.pid)
        for bid in reversed(bids):reopened.undo(bid,lambda *_:True)
        self.assertEqual({p.relative_to(self.root).as_posix():p.read_bytes()
                          for p in self.root.rglob("*") if p.is_file()},original)
        self.assertTrue(all(self.store.read()["file_backups"][bid]["undone"] for bid in bids))

    def test_workspace_rejects_unverified_backup_and_write_result(self):
        from app import foundation_projects as projects
        path=self.root/"a.py";path.write_bytes(b"old\r\n")
        # A dropped persistence operation cannot authorize a mutation.
        with patch.object(self.store,"change",return_value=None):
            with self.assertRaisesRegex(ProtocolError,"バックアップの保存"):
                self.w.write("a.py","new",lambda *_:True)
        self.assertEqual(path.read_bytes(),b"old\r\n")
        actual=projects.file_bytes
        def wrong_readback(p):
            data=actual(p)
            return b"fixture mismatch" if data==b"new" else data
        with patch.object(projects,"file_bytes",side_effect=wrong_readback):
            with self.assertRaisesRegex(ProtocolError,"書き込み結果"):
                self.w.write("a.py","new",lambda *_:True)
        bid=next(iter(self.store.read()["file_backups"]))
        self.assertEqual(path.read_bytes(),b"new")
        self.assertFalse(self.store.read()["file_backups"][bid].get("undone"))
        self.w.undo(bid,lambda *_:True)
        self.assertEqual(path.read_bytes(),b"old\r\n")

    def test_undo_rejects_corrupt_or_changed_backup(self):
        path=self.root/"a.py";path.write_bytes(b"original")
        bid=self.w.write("a.py","modified",lambda *_:True)
        original=self.store.read()["file_backups"][bid]
        self.store.change(lambda s:s["file_backups"][bid].update(before="Y29ycnVwdA=="))
        with self.assertRaisesRegex(ProtocolError,"バックアップの整合性"):
            self.w.undo(bid,lambda *_:True)
        self.assertEqual(path.read_bytes(),b"modified")
        self.store.change(lambda s:s["file_backups"].__setitem__(bid,original))
        def stale(*_):
            self.store.change(lambda s:s["file_backups"][bid].update(before="Y29ycnVwdA=="))
            return True
        with self.assertRaisesRegex(ProtocolError,"バックアップが変更"):
            self.w.undo(bid,stale)
        self.assertEqual(path.read_bytes(),b"modified")
        self.assertFalse(self.store.read()["file_backups"][bid].get("undone"))

    def test_approval_detects_external_change(self):
        (self.root/'a').write_text('old')
        def approve(*_):(self.root/'a').write_text('other');return True
        with self.assertRaises(ProtocolError):self.w.write('a','new',approve)
        self.assertEqual((self.root/'a').read_text(),'other')

    def test_project_overlap_refused(self):
        (self.root/'child').mkdir()
        with self.assertRaises(ProtocolError):register_project(self.store,self.root/'child','nested')

    def runtime(self,**kw):return Runtime(self.store,'chat',self.pid,Budget(**kw),Control())

    def test_finite_run_usage_completion_and_no_repeat(self):
        r=self.runtime(turns=20);saved=[]
        def execute(prompt,run):
            run.before_request();run.on_response({'usage':{'input_tokens':12,'output_tokens':4}});return 'finished [DONE]'
        r.run('start',execute,lambda *args:saved.append(args))
        self.assertEqual(len(saved),1);self.assertEqual(r.data['state'],'completed')
        self.assertEqual(r.data['requests'],1);self.assertEqual(r.data['input_tokens'],12)

    def test_request_budget_and_uncertain_resume_refused(self):
        r=self.runtime(requests=1,turns=3)
        def execute(prompt,run):
            run.before_request();run.on_response({'usage':{'input_tokens':1,'output_tokens':1}})
            run.before_request();self.fail('must not issue request')
        with self.assertRaises(ProtocolError):r.run('start',execute,lambda *_:self.fail('not completed'))
        self.assertEqual(r.data['requests'],1)
        self.assertEqual(r.data['state'],'needs_review')
        with self.assertRaises(ProtocolError):Runtime(self.store,'chat',self.pid,Budget(),Control(),run_id=r.id)

    def test_unknown_usage_keeps_answer_but_stops_next_request(self):
        r=self.runtime(turns=2,early_done=False);saved=[]
        def execute(prompt,run):run.before_request();run.on_response({});return 'answer'
        with self.assertRaises(ProtocolError):r.run('start',execute,lambda *x:saved.append(x))
        self.assertEqual(len(saved),1);self.assertEqual(r.data['requests'],1);self.assertEqual(r.data['usage_missing'],1)

    def test_objective_overrides_model_declaration(self):
        r=self.runtime(turns=2);saved=[]
        def execute(prompt,run):return 'done [DONE]'
        r.run('start',execute,lambda *x:saved.append(x),objective=lambda:len(saved)==2)
        self.assertEqual(len(saved),2);self.assertEqual(r.data['state'],'completed')

    def test_stop_at_checkpoint_resume_no_repeat(self):
        r=self.runtime(turns=3,early_done=False,interval=0);saved=[]
        def commit(*x):saved.append(x);r.control.stop.set()
        r.run('start',lambda *_:'answer',commit)
        self.assertEqual(r.data['state'],'stopped')
        recovered=Runtime(self.store,'chat',self.pid,Budget(),Control(),run_id=r.id)
        recovered.run('start',lambda *_:'new',lambda *x:saved.append(x))
        self.assertEqual(len(saved),3);self.assertEqual(saved[1][0],r.budget.continuation)

    def test_crash_recovery_never_autostarts(self):
        r=self.runtime();r.state('running');recover_runs(self.store)
        self.assertEqual(self.store.read()['runs'][r.id]['state'],'interrupted')

    def test_scheduler_queue_exclusion_and_stop(self):
        scheduler=Scheduler(2);entered=[];release=threading.Event()
        runs=[Runtime(self.store,'chat'+str(i),self.pid,Budget(),Control()) for i in range(3)]
        def work(i):entered.append(i);release.wait(3)
        for i,r in enumerate(runs):scheduler.submit(r,lambda i=i:work(i),str(self.root))
        deadline=time.monotonic()+2
        while not entered and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(entered,[0]);self.assertEqual(len(scheduler.pending),2)
        scheduler.stop();release.set()
        deadline=time.monotonic()+2
        while scheduler.jobs and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(entered,[0]);self.assertFalse(scheduler.jobs)

    def test_stream_delta_and_stop(self):
        events=[{'type':'response.output_text.delta','delta':'hello'},{'type':'response.completed','response':{'status':'completed','output':[]}}]
        raw=b''.join(b'data: '+json.dumps(e).encode()+b'\n\n' for e in events);pieces=[]
        completed_response(io.BytesIO(raw),time.monotonic()+5,on_delta=pieces.append)
        self.assertEqual(pieces,['hello'])
        with self.assertRaises(ProtocolError):completed_response(io.BytesIO(raw),time.monotonic()+5,stopped=lambda:True)

    def test_local_tool_roundtrip_real_files_simulated_model(self):
        tools=LocalTools(self.w,{'send_files':True,'write':True});requests=[]
        async def infer(req):
            requests.append(req)
            if len(requests)==1:return {'status':'completed','output':[{'type':'function_call','namespace':'local','name':'local_write','call_id':'one','arguments':json.dumps({'path':'answer.py','content':'print(6)\n'})}]}
            return {'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'saved [DONE]'}]}]}
        result=asyncio.run(turn([],'create','fixture',[{'slug':'fixture'}],infer,approve=lambda *_:True,local_tools=tools))
        self.assertEqual(result,'saved [DONE]');self.assertEqual(self.w.read('answer.py'),'print(6)\n')
        self.assertEqual(len(requests),2)

    def test_registered_project_revocation_during_tool_approval(self):
        from app.foundation_projects import assert_project_scope
        path=self.root/"private.txt";path.write_text("private fixture",encoding="utf-8")
        for name,args,permission in (
            ("local_read",{"path":"private.txt"},"send_files"),
            ("local_list",{"query":""},"send_files"),
            ("local_write",{"path":"private.txt","content":"modified"},"write"),
            ("local_mkdir",{"path":"newdir"},"write")):
            with self.subTest(name=name):
                self.store.change(lambda s:s["projects"][self.pid]["permissions"].update(send_files=True,write=True))
                local=LocalTools(self.w,{"send_files":True,"write":True},registered=True)
                def revoke(*_):
                    self.store.change(lambda s:s["projects"][self.pid]["permissions"].__setitem__(permission,False))
                    return True
                with self.assertRaisesRegex(ProtocolError,"承認範囲"):
                    local.execute({"name":name,"arguments":json.dumps(args),"call_id":"fixture"},revoke)
                self.assertEqual(path.read_text(encoding="utf-8"),"private fixture")
                self.assertFalse((self.root/"newdir").exists())
                self.assertFalse(self.store.read().get("file_backups"))
                with self.assertRaises(ProtocolError):local.assert_current()
        self.store.change(lambda s:s["projects"][self.pid]["permissions"].update(send_files=True,write=True))
        local=LocalTools(self.w,{"send_files":True,"write":False},registered=True)
        out=local.execute({"name":"local_read","arguments":json.dumps({"path":"private.txt"}),"call_id":"fixture"},lambda *_:True)
        self.assertEqual(json.loads(out["output"])["untrusted_local_data"],"private fixture")
        with self.assertRaises(ProtocolError):
            local.execute({"name":"local_write","arguments":json.dumps({"path":"private.txt","content":"new"}),"call_id":"fixture"},lambda *_:True)
        self.store.change(lambda s:s["projects"][self.pid].update(root=str(self.root/"other")))
        with self.assertRaises(ProtocolError):assert_project_scope(self.w,{"send_files":True})

    def test_registered_scope_rechecked_after_backup_save(self):
        self.store.change(lambda s:s["projects"][self.pid]["permissions"].update(send_files=True,write=True))
        path=self.root/"a.py";path.write_bytes(b"original")
        local=LocalTools(self.w,{"send_files":True,"write":True},registered=True)
        change=self.store.change
        def revoke_after_save(action):
            result=change(action)
            if self.store.read().get("file_backups"):
                change(lambda s:s["projects"][self.pid]["permissions"].update(write=False))
            return result
        with patch.object(self.store,"change",side_effect=revoke_after_save):
            with self.assertRaisesRegex(ProtocolError,"承認範囲"):
                local.execute({"name":"local_write","arguments":json.dumps({"path":"a.py","content":"modified"}),"call_id":"fixture"},lambda *_:True)
        self.assertEqual(path.read_bytes(),b"original")
        self.assertEqual(len(self.store.read()["file_backups"]),1)

    def test_local_send_permission_denied(self):
        t=LocalTools(self.w,{'send_files':False,'write':True})
        with self.assertRaises(ProtocolError):t.execute({'name':'local_read','call_id':'x','arguments':'{"path":"a"}'},lambda *_:True)

    def test_trusted_python_executes_and_generated_denied(self):
        result=trusted_smoke(sys.executable,lambda *_:True,threading.Event())
        self.assertEqual(result['exit_code'],0);self.assertTrue(json.loads(result['stdout'])['ok'])
        with self.assertRaises(ProtocolError):execute_generated('print(1)',approved=True)
        with self.assertRaises(ProtocolError):trusted_smoke(sys.executable,lambda *_:False,threading.Event())

    def test_shared_request_reservation_across_sessions(self):
        self.store.change(lambda s:s.__setitem__('usage_limits',{'daily_requests':1}))
        a=self.runtime();b=Runtime(self.store,'other',self.pid,Budget(),Control())
        a.before_request()
        with self.assertRaises(ProtocolError):b.before_request()
        self.assertEqual(b.data['requests'],0)
        a.on_response({'usage':{'input_tokens':10,'output_tokens':3}})
        total=next(iter(self.store.read()['usage_daily'].values()))
        self.assertEqual(total['requests'],1);self.assertEqual(total['input_tokens'],10)

    def test_failed_transport_usage_is_unknown(self):
        r=self.runtime()
        def execute(prompt,run):run.before_request();raise ProtocolError('fixture interrupted')
        with self.assertRaises(ProtocolError):r.run('start',execute,lambda *_:None)
        self.assertEqual(r.data['usage_missing'],1)
        self.assertEqual(next(iter(self.store.read()['usage_daily'].values()))['usage_missing'],1)

    def test_library_inspection_reads_metadata(self):
        result=inspect_libraries(sys.executable,lambda *_:True,threading.Event())
        self.assertEqual(result['exit_code'],0)
        self.assertIsInstance(json.loads(result['stdout'])['libraries'],list)

    def test_create_fresh_venv_never_replaces_existing(self):
        result=create_venv(sys.executable,self.root,lambda *_:True,threading.Event())
        self.assertEqual(result['exit_code'],0,result['stderr'])
        self.assertTrue((self.root/'.venv/pyvenv.cfg').is_file())
        with self.assertRaises(ProtocolError):create_venv(sys.executable,self.root,lambda *_:True,threading.Event())

class UpdateTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name).resolve();(self.root/'app').mkdir()
        (self.root/'app/a.py').write_bytes(b'old=1\n');(self.root/update.VERSION).write_bytes(b'1\n')
        self.data=b'new=2\n'
        self.manifest={'channel':update.CHANNEL,'revision':2,'commit':'a'*40,'files':{'app/a.py':hashlib.sha256(self.data).hexdigest()},'notes':'fixture'}

    def reader(self,url,limit):return json.dumps(self.manifest).encode() if url==update.MANIFEST_URL else self.data

    def test_verified_install_and_backup(self):
        old,m=update.check(self.root,self.reader);self.assertEqual(old,1)
        self.assertTrue(update.apply(self.root,m['manifest_hash'],self.reader))
        self.assertEqual((self.root/'app/a.py').read_bytes(),self.data)
        self.assertTrue((self.root/update.BACKUP).is_file())
        self.assertFalse(update.apply(self.root,m['manifest_hash'],self.reader))

    def test_development_manifest_matches_checked_in_sources(self):
        root=Path(__file__).resolve().parent
        path=root/'foundation-update-manifest.json'
        if not path.exists():self.skipTest('manifest not published yet')
        manifest=update.validate(json.loads(path.read_text(encoding='utf-8')))
        for name,digest in manifest['files'].items():
            data=(root/name).read_bytes().replace(b'\r\n',b'\n')
            self.assertEqual(hashlib.sha256(data).hexdigest(),digest,name)

    def test_foundation_package_excludes_experiments_and_runtime(self):
        from build_foundation_package import build,FILES,ROOT
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as temp:
            path=build(ROOT,Path(temp)/'source.zip')
            with ZipFile(path) as archive:
                self.assertEqual(set(archive.namelist()),set(FILES))
                self.assertFalse(any('codex' in name.lower() or name.startswith(('data/','.venv/','.github-mcp-probe/')) for name in archive.namelist()))
                for name in archive.namelist():
                    if name.endswith('.py'):compile(archive.read(name),name,'exec')
                self.assertIsNone(archive.testzip())

    def test_integrity_manifest_and_path_fail_before_write(self):
        _,m=update.check(self.root,self.reader)
        with self.assertRaises(ValueError):update.apply(self.root,'0'*64,self.reader)
        self.data=b'tampered=3\n'
        with self.assertRaises(ValueError):update.apply(self.root,m['manifest_hash'],self.reader)
        self.assertEqual((self.root/'app/a.py').read_bytes(),b'old=1\n')
        for p in ('../escape.py','data/state.dpapi','foundation_update_helper.py'):
            bad=deepcopy(self.manifest);bad['files']={p:'a'*64}
            with self.assertRaises(ValueError):update.validate(bad)

    def test_failed_write_rolls_back_and_crash_recovers(self):
        _,m=update.check(self.root,self.reader)
        def fail(p,data):p.write_bytes(data);raise OSError('fixture')
        with self.assertRaises(OSError):update.apply(self.root,m['manifest_hash'],self.reader,fail)
        self.assertEqual((self.root/'app/a.py').read_bytes(),b'old=1\n')
        def crash(p,data):p.write_bytes(data);raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):update.apply(self.root,m['manifest_hash'],self.reader,crash)
        self.assertTrue(update.recover(self.root));self.assertEqual((self.root/'app/a.py').read_bytes(),b'old=1\n')
        self.assertFalse(update.recover(self.root))

@unittest.skipUnless(os.name=='nt','Tk Windows GUI smoke')
class GuiTests(unittest.TestCase):
    def test_gui_construct_restore_and_code_copy_controls(self):
        import tkinter as tk
        from app.foundation_ui import FoundationApp
        root=tk.Tk();root.withdraw()
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            app.book=ConversationBook(h,'fixture');cid=app.book.create('会話')
            app.book.commit(cid,'question','```python\nprint(6)\n```\n[DONE]')
            app.reload_sessions();root.update()
            self.assertIn('会話',app.sessions.get(0));self.assertNotIn('[DONE]',app.transcript.get('1.0','end'))
            app.runs_dialog();app.projects_dialog();app.updates_dialog();root.update()
            app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


    def test_memory_manager_gui_policy_selection_and_scope(self):
        import tkinter as tk
        from tkinter import ttk
        from app.foundation_ui import FoundationApp
        from app.foundation_store import LocalPolicy
        root=tk.Tk();root.withdraw()
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            app.book=ConversationBook(h,'fixture');cid=app.book.create('記憶管理試験')
            with tempfile.TemporaryDirectory() as temp:
                pid=register_project(app.store,Path(temp).resolve(),'人工プロジェクト')
                app.book.update(cid,settings={'project':pid});app.reload_sessions()
                def descendants(w):
                    for c in w.winfo_children():
                        yield c
                        yield from descendants(c)
                before=app.store.read()
                dialog=app.memory_manager_dialog();root.update()
                self.assertEqual(app.store.read(),before)
                def button(label):
                    return next(c for c in descendants(dialog) if isinstance(c,ttk.Button) and c.cget('text')==label)
                table=next(c for c in descendants(dialog) if isinstance(c,ttk.Treeview) and 'origin' in c['columns'])
                policy=LocalPolicy(app.store,'fixture',pid)
                with patch('app.foundation_ui.messagebox.askyesno',return_value=True):
                    button('ユーザー方針を保存').invoke();root.update()
                    rows=policy.inspect()
                    self.assertEqual(rows[0]['history'][-1]['value'],'COMPLETE_FIRST')
                    table.selection_set(table.get_children()[0]);root.update()
                    button('選択を無効化').invoke();root.update()
                    self.assertEqual(policy.inspect()[0]['history'][-1]['status'],'DISABLED')
                # Stale displayed account/conversation may not edit.
                app.cid='other'
                before=app.store.read()
                with patch('app.foundation_ui.messagebox.showerror') as error:
                    button('ユーザー方針を保存').invoke()
                    self.assertTrue(error.called)
                self.assertEqual(app.store.read(),before)
                app.cid=cid;dialog.destroy();app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


    def test_memory_policy_gui_single_request_keeps_normal_history_unchanged(self):
        import tkinter as tk
        from app.foundation_ui import FoundationApp
        from app.foundation_store import LocalPolicy
        root=tk.Tk();root.withdraw()
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            app.book=ConversationBook(h,'fixture');cid=app.book.create('単発方針試験')
            with tempfile.TemporaryDirectory() as temp:
                pid=register_project(app.store,Path(temp).resolve(),'fixture')
                app.book.update(cid,settings={'project':pid})
                app.book.commit(cid,'private existing question','private existing answer')
                app.catalog=[{'slug':'fixture','display_name':'Synthetic model'}]
                app.model['values']=['Synthetic model'];app.model.current(0)
                app.reload_sessions()
                rev=LocalPolicy(app.store,'fixture',pid).record_owner_selection(
                    'development_priority','COMPLETE_FIRST',expected_revision=None)
                scope={'account':'fixture','project':pid,'conversation':cid,
                       'revisions':{'development_priority':rev}}
                history=app.book.history(cid);approvals=[];calls=[]
                async def fake_turn(*args,**kw):
                    calls.append((args[1],args[2],kw['memory_scope']))
                    self.assertTrue(kw['approve_request']({'model':'fixture','input':[]}))
                    kw['before_request']();kw['on_response']({'usage':{'input_tokens':3,'output_tokens':2}})
                    return 'local-only answer'
                with patch('app.foundation_ui.live_turn',fake_turn), \
                        patch.object(app,'approve_dialog',side_effect=lambda n,a:approvals.append(a) or True):
                    rid=app.submit_policy_memory_request(scope=scope,prompt='new explicit task')
                    deadline=time.monotonic()+5
                    while app.scheduler.jobs and time.monotonic()<deadline:root.update();time.sleep(.01)
                    root.update()
                run=app.store.read()['runs'][rid]
                self.assertEqual(run['state'],'completed');self.assertEqual(run['requests'],1)
                self.assertEqual(run['last_answer'],'local-only answer')
                self.assertEqual(calls,[([], 'new explicit task',scope)])
                self.assertEqual(len(approvals),1)
                self.assertEqual(app.book.history(cid),history)
                with self.assertRaisesRegex(ProtocolError,'MEMORY_POLICY_NO_RESUME'):
                    Runtime(app.store,cid,pid,Budget(),Control(),run_id=rid)
                app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


    def test_memory_structured_gui_actual_gpt_adapter_mock_transport(self):
        import tkinter as tk
        from types import SimpleNamespace
        from app.foundation_ui import FoundationApp
        from app.foundation_store import LocalPolicy,LocalKnowledge
        from app.siwc_desktop_core import account_key
        root=tk.Tk();root.withdraw()
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            session=SimpleNamespace(client_id='fixture',subject='synthetic')
            account=account_key(session)
            app.book=ConversationBook(h,account);cid=app.book.create('構造化照合試験')
            with tempfile.TemporaryDirectory() as temp:
                pid=register_project(app.store,Path(temp).resolve(),'fixture')
                app.book.update(cid,settings={'project':pid})
                app.book.commit(cid,'private previous input','private previous output')
                app.catalog=[{'slug':'fixture','display_name':'Synthetic model'}]
                app.model['values']=['Synthetic model'];app.model.current(0)
                app.reload_sessions()
                rev=LocalPolicy(app.store,account,pid).record_owner_selection(
                    'development_priority','COMPLETE_FIRST',expected_revision=None)
                scope={'account':account,'project':pid,'conversation':cid,
                       'revisions':{'development_priority':rev}}
                fact={'source':'HLT_FIXED_SYNTHETIC_RECEIPT','run_id':'a'*32,
                      'result_sha256':'b'*64,'field':'separate_tail_minutes','value':4,'unit':'minutes'}
                kb=LocalKnowledge(app.store,pid)
                ident=kb.capture(lambda *a:[deepcopy(fact)])[0]
                available=[True]
                adapter=lambda *a:[deepcopy(fact)] if available[0] else []
                app.hlt_link=SimpleNamespace(hlt=SimpleNamespace(local_knowledge_facts=adapter))
                source={'run_id':fact['run_id'],'result_sha256':fact['result_sha256'],'fields':[fact['field']]}
                history=app.book.history(cid);calls=[];approvals=[]
                def response(value):
                    return json.dumps({'schema':'typed_claims_v1','claims':[{'field':fact['field'],'value':value,'unit':'minutes'}]})
                cases=[(response(4),'TYPED_VALUES_MATCH','completed',False),
                       (response(0),'RECONSIDERATION_REQUIRED','needs_review',False),
                       ('[DONE]','HOLD_MODEL_FORMAT','needs_review',False),
                       (response(4),'HOLD_UNKNOWN','needs_review',True)]
                for answer,status,state,drop in cases:
                    available[0]=True
                    def transport(session_arg,req,**kw):
                        calls.append(deepcopy(req))
                        if drop:available[0]=False
                        return {'status':'completed','output':[{'type':'message','role':'assistant',
                            'content':[{'type':'output_text','text':answer}]}],
                            'usage':{'input_tokens':3,'output_tokens':2}}
                    with patch('app.siwc_desktop_core.ensure_session',return_value=session), \
                            patch('app.siwc_desktop_core.infer_once',side_effect=transport), \
                            patch.object(app,'approve_dialog',side_effect=lambda n,a:approvals.append(a) or True):
                        rid=app.submit_policy_memory_request(scope=scope,prompt='explicit synthetic task',review_source=source)
                        deadline=time.monotonic()+5
                        while app.scheduler.jobs and time.monotonic()<deadline:root.update();time.sleep(.01)
                        root.update()
                    run=app.store.read()['runs'][rid]
                    self.assertEqual(run['state'],state)
                    self.assertEqual(run['memory_review']['status'],status)
                    self.assertEqual(run['requests'],1)
                    self.assertEqual(run['last_answer'],answer)
                    self.assertEqual(app.book.history(cid),history)
                    body=json.dumps(calls[-1])
                    for excluded in (fact['run_id'],fact['result_sha256'],ident,pid,'private previous input',
                                     'private previous output','end the final answer with [DONE]'):
                        self.assertNotIn(excluded,body)
                    self.assertNotIn('tools',calls[-1])
                    self.assertIn('do not append completion markers',body)
                    self.assertEqual(approvals[-1]['request'],calls[-1])
                self.assertEqual(len(calls),4)
                self.assertEqual(len(approvals),4)
                available[0]=True
                def revoke(n,a):
                    available[0]=False;return True
                with patch('app.siwc_desktop_core.ensure_session',return_value=session), \
                        patch('app.siwc_desktop_core.infer_once') as infer, \
                        patch.object(app,'approve_dialog',side_effect=revoke), \
                        patch('app.foundation_ui.messagebox.showerror'):
                    rid=app.submit_policy_memory_request(scope=scope,prompt='explicit synthetic task',review_source=source)
                    deadline=time.monotonic()+5
                    while app.scheduler.jobs and time.monotonic()<deadline:root.update();time.sleep(.01)
                    root.update()
                    infer.assert_not_called()
                    run=app.store.read()['runs'][rid]
                    self.assertEqual(run['requests'],0)
                    self.assertEqual(run['state'],'needs_review')
                app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


    def test_memory_structured_gui_actual_deepseek_adapter_mock_transport(self):
        import tkinter as tk
        from tkinter import ttk
        from types import SimpleNamespace
        from app.foundation_ui import FoundationApp
        from app.foundation_store import LocalPolicy,LocalKnowledge
        from app.siwc_desktop_core import account_key
        from app.deepseek_provider import DeepSeekClient
        from app.collaboration_ledger import Ledger
        root=tk.Tk();root.withdraw()
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            session=SimpleNamespace(client_id='fixture',subject='synthetic')
            account=account_key(session);v.state['session']={'fixture':True}
            app.book=ConversationBook(h,account);cid=app.book.create('DeepSeek構造化照合試験')
            app.deepseek_key='sk-syntheticfixture'
            app.dsmodel=ttk.Combobox(root,values=['deepseek-flash']);app.dsmodel.current(0)
            app.ledger=Ledger(Vault());app.ledger_lock=threading.RLock()
            with tempfile.TemporaryDirectory() as temp:
                pid=register_project(app.store,Path(temp).resolve(),'fixture')
                app.book.update(cid,settings={'project':pid,'provider':'DeepSeek'})
                app.book.commit(cid,'private previous input','private previous output')
                app.reload_sessions()
                rev=LocalPolicy(app.store,account,pid).record_owner_selection(
                    'development_priority','COMPLETE_FIRST',expected_revision=None)
                scope={'account':account,'project':pid,'conversation':cid,
                       'revisions':{'development_priority':rev}}
                fact={'source':'HLT_FIXED_SYNTHETIC_RECEIPT','run_id':'a'*32,
                      'result_sha256':'b'*64,'field':'separate_tail_minutes','value':4,'unit':'minutes'}
                kb=LocalKnowledge(app.store,pid)
                ident=kb.capture(lambda *a:[deepcopy(fact)])[0]
                available=[True]
                adapter=lambda *a:[deepcopy(fact)] if available[0] else []
                app.hlt_link=SimpleNamespace(hlt=SimpleNamespace(local_knowledge_facts=adapter))
                source={'run_id':fact['run_id'],'result_sha256':fact['result_sha256'],'fields':[fact['field']]}
                history=app.book.history(cid);calls=[];approvals=[]
                def response(value):
                    return json.dumps({'schema':'typed_claims_v1','claims':[{'field':fact['field'],'value':value,'unit':'minutes'}]})
                def finish():
                    deadline=time.monotonic()+5
                    while app.scheduler.jobs and time.monotonic()<deadline:root.update();time.sleep(.01)
                    root.update()
                    self.assertFalse(app.scheduler.jobs)
                cases=[(response(4),'TYPED_VALUES_MATCH','completed',False),
                       (response(0),'RECONSIDERATION_REQUIRED','needs_review',False),
                       ('not JSON','HOLD_MODEL_FORMAT','needs_review',False),
                       (response(4),'HOLD_UNKNOWN','needs_review',True)]
                for answer,status,state,drop in cases:
                    available[0]=True
                    def transport(path,body,**kw):
                        self.assertEqual(path,'/responses')
                        calls.append(deepcopy(body))
                        if drop:available[0]=False
                        return {'status':'completed','output':[{'type':'message','role':'assistant',
                            'content':[{'type':'output_text','text':answer}]}],
                            'usage':{'input_tokens':3,'output_tokens':2}}
                    with patch('app.siwc_login.Session',return_value=session), \
                            patch.object(DeepSeekClient,'_call',side_effect=transport), \
                            patch.object(app,'approve_dialog',side_effect=lambda n,a:approvals.append(a) or True):
                        rid=app.submit_policy_memory_request(scope=scope,prompt='explicit synthetic task',review_source=source)
                        finish()
                    run=app.store.read()['runs'][rid]
                    self.assertEqual(run['state'],state)
                    self.assertEqual(run['memory_review']['status'],status)
                    self.assertEqual((run['requests'],run['input_tokens'],run['output_tokens']),(1,3,2))
                    self.assertEqual(run['last_answer'],answer)
                    self.assertEqual(app.book.history(cid),history)
                    body=json.dumps(calls[-1])
                    for excluded in (fact['run_id'],fact['result_sha256'],ident,pid,account,rev,
                                     'sk-syntheticfixture','private previous input','private previous output'):
                        self.assertNotIn(excluded,body)
                    self.assertNotIn('tools',calls[-1])
                    self.assertEqual(calls[-1]['max_output_tokens'],1024)
                    self.assertEqual(approvals[-1]['request'],{'provider':'DeepSeek','model':'deepseek-flash',
                        'paid':True,'body':calls[-1]})
                    self.assertTrue(approvals[-1]['paid'])
                self.assertEqual(len(calls),4)
                self.assertEqual(len(approvals),4)
                totals=list(app.ledger.totals().values())
                self.assertEqual(len(totals),1)
                self.assertEqual((totals[0]['requests'],totals[0]['input_tokens'],totals[0]['output_tokens']),(4,12,8))
                available[0]=True
                def revoke(n,a):
                    available[0]=False;return True
                def switch(n,a):
                    app.deepseek_key='sk-otherfixture';return True
                for reject,reason in ((lambda *_:False,'MEMORY_POLICY_DENIED'),
                                      (revoke,'MEMORY_REVIEW_EVIDENCE_CHANGED'),
                                      (switch,'MEMORY_POLICY_CREDENTIAL')):
                    available[0]=True;app.deepseek_key='sk-syntheticfixture'
                    with patch('app.siwc_login.Session',return_value=session), \
                            patch.object(DeepSeekClient,'_call') as infer, \
                            patch.object(app,'approve_dialog',side_effect=reject), \
                            patch('app.foundation_ui.messagebox.showerror'):
                        rid=app.submit_policy_memory_request(scope=scope,prompt='explicit synthetic task',review_source=source)
                        finish()
                        infer.assert_not_called()
                    run=app.store.read()['runs'][rid]
                    self.assertEqual(run['requests'],0)
                    self.assertEqual(run['state'],'needs_review')
                    self.assertEqual(run['error'],reason)
                self.assertEqual(list(app.ledger.totals().values())[0]['requests'],4)
                self.assertEqual(app.book.history(cid),history)
                app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass

    def test_gui_send_stream_save_and_finite_completion(self):
        import tkinter as tk
        from app.foundation_ui import FoundationApp
        root=tk.Tk();root.withdraw()
        errors=[]
        try:
            v=Vault();h=Vault();app=FoundationApp(root,v,h);root.update()
            app.book=ConversationBook(h,'fixture');cid=app.book.create('送信試験')
            app.catalog=[{'slug':'fixture','display_name':'Synthetic model'}]
            app.model['values']=['Synthetic model'];app.model.current(0)
            app.reload_sessions();app.prompt.insert('1.0','hello')
            async def fake_turn(*args,**kwargs):
                kwargs['before_request']();kwargs['on_delta']('保存しました')
                kwargs['on_response']({'usage':{'input_tokens':2,'output_tokens':3}})
                return '保存しました [DONE]'
            with patch('app.foundation_ui.live_turn',fake_turn),patch('app.foundation_ui.messagebox.askyesno',return_value=True),patch('app.foundation_ui.messagebox.showerror',side_effect=lambda *x,**_:errors.append(x)):
                app._send_prompt()
                deadline=time.monotonic()+5
                while app.scheduler.jobs and time.monotonic()<deadline:root.update();time.sleep(.01)
                app.poll();root.update()
                self.assertFalse(errors,errors)
                self.assertEqual(len(app.book.history(cid)),2)
                run=next(iter(app.store.read()['runs'].values()))
                self.assertEqual(run['state'],'completed');self.assertEqual(run['requests'],1)
                self.assertNotIn('[DONE]',app.transcript.get('1.0','end'))
                app.close()
        finally:
            try:root.destroy()
            except tk.TclError:pass

if __name__=='__main__':unittest.main()
