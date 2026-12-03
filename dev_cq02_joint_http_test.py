"""One finite cross-repository G4 fixture: Hub HTTP client -> independent Lab
Host/ListenerLifecycle -> independent dispatcher -> actual synthetic kernel
and SQLite. Only the grant, key, kernel setup and model judgments are fixture
inputs; the candidate host is not wired to the installed desktop.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from app import hlt_local as legacy
from app import hlt_v2_codec as codec
from app import hlt_v2_client as client
from app import hlt_v2_contract as control
from app import hlt_v2_provider as provider
from app.foundation_store import Store
from dev_cq02_g3_test import FileFixtureVault

LAB=os.environ.get("CHAPPY_HLT_LAB")


@unittest.skipUnless(LAB,"pinned independent Lab candidate required")
class JointHTTP(unittest.TestCase):
    def test_rcv01_unsigned_bundle_review(self):
        import ast,importlib.util
        root=Path(__file__).resolve().parent
        spec=importlib.util.spec_from_file_location("hub_rcv_review",root/"scripts/bundle_hlt.py")
        bundle=importlib.util.module_from_spec(spec);spec.loader.exec_module(bundle)
        path=root/"app/integrated_ui.py"
        before=path.read_bytes()
        candidate=bundle.unsigned_rcv01_review_source()
        tree=ast.parse(candidate)
        source=next(n for n in tree.body if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=="HLT_SOURCES" for t in n.targets))
        sources=ast.literal_eval(source.value)
        self.assertEqual(sources["v2_rcv_manifest"],(root/"app/hlt_v2_rcv_manifest.py").read_text(encoding="utf-8"))
        self.assertEqual(set(sources),set(bundle.NAMES)|{"v2_rcv_manifest"})
        self.assertEqual(path.read_bytes(),before)
        self.assertIn("('v2_rcv_manifest','app.hlt_v2_rcv_manifest')",candidate)
        print("RCV01_HUB_UNSIGNED_BUNDLE_REVIEW PASS exact reviewed source current distribution unchanged",flush=True)

    def test_rcv01_local_close_preserves_hold(self):
        import ast,importlib.util
        from types import SimpleNamespace as NS
        from app.foundation_runtime import Scheduler
        from app import hlt_v2_rcv_manifest as manifest
        root=Path(__file__).resolve().parent
        spec=importlib.util.spec_from_file_location("hub_rcv_close_review",root/"scripts/bundle_hlt.py")
        bundle=importlib.util.module_from_spec(spec);spec.loader.exec_module(bundle)
        candidate=bundle.unsigned_rcv01_review_source()
        tree=ast.parse(candidate)
        sources=ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=="HLT_SOURCES" for t in n.targets)))
        ns={"__name__":"review_close_desktop"}
        exec(compile(sources["desktop"],"<review-close-desktop>","exec"),ns)
        key="rcv01_local_close_hold_review_v1"
        child=dict(profile_sha256=codec.PROFILE_SHA256,pairing_id="a"*32,
            session_id="b"*32,contract_sha256="c"*64)
        with tempfile.TemporaryDirectory() as td:
            for phase in ("WAITING_OWNER","WAITING_ACK","RUNNING_REVIEW","HOLD_REVIEW"):
                with self.subTest(phase=phase):
                    path=Path(td)/(phase+".json")
                    store=Store(FileFixtureVault(path))
                    scheduler=Scheduler()
                    owner=NS(store=store,scheduler=scheduler,busy=False,lab_open=False)
                    link=ns["DesktopLink"](owner,legacy)
                    review=manifest.RecoveryActivationReview(store,Path(td),
                        dict(evidence=dict(parent_use_sha256="d"*64),candidate=dict(child=child)),
                        owner_consent={},pairing=None,now=lambda:1)
                    review.state=phase
                    link.recovery_review=review
                    if phase=="RUNNING_REVIEW":
                        from app.foundation_runtime import Runtime,Budget,Control
                        rt=Runtime(store,"fixture","fixture",Budget(tokens=1,requests=1),Control())
                        review.scheduler=scheduler
                        review.scheduled_controller=NS(rt=rt)
                        scheduler.jobs[rt.id]=(rt,lambda:None,None)
                    link.shutdown()
                    self.assertEqual(review.state,"HOLD_REVIEW")
                    if phase=="RUNNING_REVIEW":
                        self.assertTrue(rt.control.stop.is_set())
                        self.assertEqual(link.close_disposition(),"WAIT")
                        self.assertNotIn(key,store.read())
                        scheduler.jobs.pop(rt.id)
                    self.assertEqual(link.close_disposition(),"READY")
                    saved=store.read()[key]
                    self.assertEqual(saved["remote_stop"],"UNVERIFIED")
                    self.assertFalse(saved["automatic_retry"])
                    self.assertTrue(link.busy())
                    self.assertEqual(review.state,"HOLD_REVIEW")
                    self.assertEqual(link.close_disposition(),"READY")
                    reopened=ns["DesktopLink"](NS(store=Store(FileFixtureVault(path)),
                        scheduler=Scheduler(),busy=False,lab_open=False),legacy)
                    self.assertTrue(reopened.busy())
                    self.assertIn("HOLD_REVIEW",reopened.poll(force=True))
                    reopened.shutdown()
                    self.assertEqual(reopened.close_disposition(),"READY")
                    self.assertEqual(store.read()[key],saved)
                    with self.assertRaises(Exception):
                        reopened.attach_recovery_review(review,approved=True)
        print("RCV01_LOCAL_CLOSE_HOLD PASS durable exclusion and local drain",flush=True)

    def test_rcv01_independent_manifest_candidates(self):
        sys.path[:0]=[str(Path(LAB)/"operations")]
        import runner_rcv01_manifest as lab
        from app import hlt_v2_rcv_manifest as hub
        parent=dict(profile_sha256=codec.PROFILE_SHA256,pairing_id="a"*32,
            session_id="b"*32,contract_sha256="c"*64)
        child=dict(parent,pairing_id="d"*32,session_id="e"*32,contract_sha256="f"*64)
        cp=dict(parent,schema=1,kind="LOCAL_CHECKPOINT_CANDIDATE",authority="NOT_ESTABLISHED",
            committed=9,common_prefix_sha256="1"*64,original_mutation_limit=40,saved_decisions=4,
            next_step=dict(kind="NEED_DECISION",cycle=1,stage="ANALYSIS",context_sha256="2"*64))
        budget=dict(policy="REPORTED_USAGE_STOP",issued=100,expires=1900,
            mutations_limit=40,judgments_limit=10,tokens_limit=30000,
            mutations_used=9,judgments_used=4,tokens_used=100,unknown_liability=False)
        common=dict(schema=1,committed=9,common_prefix_sha256="1"*64)
        kwargs=dict(common=common,provider_lineage_sha256="3"*64,kernel_sha256="4"*64,
                    storage_binding_sha256=None,budget=budget)
        e=hub.checkpoint_evidence(cp,**kwargs); peer=lab.checkpoint_evidence(cp,**kwargs)
        self.assertEqual(codec.canonical(e),codec.canonical(peer))
        args=dict(consent_sha256="5"*64,issued=200,expires=900,now=201,
            allowances=dict(mutations=31,judgments=6,tokens=29900),consumed_parent_ids=frozenset())
        a=hub.child_authorization(e,child,**args)
        self.assertEqual(codec.canonical(a),codec.canonical(lab.child_authorization(peer,child,**args)))
        self.assertEqual(a["authority"],"NOT_ESTABLISHED")
        for changes in (dict(expires=1901),dict(now=1900),
                dict(allowances=dict(mutations=32,judgments=6,tokens=29900)),
                dict(consumed_parent_ids=frozenset({e["parent_use_sha256"]}))):
            with self.assertRaises(provider.BudgetError):
                hub.child_authorization(e,dict(child,session_id="9"*32),**dict(args,**changes))
            with self.assertRaises(ValueError):
                lab.child_authorization(peer,dict(child,session_id="9"*32),**dict(args,**changes))
        with self.assertRaises(provider.BudgetError):
            hub.checkpoint_evidence(cp,**dict(kwargs,budget=dict(budget,unknown_liability=True)))
        for change in (dict(checkpoint_sha256="invalid"),dict(storage_binding_sha256=True),
                dict(common=dict(common,committed=8))):
            with self.assertRaisesRegex(provider.BudgetError,"EVIDENCE_VALUES"):
                hub.child_authorization(dict(e,**change),child,**args)
            with self.assertRaisesRegex(ValueError,"EVIDENCE_VALUES"):
                lab.child_authorization(dict(peer,**change),child,**args)
        for candidate_codec,error in ((hub,provider.BudgetError),(lab,ValueError)):
            with self.assertRaisesRegex(error,"STRICT_OVERSHOOT"):
                candidate_codec.checkpoint_evidence(cp,**dict(kwargs,budget=dict(
                    budget,policy="STRICT_PRE_SEND_TOTAL",tokens_used=30001)))
            exhausted=candidate_codec.checkpoint_evidence(cp,**dict(kwargs,budget=dict(
                budget,tokens_used=30001)))
            self.assertEqual(exhausted["remaining"]["tokens"],0)
        # Explicit v2, with unchanged v1 evidence/authorization bytes and
        # stable parent consumption identity across schema versions.
        v1_before=codec.canonical(e),codec.canonical(a)
        b2=dict(budget,reservations_limit=11,reservations_used=4)
        e2=hub.checkpoint_evidence(cp,**dict(kwargs,budget=b2,schema=2))
        p2=lab.checkpoint_evidence(cp,**dict(kwargs,budget=b2,schema=2))
        self.assertEqual(codec.canonical(e2),codec.canonical(p2))
        self.assertEqual(e2["parent_use_sha256"],e["parent_use_sha256"])
        self.assertEqual(e2["remaining"]["reservations"],7)
        args2=dict(args,allowances=dict(args["allowances"],reservations=6))
        a2=hub.child_authorization(e2,child,**args2)
        self.assertEqual(codec.canonical(a2),codec.canonical(lab.child_authorization(p2,child,**args2)))
        self.assertNotEqual(a2["checkpoint_evidence_sha256"],a["checkpoint_evidence_sha256"])
        self.assertEqual((codec.canonical(hub.checkpoint_evidence(cp,**kwargs)),
                          codec.canonical(hub.child_authorization(e,child,**args))),v1_before)
        for candidate_codec,error in ((hub,provider.BudgetError),(lab,ValueError)):
            for bad in (dict(b2,reservations_limit=10),dict(b2,reservations_used=5),
                        dict(b2,reservations_used=True),dict(b2,unknown_liability=True),
                        dict(b2,judgments_used=5,reservations_used=5)):
                with self.assertRaises(error):
                    candidate_codec.checkpoint_evidence(cp,**dict(kwargs,budget=bad,schema=2))
            with self.assertRaises(error):
                candidate_codec.checkpoint_evidence(cp,**dict(kwargs,budget=b2))
            with self.assertRaises(error):
                candidate_codec.child_authorization(dict(e2,schema=1),child,**args2)
            with self.assertRaises(error):
                candidate_codec.child_authorization(e2,child,**args)
            with self.assertRaisesRegex(error,"RESERVATION_ALLOWANCE"):
                candidate_codec.child_authorization(e2,child,**dict(args2,
                    allowances=dict(args2["allowances"],reservations=7)))
            for ev,opts in ((e,args),(e2,args2)):
                with self.assertRaisesRegex(error,"PARENT_CONSUMED"):
                    candidate_codec.child_authorization(ev,dict(child,session_id="9"*32),
                        **dict(opts,consumed_parent_ids=frozenset({e["parent_use_sha256"]})))
        # Compare the actual persistent HOLD records, not just candidates.
        for ev,opts in ((e,args),(e2,args2)):
            with tempfile.TemporaryDirectory() as tmp:
                store=Store(FileFixtureVault(Path(tmp)/"vclaim.json"))
                claim_opts={k:v for k,v in opts.items() if k!="consumed_parent_ids"}
                record=hub.fixture_claim(store,ev,child,**claim_opts)
                peer_record=lab.fixture_claim_record({},ev,child,**claim_opts)
                self.assertEqual({k:v for k,v in record.items() if k!="authority"},peer_record)
                other,other_opts=(e2,args2) if ev["schema"]==1 else (e,args)
                with self.assertRaisesRegex(provider.BudgetError,"PARENT_CONSUMED"):
                    hub.fixture_claim(store,other,child,
                        **{k:v for k,v in other_opts.items() if k!="consumed_parent_ids"})
        print("RCV01_MANIFEST_V2 PASS independent bytes reservation limits cross-version HOLD no downgrade",flush=True)
        proof_args=dict(key=b"f"*32,role="HUB",challenge="a"*32,now=201,
            consumed_parent_ids=frozenset())
        signed=hub.fixture_child_proof(e2,a2,**proof_args)
        verified=hub.verify_fixture_child_proof(signed,e2,a2,**proof_args)
        self.assertEqual(verified["authority"],"NOT_ESTABLISHED")
        self.assertFalse(verified["automatic_retry"])
        for changed in (dict(key=b"x"*32),dict(role="LAB"),dict(challenge="b"*32),
                        dict(now=900),dict(consumed_parent_ids=frozenset({e2["parent_use_sha256"]}))):
            with self.assertRaises(provider.BudgetError):
                hub.verify_fixture_child_proof(signed,e2,a2,**dict(proof_args,**changed))
        for changed in (dict(mac="0"*64),dict(body=dict(signed["body"],role="LAB")),
                        dict(body=dict(signed["body"],candidate_sha256="0"*64))):
            with self.assertRaisesRegex(provider.BudgetError,"RCV_PROOF_MISMATCH"):
                hub.verify_fixture_child_proof(dict(signed,**changed),e2,a2,**proof_args)
        with self.assertRaises(provider.BudgetError):
            hub.verify_fixture_child_proof(signed,e2,dict(a2,authority="GRANTED"),**proof_args)
        with self.assertRaises(provider.BudgetError):
            hub.verify_fixture_child_proof(signed,e,a,**proof_args)
        print("RCV01_CHILD_PROOF_FIXTURE PASS role challenge key candidate expiry consumed parent refusal no authority",flush=True)
        for role,challenge in (("HUB","a"*32),("LAB","b"*32)):
            opts=dict(proof_args,role=role,challenge=challenge)
            left=hub.fixture_child_proof(e2,a2,**opts)
            right=lab.fixture_child_proof(p2,a2,**opts)
            self.assertEqual(codec.canonical(left),codec.canonical(right))
            self.assertEqual(hub.verify_fixture_child_proof(right,e2,a2,**opts),
                             lab.verify_fixture_child_proof(left,p2,a2,**opts))
            for peer,proof,ev,error in ((hub,right,e2,provider.BudgetError),(lab,left,p2,ValueError)):
                for changed in (dict(key=b"x"*32),dict(role="LAB" if role=="HUB" else "HUB"),
                                dict(challenge="c"*32),dict(now=900),
                                dict(consumed_parent_ids=frozenset({e2["parent_use_sha256"]}))):
                    with self.assertRaises(error):
                        peer.verify_fixture_child_proof(proof,ev,a2,**dict(opts,**changed))
        print("RCV01_MUTUAL_PROOF_MATCH PASS independent HUB and LAB canonical MAC bytes cross verification",flush=True)
        # Fresh random challenges are durably bound to one candidate. Both
        # proofs must pass before the same Store transaction records HOLD.
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"atomic-proof.json"
            store=Store(FileFixtureVault(path))
            issued=hub.fixture_issue_challenges(store,e2,a2,now=201)
            self.assertNotEqual(issued["hub_challenge"],issued["lab_challenge"])
            self.assertEqual(issued["expires"],261)
            before=store.read()
            with self.assertRaisesRegex(provider.BudgetError,"ALREADY_ISSUED"):
                hub.fixture_issue_challenges(store,e2,a2,now=202)
            self.assertEqual(store.read(),before)
            hp=hub.fixture_child_proof(e2,a2,**dict(proof_args,
                role="HUB",challenge=issued["hub_challenge"]))
            lp=lab.fixture_child_proof(p2,a2,**dict(proof_args,
                role="LAB",challenge=issued["lab_challenge"]))
            accept=dict(key=proof_args["key"],hub_proof=hp,lab_proof=lp,now=202)
            for changes in (dict(lab_proof=hp),dict(key=b"x"*32),dict(now=261)):
                with self.assertRaises(provider.BudgetError):
                    hub.fixture_verify_and_hold(store,e2,a2,**dict(accept,**changes))
                self.assertEqual(store.read(),before)
            # Inject failure after transaction action but before save.
            class BeforeSaveFailure:
                def change(self,action):
                    data=store.read()
                    action(data)
                    raise OSError("fixture before save")
            with self.assertRaises(OSError):
                hub.fixture_verify_and_hold(BeforeSaveFailure(),e2,a2,**accept)
            self.assertEqual(store.read(),before)
            hold=hub.fixture_verify_and_hold(store,e2,a2,**accept)
            self.assertEqual(hold["authority"],"NOT_ESTABLISHED")
            reopened=Store(FileFixtureVault(path));saved=reopened.read()
            self.assertEqual(saved[hub.FIXTURE_CHALLENGES][e2["parent_use_sha256"]]["state"],"CONSUMED")
            self.assertEqual(len(saved[hub.FIXTURE_CLAIMS]),1)
            with self.assertRaisesRegex(provider.BudgetError,"CHALLENGE_UNAVAILABLE"):
                hub.fixture_verify_and_hold(reopened,e2,a2,**accept)
            self.assertEqual(reopened.read(),saved)
        print("RCV01_ATOMIC_PROOF_HOLD PASS distinct finite challenges verify both consume and HOLD same transaction no authority",flush=True)
        # Pre-send gate over the existing reservation schema, independently
        # reconciled parent evidence and candidate-local allowance. No send.
        b=e2["budget"]
        parent_proof=dict(provider_lineage_sha256=e2["provider_lineage_sha256"],
            budget={k:v for k,v in b.items() if k not in ("reservations_limit","reservations_used")},
            reservations_limit=b["reservations_limit"],reservations_used=b["reservations_used"])
        run=dict(id="a"*32,hlt_v2_memory_binding=dict(journal=a2["child"]),
            provider_budget_policy=b["policy"],requests=0,input_tokens=0,output_tokens=0,usage_missing=0)
        state=dict(runs={run["id"]:run},**{provider.ROOT:{}})
        kw=dict(parent_proof=parent_proof,state=state,run=run,committed_judgments=0,now=201)
        if b["policy"]=="STRICT_PRE_SEND_TOTAL":
            kw["requested_token_bound"]=1
        result=hub.child_budget_gate(e2,a2,**kw)
        self.assertEqual(result["authority"],"NOT_ESTABLISHED")
        self.assertEqual(result["cumulative_tokens"],b["tokens_used"])
        self.assertEqual(result["remaining_reservations"],a2["allowances"]["reservations"])
        import copy
        for status in ("PENDING","UNKNOWN","BOUND_VIOLATION"):
            bad=copy.deepcopy(state);bad[provider.ROOT]["x"]=dict(state=status)
            with self.assertRaisesRegex(provider.BudgetError,"RCV_CHILD_UNKNOWN_OR_BUSY"):
                hub.child_budget_gate(e2,a2,**dict(kw,state=bad))
        bad=copy.deepcopy(state)
        bad["runs"][run["id"]]["requests"]=1
        with self.assertRaisesRegex(provider.BudgetError,"RCV_CHILD_ACCOUNTING_MISMATCH"):
            hub.child_budget_gate(e2,a2,**dict(kw,state=bad,run=bad["runs"][run["id"]]))
        with self.assertRaisesRegex(provider.BudgetError,"RCV_CHILD_PARENT_ACCOUNTING"):
            hub.child_budget_gate(e2,a2,**dict(kw,parent_proof=dict(parent_proof,reservations_used=0)))
        with self.assertRaises(provider.BudgetError):
            hub.child_budget_gate(e2,a2,**dict(kw,now=a2["expires"]))
        print("RCV01_CHILD_BUDGET_GATE PASS parent lineage child reservation uncertainty cumulative caps no authority",flush=True)




        from concurrent.futures import ThreadPoolExecutor
        claim_args={k:v for k,v in args.items() if k!="consumed_parent_ids"}
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"claims.json"
            def compete(c):
                try:
                    return hub.fixture_claim(Store(FileFixtureVault(path)),e,c,**claim_args)
                except provider.BudgetError as exc:
                    return str(exc)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(compete,[child,dict(child,session_id="9"*32)]))
            records=[x for x in results if type(x) is dict]
            self.assertEqual(len(records),1)
            self.assertEqual(records[0]["state"],"HOLD_REVIEW")
            self.assertEqual(records[0]["authority"],"NOT_ESTABLISHED")
            self.assertIn("RCV_MANIFEST_PARENT_CONSUMED",str(results))
            reopened=Store(FileFixtureVault(path))
            before=reopened.read()
            self.assertEqual(len(before[hub.FIXTURE_CLAIMS]),1)
            # Simulated loss of acknowledgement: no effects, no release.
            with self.assertRaisesRegex(provider.BudgetError,"PARENT_CONSUMED"):
                hub.fixture_claim(reopened,e,child,**claim_args)
            self.assertEqual(reopened.read(),before)
            reopened.change(lambda d:d[hub.FIXTURE_CLAIMS][e["parent_use_sha256"]].update(state="CLEARED"))
            with self.assertRaisesRegex(provider.BudgetError,"RCV_FIXTURE_CLAIMS"):
                hub.fixture_claim(reopened,e,child,**claim_args)

        # Shared disposable database only: independent Python processes, each
        # using its own codec and SQLite transaction. Never a product DB.
        import sqlite3,subprocess
        from contextlib import closing
        worker=r'''
import json,os,sqlite3,sys
from pathlib import Path
from app import hlt_v2_rcv_manifest as hub
from app.hlt_v2_provider import BudgetError
sys.path.insert(0,str(Path(os.environ["CHAPPY_HLT_LAB"])/"operations"))
import runner_rcv01_manifest as lab
path,role,mode=sys.argv[1:]
e,c,args=json.load(sys.stdin)
db=sqlite3.connect(path,timeout=15,isolation_level=None)
db.execute("PRAGMA synchronous=FULL")
def transact(action):
    db.execute("BEGIN IMMEDIATE")
    try:
        rows={k:json.loads(v) for k,v in db.execute("SELECT parent,raw FROM claims")}
        record=action(rows)
        db.execute("INSERT INTO claims VALUES (?,?)",
            (record["parent_use_sha256"],hub.codec.canonical(record)))
        if mode=="before_commit":os._exit(71)
        db.commit()
        if mode=="after_commit":os._exit(72)
        return record
    except BaseException:
        db.rollback()
        raise
class FixtureStore:
    def change(self,action):
        def apply(rows):
            result=action({hub.FIXTURE_CLAIMS:rows})
            return {k:v for k,v in result.items() if k!="authority"}
        return transact(apply)
try:
    if role=="hub":record=hub.fixture_claim(FixtureStore(),e,c,**args)
    else:record=transact(lambda rows:lab.fixture_claim_record(rows,e,c,**args))
    print(json.dumps(record))
except (ValueError,BudgetError) as exc:
    if "PARENT_CONSUMED" not in str(exc):raise
    print("PARENT_CONSUMED")
finally:
    db.close()
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def database(name):
                path=root/name
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("CREATE TABLE claims(parent TEXT PRIMARY KEY,raw BLOB NOT NULL)")
                return path
            def start(path,role,c,mode="normal"):
                proc=subprocess.Popen([sys.executable,"-c",worker,str(path),role,mode],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    text=True,encoding="utf-8")
                return proc,json.dumps([e,c,claim_args])
            def finish(pair):
                proc,data=pair
                try:
                    out,err=proc.communicate(data,timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.communicate();raise
                return proc.returncode,out.strip(),err
            def read(path):
                with closing(sqlite3.connect(path)) as db:
                    return db.execute("SELECT raw FROM claims").fetchall()
            competing=dict(child,session_id="9"*32)
            path=database("race.sqlite3")
            first=start(path,"hub",child)
            second=start(path,"lab",competing)
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes=list(pool.map(finish,[first,second]))
            self.assertEqual([x[0] for x in outcomes],[0,0],outcomes)
            self.assertEqual(sum(x[1]=="PARENT_CONSUMED" for x in outcomes),1,outcomes)
            self.assertEqual(len(read(path)),1)
            saved_record=json.loads(read(path)[0][0])
            expected_records=[lab.fixture_claim_record({},e,c,**claim_args)
                              for c in (child,competing)]
            self.assertIn(saved_record,expected_records)
            for role in ("hub","lab"):
                path=database(role+"-crash.sqlite3")
                self.assertEqual(finish(start(path,role,child,"before_commit"))[0],71)
                self.assertEqual(read(path),[])
                other="lab" if role=="hub" else "hub"
                self.assertEqual(finish(start(path,other,competing,"after_commit"))[0],72)
                self.assertEqual(len(read(path)),1)
                before=read(path)
                for r,c in ((role,child),(other,competing)):
                    outcome=finish(start(path,r,c))
                    self.assertEqual(outcome[:2],(0,"PARENT_CONSUMED"),outcome)
                self.assertEqual(read(path),before)
            print("RCV01_CROSS_PROCESS_HOLD PASS independent processes precommit exit rollback postcommit exit hold",flush=True)
        print("RCV01_FIXTURE_CLAIM PASS competing threads reopen lost acknowledgement corruption hold",flush=True)
        print("RCV01_MANIFEST_MATCH PASS synthetic canonical evidence and child candidate no authority",flush=True)

    def test_two_cycles_actual_dispatch_and_sqlite(self):
        self._joint_fixture("normal")

    def test_exact_token_boundary_preserves_decision_without_next_tick(self):
        self._joint_fixture("exact")

    def test_reported_threshold_crossing_preserves_decision_without_next_tick(self):
        self._joint_fixture("reported")

    def test_reported_adapter_two_cycles_with_mocked_provider_http(self):
        self._joint_fixture("reported_normal")

    def test_fresh_reported_host_start_with_mocked_provider_http(self):
        self._joint_fixture("host_start")

    def test_fresh_trial_after_cancellation_actual_desktop_binding(self):
        self._desktop_trial(False)

    def test_rcv01_protected_closed_parent_preview(self):
        self._desktop_trial(True)

    def test_rcv01_protected_parent_full_fixture_completion(self):
        self._desktop_trial(True,full=True)

    def test_rcv01_install_attempt_failure_holds(self):
        self._desktop_trial(True,fail_install=True)

    def _desktop_trial(self,preview,*,full=False,fail_install=False):
        import socket
        from types import SimpleNamespace as NS
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq01_capacity_candidates as capacity
        import runner_hlt_v2_desktop as desktop
        import runner_hlt_v2_trials as trials
        import runner_hlt_v2_pairing as pairing
        import runner_hlt_v2_journal as journal
        import runner_hlt_v2_wire as recovery_wire
        import runner_synthetic_cycles as cycles
        import test_runner_zip_synthetic_cycles as fixture
        f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp();self.addCleanup(f.doCleanups)
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            crypto=lambda data,protect:data
            vault_factory=FileFixtureVault
            real_dpapi=full and os.name=="nt"
            if real_dpapi:
                # Reuse the exact existing Hub vault and signed Lab primitive.
                # Redirect paths BEFORE any read/write; never touch owner data.
                import importlib.util
                from dev_siwc_live_probe import WindowsVault
                spec=importlib.util.spec_from_file_location("joint_lab_windows_vault",
                    Path(LAB)/"operations/runner_dist/vault.py")
                lab_vault=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab_vault)
                crypto=lab_vault.dpapi
                def vault_factory(path):
                    v=WindowsVault();v.path=path.with_suffix(".dpapi")
                    return v
            owner=NS(path=str(base/"jobs.sqlite3"),busy=False,resident=False,
                parquet_busy=False,catalog_busy=False,folder_dialog=None,closing=False,
                saved_token="fixture-auth",token=NS(get=lambda:"fixture-auth"),
                runner_execution_lock=threading.Lock(),buttons=lambda:None)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            old_path=desktop.prepare_setup(owner,approved=True,port=port,crypto=crypto)
            version=json.loads((Path(LAB)/"operations/runner_release.json").read_text(encoding="utf-8"))["version"]
            runtime=dict(f.s,VERSION=version)
            old=desktop.DesktopBinding(owner,runtime,now=lambda:101,crypto=crypto)
            owner.hlt_link=old
            old.revoke_inactive(approved=True)
            self.assertEqual(trials.previous_closed(old.root,crypto=crypto),"SETUP_ONLY_CLOSED")
            snapshot=lambda root:{str(p.relative_to(root)):p.read_bytes()
                                  for p in root.rglob("*") if p.is_file()}
            before=snapshot(old.root)
            path=desktop.prepare_setup(owner,approved=True,port=port,crypto=crypto,fresh=True)
            self.assertEqual(path.parent,base/trials.TRIALS/"trial-01")
            self.assertEqual(path.name,old_path.name)
            fresh=desktop.DesktopBinding(owner,runtime,now=lambda:101,crypto=crypto)
            owner.hlt_link=fresh
            self.assertEqual(fresh.root,path.parent)
            self.assertEqual(trials.roots(base),(old.root,fresh.root))
            hs=Store(vault_factory(base/"hub.json"))
            hs.change(lambda state:state.setdefault("projects",{}).update(fixture={"root":str(base)}))
            p=client.import_protected_pairing(path,unprotect=lambda raw:crypto(raw,False))
            prior=client.import_protected_pairing(old_path,unprotect=lambda raw:crypto(raw,False))
            self.assertNotEqual(p.session_id,prior.session_id)
            self.assertNotEqual(p.pairing_id,prior.pairing_id)
            self.assertNotEqual(p.key,prior.key)
            try:
                fresh.start(approved=True)
                self.assertTrue(fresh.blocks_update())
                self.assertEqual(client.control_setup_mode(hs,p,"fixture"),"SETUP")
                out=client.exchange_control(hs,p,"fixture",mode="SETUP",
                    approved=True,allowed=lambda:True,now=lambda:101)
                self.assertEqual(out["state"],"CONTROL_CONFIRMED")
                self.assertEqual(fresh.control.read_binding()["contract_sha256"],out["contract_sha256"])
                self.assertFalse((fresh.root/desktop.EXECUTION_CONSENT).exists())
                self.assertFalse((fresh.root/journal.NAME).exists())
                self.assertFalse(hs.read().get(provider.EXECUTION_CONSENTS))
                with self.assertRaises(ValueError):
                    fresh.authorize_execution(f.f.record,approved=False)
                fresh.authorize_execution(f.session["queue_record"],approved=True,seconds=600)
                fresh.attach_existing(approved=True)
                self.assertEqual(client.fresh_execution_deadline(hs,p,"fixture",
                    allowed=lambda:True,now=lambda:101),701)
                self.assertTrue(fresh.execution_allowed())
                self.assertFalse(hs.read().get(provider.EXECUTION_CONSENTS))
                self.assertEqual(snapshot(old.root),before)
                self.assertEqual(f.computations,0)
                print("CQ02_FRESH_TRIAL PASS old_bytes_unchanged new_key new_contract explicit_lab_grant no_AI",flush=True)
                # Continue the very same freshly created trial through the
                # installed Hub host, without constructing a Runtime manually.
                from app.foundation_runtime import Control,Scheduler
                from app.collaboration_ledger import Ledger
                from app.siwc_login import Session
                from app.siwc_desktop_core import account_key
                from app.deepseek_provider import DeepSeekClient
                from unittest.mock import patch
                import time
                ledger=Ledger(vault_factory(base/"ledger.json"))
                ledger_lock=threading.RLock();scheduler=Scheduler()
                roles={stage:dict(provider="DeepSeek",model="deepseek-flash") if stage in ("CRITIQUE","REASSESS")
                       else dict(provider="GPT",model="fixture-gpt") for stage in legacy.STAGES}
                session=Session("fixture","subject","secret","id","refresh",
                    "resource.invoke chatgpt.tokens.use.direct",time.time()+300)
                ds=DeepSeekClient("sk-syntheticfixture")
                identity={"GPT":account_key(session),"DeepSeek":ds.account_identity()}
                provider_calls=[]
                original=provider.ReportedProviderDecision.__call__
                def mocked_transport(adapter,q,rt):
                    answer=f.answer(dict(state="NEED_DECISION",request=q,
                                         completed_cycles=q["cycle"]-1))
                    payload=answer["payload"]
                    if q["cycle"]==2 and q["stage"]=="PLAN":
                        prior_response=q["context"]["previous"]["response"]
                        for dest,src in (("question","next_question"),("method","next_method"),
                                ("expected_evidence","next_expected_evidence"),("stop_condition","next_stop_condition")):
                            payload[dest]=prior_response[src]
                    model=dict(payload);template=legacy.trading_lab_template(q)
                    if q["stage"]=="ANALYSIS":
                        model["numeric_claims"]=[dict(field=k,value=v,unit=legacy.HLT_MEASUREMENT_UNITS[k])
                                                 for k,v in template["observed"].items()]
                    response=dict(status="completed",output=[dict(type="message",role="assistant",
                        content=[dict(type="output_text",text=json.dumps(model,ensure_ascii=False))])],
                        usage=dict(input_tokens=10,output_tokens=15))
                    role=roles[q["stage"]];is_gpt=role["provider"]=="GPT"
                    opener="app.siwc_transport.build_opener" if is_gpt else "app.deepseek_provider.build_opener"
                    parser="app.siwc_transport.parse_http_response" if is_gpt else "app.deepseek_provider.parse_sse"
                    with patch(opener) as net,patch(parser,return_value=response):
                        net.return_value.open.return_value.__enter__.return_value.headers.get_content_type.return_value="text/event-stream"
                        assembled=original(adapter,q,rt)
                        self.assertEqual(net.return_value.open.call_count,1)
                        provider_calls.append(role["provider"])
                        return assembled
                def allowed():
                    if not preview:return True
                    saved=hs.read().get(client.NAMESPACE,{}).get(p.session_id,{})
                    return not any(t["result"] is not None and t["result"].get("stage")=="FIXED_COMPUTATION"
                        for t in saved.get("ticks",[]))
                kwargs=dict(allowed=allowed,roles=roles,provider_identity=identity,
                    current_identity=lambda:identity,catalog=[{"slug":"fixture-gpt"}],
                    session_for=lambda:session,deepseek_client=ds,capability_ready=lambda:True,
                    now=lambda:101)
                before_hub=hs.read()
                with self.assertRaises(provider.BudgetError):
                    provider.start_reported_host(hs,p,"fixture",scheduler,Control(),ledger,ledger_lock,
                        approved=False,**kwargs)
                self.assertEqual(hs.read(),before_hub)
                with patch.object(provider.ReportedProviderDecision,"__call__",mocked_transport):
                    rid=provider.start_reported_host(hs,p,"fixture",scheduler,Control(),ledger,ledger_lock,
                        approved=True,**kwargs)
                    until=time.monotonic()+60
                    while time.monotonic()<until:
                        with scheduler.lock:
                            if not scheduler.jobs:break
                        time.sleep(.02)
                    else:self.fail("fresh recovery host did not finish")
                state=hs.read();saved=state["runs"][rid]
                if preview:
                    from app import hlt_v2_rcv_manifest as manifest
                    import runner_rcv01_manifest as lab_manifest
                    import runner_rcv01_checkpoint_audit as recovery
                    import runner_hlt_v2_validators as validators
                    self.assertEqual(state[provider.EXECUTION_STOPS][p.session_id]["state"],"STOPPED")
                    self.assertTrue(state[provider.EXECUTION_CONSENTS][p.session_id]["revoked"])
                    self.assertTrue((fresh.root/cycles.REVOKED).exists())
                    self.assertEqual(f.computations,1)
                    self.assertFalse((fresh.root/desktop.SETUP_STOP).exists())
                    rt=validators.bind_runtime(f.s)
                    with self.assertRaises((ValueError,OSError)):
                        recovery.closed_parent_checkpoint(fresh,rt)
                    fresh.shutdown()
                    fresh.lifecycle._drain.join(timeout=15)
                    fresh.poll()
                    self.assertFalse(fresh.blocks_update())
                    closed_before=snapshot(fresh.root)
                    self.assertEqual(recovery.finalize_remote_setup_stop(fresh,rt,approved=True),"CLOSED")
                    closed_after=snapshot(fresh.root)
                    self.assertEqual(set(closed_after)-set(closed_before),{desktop.SETUP_STOP})
                    self.assertEqual(closed_before,{k:closed_after[k] for k in closed_before})
                    with owner.runner_execution_lock:
                        with self.assertRaisesRegex(ValueError,"RCV_PARENT_BUSY"):
                            recovery.closed_parent_checkpoint(fresh,rt)
                    local=recovery.closed_parent_checkpoint(fresh,rt)
                    self.assertEqual(local["state"],"CLOSED_PARENT_LOCAL_ONLY")
                    self.assertEqual(local["authority"],"NOT_ESTABLISHED")
                    self.assertEqual(local["storage_live_verification"],"NOT_BOUND")
                    common=provider.saved_common_prefix(state,saved)
                    cp=local["checkpoint"]
                    self.assertEqual(common["common_prefix_sha256"],cp["common_prefix_sha256"])
                    quota=manifest.local_budget_checkpoint(state,saved,ledger._rows()[1])
                    budget=dict(quota["budget"],reservations_limit=quota["reservations_limit"],
                        reservations_used=quota["reservations_used"])
                    self.assertEqual(budget["judgments_used"],cp["saved_decisions"])
                    self.assertEqual(budget["expires"],local["lab_expires"])
                    self.assertEqual(len(provider_calls),cp["saved_decisions"])
                    # Build evidence before allocating a fresh setup-only child.
                    kw=dict(common=common,provider_lineage_sha256=quota["provider_lineage_sha256"],
                        kernel_sha256="4"*64,storage_binding_sha256=local["storage_binding_sha256"],
                        budget=budget,schema=2)
                    e=manifest.checkpoint_evidence(cp,**kw)
                    self.assertEqual(codec.canonical(e),codec.canonical(lab_manifest.checkpoint_evidence(cp,**kw)))
                    # Preview must run while the original parent is current.
                    # A synthetic child identity is used for this first preview.
                    child=dict(profile_sha256=codec.PROFILE_SHA256,pairing_id="c"*32,
                        session_id="d"*32,contract_sha256="f"*64)
                    # Separate fresh experiment, never expand an issued candidate.
                    # The fixed synthetic reference needs 18 ticks and 8 decisions.
                    allowance=dict(mutations=18-cp["committed"],judgments=8-cp["saved_decisions"],
                        tokens=100,reservations=8-cp["saved_decisions"]) if full else dict(mutations=2,judgments=1,tokens=100,reservations=1)
                    opts=dict(consent_sha256="5"*64,issued=102,expires=699,now=103,
                        allowances=allowance,
                        consumed_parent_ids=frozenset())
                    auth=manifest.child_authorization(e,child,**opts)
                    child_session=dict(fresh.session,session_id=child["session_id"],issued=102,expires=699)
                    result=recovery.preview_child_baseline(fresh.root,rt,pairing_id=p.pairing_id,
                        session_id=p.session_id,contract_sha256=out["contract_sha256"],
                        evidence=e,candidate=auth,child_session=child_session,now=103)
                    self.assertEqual(result["next_step"]["stage"],"ANALYSIS")
                    self.assertEqual(result["minimum_next_mutations"],2)
                    self.assertTrue(result["fixed_result_reused"])
                    self.assertEqual(result["authority"],"NOT_ESTABLISHED")
                    self.assertEqual(snapshot(fresh.root),closed_after)
                    self.assertEqual(snapshot(old.root),before)
                    self.assertEqual(hs.read(),state)
                    self.assertEqual(f.computations,1)

                    # Offline proof comparison using a newly provisioned setup
                    # pairing; challenges remain fixture inputs, no live wire.
                    # Allocate an actual fresh setup-only pairing via the
                    # released trial flow, after the parent preview. No execution
                    # consent or inherited data is installed in this child.
                    child_path=desktop.prepare_setup(owner,approved=True,port=port,crypto=crypto,fresh=True)
                    child_link=desktop.DesktopBinding(owner,runtime,now=lambda:103,crypto=crypto)
                    owner.hlt_link=child_link
                    self.assertEqual(child_link.root,child_path.parent)
                    child_pair=client.import_protected_pairing(child_path,unprotect=lambda raw:crypto(raw,False))
                    child_record=pairing.load(child_link.root,crypto=crypto)
                    self.assertEqual(child_pair.key,bytes.fromhex(child_record["key_hex"]))
                    self.assertNotEqual(child_pair.key,p.key)
                    self.assertNotEqual(child_pair.session_id,p.session_id)
                    self.assertNotEqual(child_pair.pairing_id,p.pairing_id)
                    try:
                        child_link.start(approved=True)
                        self.assertEqual(client.control_setup_mode(hs,child_pair,"fixture"),"SETUP")
                        child_out=client.exchange_control(hs,child_pair,"fixture",mode="SETUP",
                            approved=True,allowed=lambda:True,now=lambda:103)
                        self.assertEqual(child_out["state"],"CONTROL_CONFIRMED")
                        child_sha=child_out["contract_sha256"]
                        self.assertEqual(child_link.control.read_binding()["contract_sha256"],child_sha)
                        self.assertNotEqual(child_sha,out["contract_sha256"])
                        child=dict(profile_sha256=codec.PROFILE_SHA256,pairing_id=child_pair.pairing_id,
                            session_id=child_pair.session_id,contract_sha256=child_sha)
                        self.assertFalse((child_link.root/desktop.EXECUTION_CONSENT).exists())
                        self.assertFalse((child_link.root/cycles.SESSION).exists())
                        self.assertFalse((child_link.root/journal.NAME).exists())
                    finally:
                        child_link.shutdown()
                        if child_link.lifecycle is not None:
                            child_link.lifecycle._drain.join(timeout=15);child_link.poll()
                    self.assertFalse(child_link.blocks_update())
                    self.assertEqual(snapshot(fresh.root),closed_after)
                    child_hub_state=hs.read()
                    self.assertNotIn(child_pair.session_id,child_hub_state.get(provider.EXECUTION_CONSENTS,{}))
                    self.assertNotIn(child_pair.session_id,child_hub_state.get(client.NAMESPACE,{}))
                    with self.assertRaisesRegex(provider.BudgetError,"RCV_OWNER_CONSENT_APPROVAL"):
                        manifest.recovery_consent_fixture(child_hub_state,saved,e,child,
                            issued=opts["issued"],expires=opts["expires"],allowances=opts["allowances"])
                    # Reconstruct from the real protected Store/ledger and
                    # freshly authenticated setup pin, not assembled GUI fields.
                    context_args=dict(parent_run_id=rid,prior_parent=local,child_pairing=child_pair,
                        kernel_sha256="4"*64,issued=opts["issued"],expires=opts["expires"],
                        allowances=opts["allowances"],now=103)
                    context=manifest.rebuild_recovery_context_review(hs,ledger,ledger_lock,**context_args)
                    self.assertEqual(context["evidence"],e)
                    self.assertEqual(context["child"],child)
                    self.assertEqual(context["authority"],"NOT_ESTABLISHED")
                    self.assertFalse(context["automatic_retry"])
                    self.assertEqual(hs.read(),child_hub_state)
                    with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTEXT_PARENT_EXPIRY"):
                        manifest.rebuild_recovery_context_review(hs,ledger,ledger_lock,
                            **dict(context_args,prior_parent=dict(local,lab_expires=0)))
                    with self.assertRaisesRegex(provider.BudgetError,"RCV_MANIFEST_EXPIRED_OR_CONSENT"):
                        manifest.rebuild_recovery_context_review(hs,ledger,ledger_lock,
                            **dict(context_args,now=opts["expires"]))
                    with self.assertRaisesRegex(provider.BudgetError,"RCV_MANIFEST_EXHAUSTED_OR_EXPANDED"):
                        manifest.rebuild_recovery_context_review(hs,ledger,ledger_lock,
                            **dict(context_args,allowances=dict(opts["allowances"],tokens=30001)))
                    self.assertEqual(hs.read(),child_hub_state)
                    print("RCV01_CONTEXT_REBUILD PASS protected history exact child pin bounds and no writes",flush=True)
                    owner_consent=manifest.recovery_consent_fixture(child_hub_state,saved,context["evidence"],
                        context["child"],issued=context["issued"],expires=context["expires"],
                        allowances=context["allowances"],approved=True)
                    opts=dict(opts,consent_sha256=owner_consent["sha256"])
                    auth=manifest.child_authorization(e,child,**opts)
                    peer_auth=lab_manifest.child_authorization(e,child,**opts)
                    self.assertEqual(codec.canonical(auth),codec.canonical(peer_auth))
                    # Revalidate the original immediately preceding parent
                    # under the common lock against the actual new identity.
                    child_session=dict(fresh.session,session_id=child["session_id"],
                        issued=opts["issued"],expires=opts["expires"])
                    child_before=snapshot(child_link.root)
                    preview_args=dict(prior_parent=local,evidence=e,candidate=auth,
                        child_session=child_session)
                    with owner.runner_execution_lock:
                        with self.assertRaisesRegex(ValueError,"RCV_CHILD_BUSY"):
                            recovery.preview_after_child_setup(child_link,rt,**preview_args)
                    actual_preview=recovery.preview_after_child_setup(child_link,rt,**preview_args)
                    self.assertEqual(actual_preview["state"],"SETUP_CHILD_PREVIEW_ONLY")
                    self.assertEqual(actual_preview["child"],child)
                    self.assertEqual(actual_preview["storage"],"NOT_BOUND")
                    self.assertEqual(actual_preview["authority"],"NOT_ESTABLISHED")
                    self.assertEqual(actual_preview["preview"]["next_step"],result["next_step"])
                    self.assertTrue(actual_preview["preview"]["fixed_result_reused"])
                    self.assertEqual(actual_preview["preview"]["minimum_next_mutations"],2)
                    with self.assertRaisesRegex(ValueError,"RCV_CHILD_PARENT_CHANGED"):
                        recovery.preview_after_child_setup(child_link,rt,
                            **dict(preview_args,prior_parent=dict(local,lab_expires=0)))
                    with self.assertRaisesRegex(ValueError,"RCV_CHILD_IDENTITY"):
                        recovery.preview_after_child_setup(child_link,rt,
                            **dict(preview_args,candidate=dict(auth,child=dict(child,session_id=p.session_id))))
                    self.assertEqual(snapshot(fresh.root),closed_after)
                    self.assertEqual(snapshot(child_link.root),child_before)
                    self.assertEqual(hs.read(),child_hub_state)
                    print("RCV01_ACTUAL_CHILD_REPREVIEW_JOINT PASS independent original quota actual child common lock old bytes unchanged",flush=True)
                    # Use the verified new pairing and transaction fixture
                    # together, with finite random challenges, not fixed ones.
                    claim_store=Store(vault_factory(base/"rcv-claim-fixture.json"))
                    issued=manifest.fixture_issue_challenges(claim_store,e,auth,now=103)
                    expected_challenge=lab_manifest.fixture_challenge_record({}, {},e,peer_auth,
                        hub_challenge=issued["hub_challenge"],lab_challenge=issued["lab_challenge"],now=103)
                    self.assertEqual({k:v for k,v in issued.items() if k!="authority"},expected_challenge)
                    proofs=[]
                    for role,signer,verifier,challenge in (
                            ("HUB",manifest,lab_manifest,issued["hub_challenge"]),
                            ("LAB",lab_manifest,manifest,issued["lab_challenge"])):
                        proof_args=dict(key=child_pair.key,role=role,challenge=challenge,
                            now=103,consumed_parent_ids=frozenset())
                        proof=signer.fixture_child_proof(e,auth,**proof_args)
                        self.assertEqual(verifier.verify_fixture_child_proof(proof,e,peer_auth,**proof_args),
                            dict(state="PROOF_MATCH_FIXTURE_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                        proofs.append((verifier,proof,proof_args))
                    # A separate disposable claim store, not either live
                    # parent's state. A successful proof does not grant work.
                    claim_opts={k:v for k,v in opts.items() if k!="consumed_parent_ids"}
                    hold=manifest.fixture_verify_and_hold(claim_store,e,auth,key=child_pair.key,
                        hub_proof=proofs[0][1],lab_proof=proofs[1][1],now=103)
                    self.assertEqual(hold["state"],"HOLD_REVIEW")
                    self.assertEqual(hold["authority"],"NOT_ESTABLISHED")
                    self.assertEqual({k:v for k,v in hold.items() if k!="authority"},
                        lab_manifest.fixture_claim_record({},e,child,**claim_opts))
                    persisted=claim_store.read()
                    peer_consumed,peer_hold=lab_manifest.fixture_verify_hold_records(
                        {e["parent_use_sha256"]:expected_challenge},{},e,peer_auth,
                        key=child_pair.key,hub_proof=proofs[0][1],lab_proof=proofs[1][1],now=103)
                    self.assertEqual(codec.canonical(peer_consumed),
                        codec.canonical(persisted[manifest.FIXTURE_CHALLENGES][e["parent_use_sha256"]]))
                    self.assertEqual(codec.canonical(peer_hold),
                        codec.canonical(persisted[manifest.FIXTURE_CLAIMS][e["parent_use_sha256"]]))
                    print("RCV01_ATOMIC_RECORD_MATCH PASS independent challenge and HOLD bytes",flush=True)
                    consumed=frozenset(persisted[manifest.FIXTURE_CLAIMS])
                    for verifier,proof,proof_args in proofs:
                        with self.assertRaisesRegex(ValueError,"PARENT_CONSUMED"):
                            verifier.verify_fixture_child_proof(proof,e,auth,
                                **dict(proof_args,consumed_parent_ids=consumed))
                    self.assertEqual(claim_store.read(),persisted)
                    self.assertEqual(persisted[manifest.FIXTURE_CHALLENGES][e["parent_use_sha256"]]["state"],"CONSUMED")
                    with self.assertRaisesRegex(provider.BudgetError,"CHALLENGE_UNAVAILABLE"):
                        manifest.fixture_verify_and_hold(claim_store,e,auth,key=child_pair.key,
                            hub_proof=proofs[0][1],lab_proof=proofs[1][1],now=103)
                    self.assertEqual(claim_store.read(),persisted)
                    self.assertEqual(snapshot(child_link.root),child_before)
                    self.assertEqual(snapshot(fresh.root),closed_after)
                    self.assertEqual(hs.read(),child_hub_state)
                    self.assertEqual(f.computations,1)
                    self.assertFalse((child_link.root/desktop.EXECUTION_CONSENT).exists())
                    self.assertFalse((child_link.root/cycles.SESSION).exists())
                    self.assertFalse((child_link.root/journal.NAME).exists())
                    # Stage only the verified logical bytes in a disposable
                    # directory outside both trial roots. This is not an import
                    # protocol: no old credentials, journal, session or grant.
                    import hashlib
                    import runner_hlt_v2_plan as planner
                    from runner_hlt_v2_records import RecordIO
                    parent_records=RecordIO(fresh.root).snapshot()
                    allowed_hashes=cp["inheritable_records"]
                    inherited={name:parent_records[name] for name in allowed_hashes}
                    self.assertEqual({n:hashlib.sha256(raw).hexdigest()
                        for n,raw in inherited.items()},allowed_hashes)
                    self.assertNotIn(cycles.SESSION,inherited)
                    self.assertNotIn(cycles.REVOKED,inherited)
                    self.assertNotIn("synthetic_cycle_terminal.local.json",inherited)
                    self.assertEqual(planner.snapshot_digest(dict(inherited,**{
                        cycles.SESSION:codec.canonical(child_session)})),
                        actual_preview["preview"]["baseline_sha256"])
                    stage_header=dict(schema=1,purpose="RCV01_DISPOSABLE_STAGE_FIXTURE",
                        authority="NOT_ESTABLISHED",parent_use_sha256=e["parent_use_sha256"],
                        candidate_sha256=peer_hold["child_candidate_sha256"],
                        hold_sha256=peer_hold["record_sha256"],
                        records=allowed_hashes,baseline_sha256=actual_preview["preview"]["baseline_sha256"])
                    # Preserve the detailed stage/failure regression in
                    # short trials. The full trial uses the single Lab command.
                    from contextlib import contextmanager
                    from copy import deepcopy
                    import secrets
                    from app.foundation_runtime import Budget,Runtime
                    from app import hlt_v2_contract as rc_contract
                    from runner_job_controller import _read
                    def forbidden_compute():raise AssertionError("inherited compute repeated")
                    replay_rt=dict(rt,pilot_compare=forbidden_compute)
                    command=None
                    if not full:
                        # Use the independent Lab-owned stage implementation,
                        # not a second Hub-local copy implementation.
                        stage_args=dict(preview_args,challenge=peer_consumed,hold=peer_hold)
                        with owner.runner_execution_lock:
                            with self.assertRaisesRegex(ValueError,"RCV_CHILD_BUSY"):
                                recovery.stage_child_fixture(child_link,rt,**stage_args)
                        actual_header=recovery.stage_child_fixture(child_link,rt,**stage_args)
                        self.assertEqual(codec.canonical(actual_header),codec.canonical(stage_header))
                        stage=base/recovery.STAGE_FOLDER
                        def inspect_stage():
                            return recovery.inspect_stage_fixture(stage,stage_header,child_session)
                        with self.assertRaisesRegex(ValueError,"RCV_STAGE_EXISTS"):
                            recovery.stage_child_fixture(child_link,rt,**stage_args)
                        verified=inspect_stage()
                        self.assertEqual(verified,inherited)
                        self.assertIn("synthetic_cycle_fixture.local.json",verified)
                        # Lab is the authoritative writer; Hub compares the exact
                        # durable row independently and never promotes HOLD to grant.
                        recovery.provision_activation_registry_fixture(base,approved=True)
                        intent_args=dict(stage_args,header=actual_header,approved=True)
                        activation=recovery.reserve_activation_intent_fixture(child_link,rt,**intent_args)
                        durable=recovery.read_activation_intent_fixture(base,e["parent_use_sha256"])
                        self.assertEqual(activation,durable)
                        anchor=base/recovery.ACTIVATION_ANCHOR_FIXTURE
                        self.assertTrue(anchor.is_file())
                        recovery._verify_activation_anchor(child_link,durable)
                        with self.assertRaisesRegex(ValueError,"RCV_ORDINARY_PATH"):
                            recovery.require_ordinary_path_fixture(base,child_link.root,child["session_id"],fresh=True)
                        print("RCV01_JOINT_PROTECTED_INTENT PASS durable anchor ordinary grant excluded",flush=True)
                        self.assertEqual(manifest.compare_activation_intent_fixture(
                            durable,e,auth,stage_header,peer_hold,now=103),
                            dict(state="MATCH_HOLD_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                        for change in (dict(state="READY"),dict(authority="GRANTED"),
                                       dict(baseline_sha256="0"*64),dict(allowances=dict(auth["allowances"],mutations=40))):
                            with self.assertRaises(provider.BudgetError):
                                manifest.compare_activation_intent_fixture(dict(durable,**change),
                                    e,auth,stage_header,peer_hold,now=103)
                        with self.assertRaisesRegex(ValueError,"RCV_ACTIVATION_ALREADY_RESERVED"):
                            recovery.reserve_activation_intent_fixture(child_link,rt,**intent_args)
                        self.assertEqual(recovery.read_activation_intent_fixture(base,e["parent_use_sha256"]),durable)
                        # Candidate budget check against actual parent checkpoint and
                        # actual child binding shape. Child run is a local dry-run
                        # copy, not installed in the Hub's real fixture store.
                        from copy import deepcopy
                        budget_state=deepcopy(child_hub_state)
                        child_run=dict(id="e"*32,project="fixture",conversation="hlt-v2:"+child["session_id"],
                            hlt_v2_memory_binding=dict(journal=dict(child,project="fixture",
                                app=child_pair.app,port=child_pair.port),
                                pin_sha256="6"*64,project_root_sha256="7"*64),
                            provider_budget_policy=budget["policy"],requests=0,
                            input_tokens=0,output_tokens=0,usage_missing=0)
                        budget_state.setdefault("runs",{})[child_run["id"]]=child_run
                        gate=manifest.child_budget_gate(e,auth,parent_proof=quota,state=budget_state,
                            run=child_run,committed_judgments=0,now=103)
                        self.assertEqual(gate["cumulative_tokens"],budget["tokens_used"])
                        self.assertEqual(gate["authority"],"NOT_ESTABLISHED")
                        self.assertEqual(hs.read(),child_hub_state)
                        print("RCV01_LAB_ACTIVATION_HOLD_MATCH PASS durable peer record parent budget no authority",flush=True)
                        # Exercise the real reservation write transaction using
                        # an isolated copy of the actual parent accounting state.
                        from app import hlt_v2_contract as rc_contract
                        pin=rc_contract.read_pin(hs,child_pair.key,"HUB",
                            child_pair.pairing_id,child_pair.session_id)
                        actual_binding=provider.ExecutionConsent._binding(budget_state,child_pair,"fixture")
                        child_run["hlt_v2_memory_binding"]=dict(
                            journal={k:actual_binding[k] for k in manifest.IDENTITY+("project","app","port")},
                            pin_sha256=pin["sha256"],
                            project_root_sha256=actual_binding["project_root_sha256"])
                        aa=auth["allowances"]
                        from app.foundation_runtime import Budget,Runtime
                        from dataclasses import asdict
                        child_budget=Budget(turns=aa["mutations"],tools=aa["mutations"],
                            requests=aa["reservations"],tokens=aa["tokens"],
                            seconds=auth["expires"]-auth["issued"])
                        child_run.update(phase="checkpoint",state="running",budget=asdict(child_budget))
                        reserve_store=Store(vault_factory(base/"child-budget-fixture.json"))
                        reserve_store.change(lambda dst:dst.update(deepcopy(budget_state)))
                        reserve_args=dict(parent_run_id=rid,parent_ledger_rows=ledger._rows()[1],
                            child_run_id=child_run["id"],pairing=child_pair,project="fixture",
                            now=103,provider_name="GPT",model="fixture-gpt",
                            decision_sha256=actual_preview["preview"]["next_step"]["context_sha256"],
                            request_body=b'{"fixture":"no network"}',day="2026-12-02",
                            fixture_approved=True)
                        reserved_before=reserve_store.read()
                        for changes in (dict(fixture_approved=False),dict(pairing=p),dict(now=auth["expires"])):
                            with self.assertRaises(provider.BudgetError):
                                manifest.reserve_first_child_fixture(reserve_store,e,auth,
                                    **dict(reserve_args,**changes))
                            self.assertEqual(reserve_store.read(),reserved_before)
                        reservation=manifest.reserve_first_child_fixture(reserve_store,e,auth,**reserve_args)
                        after_reserve=reserve_store.read()
                        self.assertEqual(after_reserve[provider.ROOT][reservation]["state"],"PENDING")
                        self.assertEqual(after_reserve["runs"][child_run["id"]]["requests"],1)
                        self.assertEqual(after_reserve["runs"][rid],reserved_before["runs"][rid])
                        self.assertEqual({k:after_reserve[provider.ROOT][k] for k in reserved_before[provider.ROOT]},
                            reserved_before[provider.ROOT])
                        with self.assertRaisesRegex(provider.BudgetError,"PRIOR_ATTEMPT_REVIEW"):
                            manifest.reserve_first_child_fixture(reserve_store,e,auth,**reserve_args)
                        self.assertEqual(reserve_store.read(),after_reserve)
                        # No real dispatch. Unknown settlement remains HOLD.
                        account=provider.ReportedReservations(reserve_store,approved_policy=provider.REPORTED_POLICY)
                        self.assertEqual(account.settle(reservation,None),"UNKNOWN")
                        unknown=reserve_store.read()
                        self.assertEqual(unknown["runs"][child_run["id"]]["usage_missing"],1)
                        with self.assertRaisesRegex(provider.BudgetError,"PRIOR_ATTEMPT_REVIEW"):
                            manifest.reserve_first_child_fixture(reserve_store,e,auth,**reserve_args)
                        self.assertEqual(reserve_store.read(),unknown)
                        self.assertEqual(hs.read(),child_hub_state)
                        print("RCV01_FIRST_CHILD_RESERVATION PASS actual parent lineage fresh pin atomic existing reservation no dispatch",flush=True)
    
                        # The Lab signs an exact durable HOLD observation using
                        # its new pairing key. Hub consumes its own outstanding
                        # query in one local transaction; no live wire or grant.
                        status_store=Store(vault_factory(base/"status-query-fixture.json"))
                        registry=base/recovery.ACTIVATION_REGISTRY_FIXTURE
                        registry_before=registry.read_bytes()
                        query=manifest.fixture_status_query(status_store,durable,now=103)
                        response=recovery.activation_status_fixture(child_link,**query)
                        status_before=status_store.read()
                        verify_args=dict(key=child_pair.key,challenge=query["challenge"],now=103)
                        for bad,changed in ((response,dict(key=p.key)),
                            (dict(response,body=dict(response["body"],state="READY")),{}),
                            (response,dict(now=164))):
                            with self.assertRaises(provider.BudgetError):
                                manifest.fixture_accept_status(status_store,bad,durable,
                                    **dict(verify_args,**changed))
                            self.assertEqual(status_store.read(),status_before)
                        accepted=manifest.fixture_accept_status(status_store,response,durable,**verify_args)
                        self.assertEqual(accepted,dict(state="MATCH_HOLD_ONLY",
                            authority="NOT_ESTABLISHED",automatic_retry=False))
                        status_saved=status_store.read()
                        with self.assertRaisesRegex(provider.BudgetError,"NOT_OUTSTANDING"):
                            manifest.fixture_accept_status(status_store,response,durable,**verify_args)
                        self.assertEqual(status_store.read(),status_saved)
                        # A fresh diagnostic query after expiry must not renew it.
                        before_clock=child_link.now
                        late=auth["expires"]+1
                        try:
                            child_link.now=lambda:late
                            late_query=manifest.fixture_status_query(status_store,durable,now=late)
                            late_response=recovery.activation_status_fixture(child_link,**late_query)
                            self.assertEqual(manifest.fixture_accept_status(status_store,late_response,durable,
                                key=child_pair.key,challenge=late_query["challenge"],now=late),accepted)
                        finally:
                            child_link.now=before_clock
                        self.assertEqual(registry.read_bytes(),registry_before)
                        self.assertEqual(snapshot(child_link.root),child_before)
                        self.assertEqual(hs.read(),child_hub_state)
                        print("RCV01_ACTIVATION_STATUS_MATCH PASS actual peer key one-use local query expiry diagnostic no authority",flush=True)
    
                        print("RCV01_LAB_NONEMPTY_STAGE_MATCH PASS independent stage marker and actual fixed result bytes",flush=True)
                        # Lab-owned installation now targets the actual fresh
                        # child root inside this disposable test, not an invented
                        # parallel replay directory. READY remains nonauthorizing.
                        install_args=dict(intent_args)
                        if fail_install:
                            # Inject failure after durable attempt, before first
                            # file write. Never call a grant or retry the install.
                            with patch.object(RecordIO,"once",side_effect=OSError("fixture interrupted install")):
                                with self.assertRaisesRegex(OSError,"interrupted install"):
                                    recovery.install_ready_fixture(child_link,rt,**install_args)
                            report=recovery.read_install_fixture(base,e["parent_use_sha256"])
                            self.assertEqual(set(report["records"]),{"INSTALL_ATTEMPT"})
                            self.assertEqual(manifest.compare_install_fixture(report,durable),
                                dict(state="MATCH_HOLD_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                            self.assertEqual(snapshot(child_link.root),child_before)
                            self.assertEqual(snapshot(fresh.root),closed_after)
                            self.assertEqual(hs.read(),child_hub_state)
                            with self.assertRaisesRegex(ValueError,"RCV_INSTALL_ALREADY_ATTEMPTED"):
                                recovery.install_ready_fixture(child_link,rt,**install_args)
                            self.assertEqual(recovery.read_install_fixture(base,e["parent_use_sha256"]),report)
                            self.assertFalse(child_link.execution_allowed())
                            self.assertEqual(f.computations,1)
                            print("RCV01_INSTALL_INTERRUPTION_HOLD PASS permanent attempt before writes no retry",flush=True)
                            return
                        ready=recovery.install_ready_fixture(child_link,rt,**install_args)
                        report=recovery.read_install_fixture(base,e["parent_use_sha256"])
                        self.assertEqual(ready,report["records"]["READY"])
                        self.assertEqual(manifest.compare_install_fixture(report,durable),
                            dict(state="MATCH_READY_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                        for change in (dict(authority="GRANTED"),dict(automatic_retry=True),
                            dict(records=dict(report["records"],READY=dict(ready,ceiling=40)))):
                            with self.assertRaises(provider.BudgetError):
                                manifest.compare_install_fixture(dict(report,**change),durable)
                        with self.assertRaisesRegex(ValueError,"RCV_INSTALL_ALREADY_ATTEMPTED"):
                            recovery.install_ready_fixture(child_link,rt,**install_args)
                        self.assertFalse(child_link.execution_allowed())
                        self.assertIsNone(child_link.host)
                        self.assertFalse((child_link.root/desktop.EXECUTION_CONSENT).exists())
                        self.assertFalse((child_link.root/desktop.EXECUTION_CLAIM).exists())
                        self.assertEqual(recovery.read_activation_intent_fixture(base,e["parent_use_sha256"]),durable)
                        self.assertEqual(snapshot(fresh.root),closed_after)
                        print("RCV01_JOINT_READY_INSTALL PASS actual nonempty child exact ceiling independent READY readback no grant",flush=True)
                        # Bind the installed baseline to explicit finite fixture
                        # consent and independently verify the exact peer row.
                        consent_args=dict(evidence=e,candidate=auth,child_session=child_session,
                            challenge=peer_consumed,hold=peer_hold,header=actual_header)
                        before_consent=snapshot(child_link.root)
                        with self.assertRaisesRegex(ValueError,"RCV_READY_CONSENT_APPROVAL"):
                            recovery.bind_ready_consent_fixture(child_link,rt,**consent_args)
                        old_clock=child_link.now
                        try:
                            child_link.now=lambda:auth["expires"]
                            with self.assertRaisesRegex(ValueError,"RCV_READY_CONSENT_EXPIRED"):
                                recovery.bind_ready_consent_fixture(child_link,rt,approved=True,**consent_args)
                        finally:child_link.now=old_clock
                        consent=recovery.bind_ready_consent_fixture(child_link,rt,approved=True,**consent_args)
                        report=recovery.read_install_fixture(base,e["parent_use_sha256"])
                        self.assertEqual(report["records"]["READY_CONSENT"],consent)
                        # Local setup records use the private-record JSON format,
                        # not the canonical wire codec. Check the actual record
                        # against the existing protected setup constructor.
                        from runner_job_controller import _read
                        setup=_read(child_link.root/desktop.SETUP_CONSENT)
                        self.assertEqual(setup,desktop.setup_record(child_record,owner.saved_token))
                        self.assertEqual(manifest.compare_ready_consent_fixture(report,durable,
                            child_session=child_session,setup_consent=setup,now=103),
                            dict(state="MATCH_READY_CONSENT_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                        for changes in (dict(authority="GRANTED"),dict(session_sha256="0"*64),
                            dict(setup_consent_sha256="0"*64),dict(expires=auth["expires"]+1),
                            dict(allowances=dict(auth["allowances"],mutations=40))):
                            bad=dict(report,records=dict(report["records"],READY_CONSENT=dict(consent,**changes)))
                            with self.assertRaises(provider.BudgetError):
                                manifest.compare_ready_consent_fixture(bad,durable,
                                    child_session=child_session,setup_consent=setup,now=103)
                        with self.assertRaisesRegex(ValueError,"RCV_READY_CONSENT_ALREADY_BOUND"):
                            recovery.bind_ready_consent_fixture(child_link,rt,approved=True,**consent_args)
                        self.assertEqual(snapshot(child_link.root),before_consent)
                        self.assertFalse(child_link.execution_allowed())
                        self.assertIsNone(child_link.host)
                        self.assertEqual(hs.read(),child_hub_state)
                        print("RCV01_JOINT_READY_CONSENT PASS exact finite consent binding original budget no grant",flush=True)
    
                        # Use the Lab-owned authenticated loopback Host for the
                        # existing replay, not direct kernel/claim/receipt writes.
                        # The desktop itself remains unauthorized.
                        from contextlib import contextmanager
                        import secrets
                        def forbidden_compute():raise AssertionError("inherited compute repeated")
                        replay_rt=dict(rt,pilot_compare=forbidden_compute)
                        host=recovery.build_ready_host_fixture(child_link,replay_rt,
                            approved=True,**consent_args)
                        report=recovery.read_install_fixture(base,e["parent_use_sha256"])
                        self.assertEqual(manifest.compare_ready_host_fixture(report,durable,
                            child_session=child_session,setup_consent=setup,now=103),
                            dict(state="MATCH_HOST_ATTEMPT_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False))
                        with self.assertRaisesRegex(ValueError,"RCV_HOST_ALREADY_ATTEMPTED"):
                            recovery.build_ready_host_fixture(child_link,replay_rt,approved=True,**consent_args)
                    else:
                        # Exercise actual unsigned embedded desktop code, not
                        # a second direct orchestration path. Preserve the
                        # released source and use the same drained pairing.
                        import ast,importlib.util
                        spec=importlib.util.spec_from_file_location("lab_rcv_review",
                            Path(LAB)/"scripts/bundle_runner_continuation.py")
                        bundler=importlib.util.module_from_spec(spec);spec.loader.exec_module(bundler)
                        tree=ast.parse(bundler.unsigned_product_review_source())
                        nodes=[n for n in tree.body if
                            (isinstance(n,ast.FunctionDef) and n.name=="continuation_modules")
                            or (isinstance(n,ast.Assign) and any(isinstance(x,ast.Name)
                                and x.id=="CONTINUATION_SOURCES" for x in n.targets))]
                        ns={};exec(compile(ast.Module(body=nodes,type_ignores=[]),"<unsigned-review>","exec"),ns)
                        # Verify the combined product source, not just a
                        # changed checkout pin with the old RCV-only generator.
                        reviewed_sources=ast.literal_eval(next(n.value for n in nodes
                            if isinstance(n,ast.Assign)))
                        self.assertIn("LAB_CUTOVER_BASELINE_CHANGED",reviewed_sources["runner_research_store"])
                        self.assertTrue(any(isinstance(n,ast.FunctionDef)
                            and n.name=="d3_review_cutover_transport" for n in tree.body))
                        embedded=ns["continuation_modules"](include_v2=True)
                        print("RCV01_PRODUCT_COMBINED_LAB PASS RCV and D3 source in existing joint fixture",flush=True)
                        er=embedded["runner_rcv01_checkpoint_audit"]
                        ed=embedded["runner_hlt_v2_desktop"]
                        old_link=child_link
                        child_link=ed.DesktopBinding(owner,runtime,now=lambda:103,crypto=crypto,auto_restore=True)
                        child_link.runtime=dict(child_link.runtime,pilot_compare=forbidden_compute)
                        child_link.lifecycle=old_link.lifecycle
                        owner.hlt_link=child_link
                        command_args=dict(preview_args,challenge=expected_challenge,
                            hub_proof=proofs[0][1],lab_proof=proofs[1][1])
                        protected=er.RecoveryControllerFixture(child_link,child_link.runtime)
                        with self.assertRaisesRegex(ValueError,"RCV_LOCAL_APPROVAL_MISSING"):
                            protected.start(approved=True,protected_approval=True,**command_args)
                        with self.assertRaisesRegex(ValueError,"RCV_LOCAL_APPROVAL_REQUIRED"):
                            child_link.approve_recovery_review(**preview_args)
                        # Approval must come from the embedded owner poll,
                        # not direct invocation with remote-supplied context.
                        self.assertFalse(er._local_approval_path(base).exists())
                        self.assertFalse((base/recovery.STAGE_FOLDER).exists())
                        self.assertFalse((base/recovery.ACTIVATION_REGISTRY_FIXTURE).exists())
                        stage=base/recovery.STAGE_FOLDER
                        def inspect_stage():
                            return recovery.inspect_stage_fixture(stage,stage_header,child_session)
                        binding=provider.ExecutionConsent._binding(child_hub_state,child_pair,"fixture")
                        pin=rc_contract.read_pin(hs,child_pair.key,"HUB",
                            child_pair.pairing_id,child_pair.session_id)
                        child_run=dict(hlt_v2_memory_binding=dict(
                            journal={k:binding[k] for k in manifest.IDENTITY+("project","app","port")},
                            pin_sha256=pin["sha256"],project_root_sha256=binding["project_root_sha256"]))
                        aa=auth["allowances"]
                        child_budget=Budget(turns=aa["mutations"],tools=aa["mutations"],
                            requests=aa["reservations"],tokens=aa["tokens"],
                            seconds=auth["expires"]-auth["issued"])
                    activation_review=review_view=None
                    @contextmanager
                    def listening():
                        nonlocal activation_review,review_view
                        listener=None if full else recovery.ReadyListenerFixture(child_link,host)
                        owner_thread=threading.get_ident()
                        original_get=owner.token.get
                        def owner_only_get():
                            self.assertEqual(threading.get_ident(),owner_thread)
                            return original_get()
                        with patch.object(owner.token,"get",side_effect=owner_only_get):
                            if full:
                                # Actual fixed IPC file published by an independent
                                # process. No key on command line, no mock mailbox.
                                import subprocess
                                dispatch_store=Store(vault_factory(base/"activation-dispatch-review.json"))
                                published_path=base/manifest.ACTIVATION_COMMAND_REVIEW
                                def publish_process(directory,raw,function):
                                    script=("import sys; from app.hlt_v2_rcv_manifest import "+function+"; "
                                        "print("+function+"(sys.argv[1],sys.stdin.buffer.read()))")
                                    out=subprocess.run([sys.executable,"-c",script,str(directory)],
                                        input=raw,capture_output=True,check=True,timeout=15,
                                        cwd=str(Path(__file__).resolve().parent))
                                    return out.stdout.decode("ascii").strip()
                                def subprocess_publish(directory,raw):
                                    self.assertEqual(dispatch_store.read()[manifest.ACTIVATION_DISPATCH_REVIEW][
                                        e["parent_use_sha256"]]["state"],"ATTEMPTED_HOLD")
                                    return publish_process(directory,raw,"publish_activation_command_file")
                                def subprocess_propose(directory,raw):
                                    self.assertEqual(dispatch_store.read()[manifest.PROPOSAL_DISPATCH_REVIEW][
                                        e["parent_use_sha256"]]["state"],"ATTEMPTED_HOLD")
                                    return publish_process(directory,raw,"publish_activation_proposal_file")
                                dispatch_args=dict(owner_consent=owner_consent,pairing=child_pair,
                                    now=lambda:103,approved=True)
                                # Exercise actual live setup-only listener drain
                                # before the single owner confirmation. The
                                # earlier drained setup was for historical preview.
                                child_link.lifecycle=None
                                child_link.start(approved=True)
                                live_setup=control.ControlClient(hs,child_pair,transport=client.control_post,
                                    allowed=lambda:True,now=lambda:103)
                                self.assertEqual(live_setup.reconnect(),child)
                                # Use the actual unsigned Hub desktop adapter,
                                # not a manually sequenced happy-path dispatcher.
                                hub_spec=importlib.util.spec_from_file_location("hub_rcv_desktop_review",
                                    Path(__file__).resolve().parent/"scripts/bundle_hlt.py")
                                hub_bundle=importlib.util.module_from_spec(hub_spec);hub_spec.loader.exec_module(hub_bundle)
                                hub_tree=ast.parse(hub_bundle.unsigned_rcv01_review_source())
                                hub_sources=ast.literal_eval(next(n.value for n in hub_tree.body
                                    if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=="HLT_SOURCES"
                                        for x in n.targets)))
                                desktop_ns={"__name__":"review_hub_desktop"}
                                exec(compile(hub_sources["desktop"],"<review-hub-desktop>","exec"),desktop_ns)
                                review_owner=NS(store=dispatch_store,scheduler=Scheduler(),busy=False,lab_open=False)
                                review_view=desktop_ns["DesktopLink"](review_owner,legacy)
                                activation_review=manifest.RecoveryActivationReview(dispatch_store,base,command_args,
                                    owner_consent=owner_consent,pairing=child_pair,now=lambda:103,
                                    context_reader=lambda:manifest.rebuild_recovery_context_review(
                                        hs,ledger,ledger_lock,**context_args),
                                    publish_proposal=subprocess_propose,publish_start=subprocess_publish)
                                # Actual owner callback: refusal and a stop during
                                # the modal cannot publish. Windows uses real Tk.
                                from tkinter import messagebox
                                before_start=dispatch_store.read()
                                with patch.object(messagebox,"askyesno",return_value=False):
                                    self.assertEqual(review_view.confirm_recovery_start(activation_review),"CANCELED")
                                self.assertEqual(dispatch_store.read(),before_start)
                                def stop_during_confirmation(*args,**kwargs):
                                    self.assertTrue(review_view.busy())
                                    review_view.cancel_setup()
                                    return True
                                with patch.object(messagebox,"askyesno",side_effect=stop_during_confirmation):
                                    self.assertEqual(review_view.confirm_recovery_start(activation_review),"BLOCKED")
                                self.assertEqual(dispatch_store.read(),before_start)
                                self.assertEqual(activation_review.state,"NEW")
                                self.assertFalse((base/manifest.ACTIVATION_PROPOSAL_REVIEW).exists())
                                # A change in the separate parent Store while
                                # the modal is open must also block publication.
                                original_stop=hs.read()[provider.EXECUTION_STOPS][p.session_id]
                                def change_parent_during_confirmation(*args,**kwargs):
                                    hs.change(lambda state:state[provider.EXECUTION_STOPS][p.session_id].update(
                                        state="UNKNOWN",reason="STOP_UNCONFIRMED"))
                                    return True
                                try:
                                    with patch.object(messagebox,"askyesno",side_effect=change_parent_during_confirmation):
                                        self.assertEqual(review_view.confirm_recovery_start(activation_review),"BLOCKED")
                                    self.assertEqual(dispatch_store.read(),before_start)
                                    self.assertEqual(activation_review.state,"NEW")
                                    self.assertIsNone(getattr(review_view,"recovery_review",None))
                                    self.assertFalse((base/manifest.ACTIVATION_PROPOSAL_REVIEW).exists())
                                finally:
                                    hs.change(lambda state:state[provider.EXECUTION_STOPS].__setitem__(
                                        p.session_id,original_stop))
                                print("RCV01_GUI_CONTEXT_RECHECK PASS changed parent during modal no proposal",flush=True)
                                if real_dpapi:
                                    import tkinter as tk
                                    root=tk.Tk();root.withdraw()
                                    review_owner.root=root
                                    try:
                                        window,start_button,status=review_view.recovery_start_window(activation_review)
                                        with patch.object(messagebox,"askyesno",return_value=True) as ask:
                                            start_button.invoke()
                                            self.assertEqual(ask.call_count,1)
                                            self.assertIn("WAITING_OWNER",status.get())
                                            self.assertTrue(start_button.instate(("disabled",)))
                                            start_button.invoke()
                                            self.assertEqual(ask.call_count,1)
                                        window.destroy()
                                    finally:root.destroy()
                                    print("RCV01_HUB_TK_START PASS real button intercepted modal refusal stale and single activation",flush=True)
                                else:
                                    with patch.object(messagebox,"askyesno",return_value=True):
                                        self.assertEqual(review_view.confirm_recovery_start(activation_review),"WAITING_OWNER")
                                self.assertEqual(activation_review.state,"WAITING_OWNER")
                                self.assertTrue(review_view.busy())
                                self.assertIn("WAITING_OWNER",review_view.poll(force=True))
                                proposal=activation_review.proposal
                                self.assertEqual(proposal["state"],"PUBLISHED_REVIEW")
                                # Simulate process loss without invoking shutdown:
                                # a fresh desktop can observe, never resume the attempt.
                                restart=desktop_ns["DesktopLink"](NS(store=Store(vault_factory(
                                    base/"activation-dispatch-review.json")),scheduler=Scheduler(),
                                    busy=False,lab_open=False),legacy)
                                self.assertTrue(restart.busy())
                                self.assertIn("HOLD_REVIEW",restart.poll(force=True))
                                with self.assertRaises(Exception):
                                    restart.attach_recovery_review(activation_review,approved=True)
                                self.assertFalse(manifest.proposal_approval_hint(dispatch_store,base,command_args,now=103))
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_PROPOSAL_APPROVAL_PENDING"):
                                    manifest.dispatch_activation_review(dispatch_store,base,command_args,**dispatch_args)
                                self.assertFalse(published_path.exists())
                                proposal_path=base/manifest.ACTIVATION_PROPOSAL_REVIEW
                                proposal_bytes=proposal_path.read_bytes()
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_PROPOSAL_ALREADY_ATTEMPTED"):
                                    manifest.dispatch_proposal_review(dispatch_store,base,command_args,**dispatch_args)
                                self.assertEqual(proposal_path.read_bytes(),proposal_bytes)
                                confirmations=[]
                                def confirm(summary):
                                    self.assertEqual(threading.get_ident(),owner_thread)
                                    confirmations.append(summary)
                                    self.assertEqual(summary["allowances"],auth["allowances"])
                                    self.assertEqual(summary["original_budget"],budget)
                                    child_link.poll()
                                    return True
                                owner.hlt_recovery_review_confirm=confirm
                                try:
                                    child_link.poll()
                                    self.assertTrue(child_link.reserved)
                                    self.assertEqual(confirmations,[])
                                    self.assertFalse(er._local_approval_path(base).exists())
                                    child_link.lifecycle._drain.join(timeout=15)
                                    child_link.poll()
                                    self.assertFalse(child_link.blocks_update())
                                    self.assertFalse(owner.busy or owner.parquet_busy)
                                    self.assertEqual(confirmations,[])
                                    child_link.poll();child_link.poll()
                                    self.assertEqual(len(confirmations),1)
                                finally:
                                    if child_link.reserved:
                                        child_link.shutdown()
                                        child_link.lifecycle._drain.join(timeout=15)
                                        child_link.poll()
                                print("RCV01_JOINT_ACTIVE_SETUP_DRAIN PASS real listener drain before single owner confirmation",flush=True)
                                local_approval=er._read_local_approval(child_link,e,auth,child_session)
                                self.assertEqual(local_approval["context"]["prior_parent"],local)
                                self.assertEqual(local_approval["hub_consent"],owner_consent)
                                self.assertEqual(local_approval["allowances"],auth["allowances"])
                                self.assertEqual(local_approval["authority"],"NOT_ESTABLISHED")
                                self.assertTrue(manifest.proposal_approval_hint(dispatch_store,base,command_args,now=103))
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_PROPOSAL_EXPIRED"):
                                    manifest.proposal_approval_hint(dispatch_store,base,command_args,now=proposal["expires"])
                                # A separate disposable Hub state simulates a lost
                                # publication ACK. Do not write another real command.
                                lost=Store(vault_factory(base/"activation-lost-review.json"))
                                lost.change(lambda dst:dst.update(deepcopy(dispatch_store.read())))
                                def lost_ack(directory,raw):
                                    raise OSError("fixture lost publication acknowledgement")
                                with self.assertRaises(OSError):
                                    manifest.dispatch_activation_review(lost,base,command_args,
                                        publish=lost_ack,**dispatch_args)
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_ACTIVATION_ALREADY_ATTEMPTED"):
                                    manifest.dispatch_activation_review(lost,base,command_args,**dispatch_args)
                                print("RCV01_PROPOSAL_HANDOFF_REVIEW PASS independent publisher locally derived parent one owner confirmation",flush=True)
                                self.assertFalse(published_path.exists())
                                self.assertIn("WAITING_ACK",review_view.poll(force=True))
                                published=activation_review.command
                                self.assertEqual(published["state"],"PUBLISHED_REVIEW")
                                self.assertIn("WAITING_ACK",review_view.poll(force=True))
                                self.assertEqual(published["authority"],"NOT_ESTABLISHED")
                                command_bytes=published_path.read_bytes()
                                self.assertEqual(hashlib.sha256(command_bytes).hexdigest(),published["command_sha256"])
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_ACTIVATION_ALREADY_ATTEMPTED"):
                                    manifest.dispatch_activation_review(dispatch_store,base,command_args,**dispatch_args)
                                with self.assertRaises(FileExistsError):
                                    manifest.publish_activation_command_file(base,command_bytes)
                                self.assertEqual(published_path.read_bytes(),command_bytes)
                                parent_use=e["parent_use_sha256"]
                                self.assertIsNone(manifest.read_activation_review_ack(dispatch_store,base,parent_use,
                                    pairing=child_pair,now=103))
                                self.assertEqual(er.read_activation_command_review(child_link),command_args)
                                self.assertFalse((base/recovery.STAGE_FOLDER).exists())
                                self.assertEqual(threading.get_ident(),owner_thread)
                                child_link.poll()
                                self.assertIsNotNone(child_link.recovery_review)
                                self.assertEqual(child_link.recovery_review.state,"WAITING_FRESH_PROOF")
                                ack_path=base/manifest.ACTIVATION_ACK_REVIEW
                                ack_bytes=ack_path.read_bytes()
                                self.assertEqual(dispatch_store.read()[manifest.ACTIVATION_DISPATCH_REVIEW][parent_use],published)
                                # Wrong key and expired ticket cannot advance the durable record.
                                from dataclasses import replace as replace_pair
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_ACTIVATION_ACK"):
                                    manifest.read_activation_review_ack(dispatch_store,base,parent_use,
                                        pairing=replace_pair(child_pair,key=p.key),now=103)
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_ACTIVATION_EXPIRED"):
                                    manifest.read_activation_review_ack(dispatch_store,base,parent_use,
                                        pairing=child_pair,now=published["expires"])
                                self.assertEqual(dispatch_store.read()[manifest.ACTIVATION_DISPATCH_REVIEW][parent_use],published)
                                self.assertIn("QUEUED_REVIEW",review_view.poll(force=True))
                                accepted=activation_review.ack
                                self.assertTrue(review_view.busy())
                                self.assertIn("QUEUED_REVIEW",review_view.poll(force=True))
                                self.assertEqual(accepted["state"],"QUEUED_REVIEW")
                                self.assertEqual(accepted["authority"],"NOT_ESTABLISHED")
                                self.assertEqual(accepted["ack_sha256"],hashlib.sha256(ack_bytes).hexdigest())
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_ACTIVATION_ACK_NOT_OUTSTANDING"):
                                    manifest.read_activation_review_ack(dispatch_store,base,parent_use,
                                        pairing=child_pair,now=103)
                                self.assertEqual(ack_path.read_bytes(),ack_bytes)
                                self.assertEqual(published_path.read_bytes(),command_bytes)
                                print("RCV01_ACTIVATION_HANDOFF_REVIEW PASS separate publisher actual narrow START signed durable ACK no retry",flush=True)
                                listener=child_link.recovery_review.listener
                            else:
                                listener.start(approved=True,fresh_reconnect=True)
                            self.assertTrue(child_link.blocks_update())
                            self.assertTrue(owner.busy and owner.parquet_busy)
                            if full:child_link.poll()
                            self.assertEqual(child_link.recovery_review.state if full else listener.poll(),"WAITING_FRESH_PROOF")
                            from dataclasses import replace
                            fresh_peer=replace(child_pair,port=listener.lifecycle._server.server_port)
                            before_proof=journal.status(child_link.root,child["pairing_id"],child["session_id"],
                                codec.PROFILE_SHA256,contract_sha256=child["contract_sha256"])
                            premature=dict(v=2,kind="request",profile_sha256=codec.PROFILE_SHA256,
                                pairing_id=child["pairing_id"],session_id=child["session_id"],
                                request_id=secrets.token_hex(16),issued=103,op="tick",seq=1,
                                body={"response":None})
                            cc=control.ControlClient(hs,fresh_peer,transport=client.control_post,
                                allowed=lambda:True,now=lambda:103)
                            try:
                                with self.assertRaises(codec.CodecError):
                                    raw=client.loopback_post(fresh_peer.port,codec.sign_request(premature,
                                        fresh_peer.key,pairing_id=fresh_peer.pairing_id,
                                        session_id=fresh_peer.session_id,now=103))
                                    client.validate_response(raw,fresh_peer.key,premature)
                                self.assertEqual(journal.status(child_link.root,child["pairing_id"],
                                    child["session_id"],codec.PROFILE_SHA256,
                                    contract_sha256=child["contract_sha256"]),before_proof)
                                self.assertEqual(cc.reconnect(),child)
                                if full:child_link.poll()
                                self.assertEqual(child_link.recovery_review.state if full else listener.poll(),"ACTIVE")
                                self.assertTrue(listener.data_attached)
                                def current_proof():
                                    try:
                                        return cc.connection.read()==child and listener.data_attached
                                    except (ValueError,OSError):
                                        return False
                                self.assertTrue(current_proof())
                                yield fresh_peer.port,current_proof
                            finally:
                                cc.connection.invalidate()
                                if full:child_link.stop(approved=True)
                                else:listener.stop()
                                self.assertTrue(child_link.blocks_update())
                                listener.lifecycle._drain.join(timeout=15)
                                if full:child_link.poll()
                                self.assertEqual(child_link.recovery_review.state if full else listener.poll(),"DRAINED")
                        self.assertFalse(child_link.blocks_update())
                        self.assertFalse(owner.busy or owner.parquet_busy)
                        print("RCV01_JOINT_RESERVED_LISTENER PASS fresh mutual proof before data and accounting owner auth sampling exclusive drain",flush=True)
                    with listening() as (child_port,current_proof):
                        if full:
                            command=child_link.recovery_review
                            self.assertEqual(codec.canonical(command.header),codec.canonical(stage_header))
                            verified=inspect_stage()
                            self.assertEqual(verified,inherited)
                            durable=recovery.read_activation_intent_fixture(base,e["parent_use_sha256"])
                            self.assertEqual(durable,command.intent)
                            recovery._verify_activation_anchor(child_link,durable)
                            self.assertEqual(manifest.compare_activation_intent_fixture(
                                durable,e,auth,stage_header,peer_hold,now=103)["state"],"MATCH_HOLD_ONLY")
                            setup=_read(child_link.root/desktop.SETUP_CONSENT)
                            self.assertEqual(setup,desktop.setup_record(child_record,owner.saved_token))
                            report=recovery.read_install_fixture(base,e["parent_use_sha256"])
                            self.assertEqual(report["records"]["READY"],command.ready)
                            self.assertEqual(report["records"]["READY_CONSENT"],command.bound)
                            self.assertEqual(manifest.compare_ready_host_fixture(report,durable,
                                child_session=child_session,setup_consent=setup,now=103)["state"],
                                "MATCH_HOST_ATTEMPT_ONLY")
                            with self.assertRaisesRegex(ValueError,"RCV_CONTROLLER_ALREADY_ATTEMPTED"):
                                child_link.start_recovery_review()
                            self.assertEqual(er._read_local_approval(child_link,e,auth,child_session)["hub_consent"],owner_consent)
                            self.assertEqual(snapshot(fresh.root),closed_after)
                            print("RCV01_JOINT_SINGLE_LAB_CONTROLLER PASS embedded desktop protected approval and fresh proof bound to Hub consent",flush=True)
                        replay=child_link.root.resolve()
                        def rpc(req,*,capture=False):
                            self.assertTrue(current_proof())
                            raw=client.loopback_post(child_port,codec.sign_request(req,child_pair.key,
                                pairing_id=child["pairing_id"],session_id=child["session_id"],now=103))
                            body=client.validate_response(raw,child_pair.key,req)
                            return (body,raw.hex()) if capture else body
                        def read_receipt(seq,req):
                            return rpc(dict(v=2,kind="request",profile_sha256=codec.PROFILE_SHA256,
                                pairing_id=child["pairing_id"],session_id=child["session_id"],
                                request_id=secrets.token_hex(16),issued=103,op="receipt",seq=None,
                                body={"seq":seq,"request_sha256":recovery_wire.request_digest(req)}))
                        replay_io=RecordIO(replay)
                        initial=replay_io.snapshot()
                        self.assertEqual(initial,dict(verified,**{cycles.SESSION:codec.canonical(child_session)}))
                        self.assertEqual(planner.snapshot_digest(initial),actual_preview["preview"]["baseline_sha256"])
                        ceiling=auth["allowances"]["mutations"]
                        judgment_cap=auth["allowances"]["judgments"]
                        self.assertEqual(judgment_cap,auth["allowances"]["reservations"])
                        self.assertEqual(ceiling,9 if full else 2)
                        self.assertEqual(judgment_cap,4 if full else 1)
                        pair2,sid2,sha2=child["pairing_id"],child["session_id"],child["contract_sha256"]
                        with journal._connection(replay) as db:
                            installed_limit,_,installed_rows=journal._inspect(db,pair2,sid2,codec.PROFILE_SHA256,sha2)
                        self.assertEqual(installed_limit,ceiling)
                        self.assertEqual(installed_rows,[])
                        # Separate disposable Hub store and ledger for the first
                        # real accounted lifecycle. No external provider calls.
                        account_store=Store(vault_factory(base/"child-accounted-runtime.json"))
                        account_store.change(lambda dst:dst.update(deepcopy(child_hub_state)))
                        child_runtime=Runtime(account_store,"hlt-v2:"+sid2,"fixture",child_budget,Control())
                        child_runtime.data.update(hlt_v2_memory_binding=deepcopy(child_run["hlt_v2_memory_binding"]),
                            provider_budget_policy=budget["policy"],state="running")
                        child_runtime.save()
                        child_ledger=Ledger(vault_factory(base/"child-accounted-ledger.json"))
                        child_ledger_lock=threading.RLock()
                        controller_args=dict(parent_run_id=rid,parent_ledger_rows=ledger._rows()[1],
                            ledger=child_ledger,transport=lambda raw:client.loopback_post(child_port,raw),
                            current_proof=current_proof,now=lambda:103,fixture_approved=True,
                            owner_consent=owner_consent,current_identity=lambda:identity)
                        runner=manifest.RecoveryControllerFixture(child_runtime,child_pair,e,auth,**controller_args)
                        with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTROLLER_ALREADY_STARTED"):
                            manifest.RecoveryControllerFixture(child_runtime,child_pair,e,auth,**controller_args)
                        duplicate_runtime=Runtime(account_store,"hlt-v2:"+sid2,"fixture",child_budget,Control())
                        with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTROLLER_PARENT_ALREADY_CLAIMED"):
                            manifest.RecoveryControllerFixture(duplicate_runtime,child_pair,e,auth,**controller_args)
                        accounted_calls=[];first_accounted_answer=None
                        answer=None;projected=initial;judgments=0
                        actual=request=step=None;prepared_send=None
                        def before_tick(req):
                            nonlocal request,step
                            request=req;seq=req["seq"]
                            step=planner.project(projected,child_session,replay_rt,request,
                                now=103,authorized=True,key=child_pair.key,
                                fixed_result_bound=replay_rt["pilot_expected"]())
                            self.assertEqual(step["compute_intents"],())
                            if seq==2:
                                unchanged=account_store.read()
                                bad=deepcopy(request);bad["body"]["response"]=None
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTROLLER_ANSWER_BINDING"):
                                    runner.tick(bad)
                                self.assertEqual(account_store.read(),unchanged)
                                bad=deepcopy(request);bad["body"]["response"]["payload"]["analysis"]="changed"
                                with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTROLLER_ANSWER_BINDING"):
                                    runner.tick(bad)
                                self.assertEqual(account_store.read(),unchanged)
                        def after_tick(req,result):
                            nonlocal actual,projected,judgments,prepared_send,answer
                            actual=result;seq=req["seq"]
                            self.assertEqual(actual,step["result"])
                            self.assertIsNone(child_runtime.data["rcv_controller_fixture"]["pending"])
                            projected=dict(projected,**dict(step["writes"]))
                            self.assertEqual(replay_io.snapshot(),projected)
                            self.assertEqual({n:projected[n] for n in verified},verified)
                            if seq==1:
                                self.assertEqual(actual["state"],"NEED_DECISION")
                                self.assertEqual(actual["request"]["stage"],"ANALYSIS")
                                self.assertEqual(actual["request"]["request_sha256"],
                                    actual_preview["preview"]["next_step"]["context_sha256"])
                                # Use the actual committed child receipt, not
                                # the new request alone, for inherited evidence.
                                first_receipt=read_receipt(1,request)
                                self.assertEqual(first_receipt["result"],actual)
                                template=legacy.trading_lab_template(actual["request"])
                                claims=[dict(field=k,value=v,unit=legacy.HLT_MEASUREMENT_UNITS[k])
                                    for k,v in template["observed"].items()]
                                analysis_args=dict(state=state,parent_run=saved,ledger_rows=ledger._rows()[1],
                                    evidence=e,candidate=auth,preview=actual_preview["preview"],
                                    child_receipt=first_receipt["result"],now=103)
                                review=manifest.inherited_first_analysis_fixture(claims=claims,**analysis_args)
                                self.assertEqual(review["review"]["status"],"ALL_TYPED_VALUES_MATCH")
                                self.assertEqual(review["authority"],"NOT_ESTABLISHED")
                                wrong_claims=[dict(c) for c in claims];wrong_claims[0]["value"]+=1
                                self.assertEqual(manifest.inherited_first_analysis_fixture(
                                    claims=wrong_claims,**analysis_args)["review"]["status"],"HOLD_MISMATCH")
                                print("RCV01_INHERITED_ANALYSIS_RECEIPT PASS original verified compute and actual child context no repeat",flush=True)
                            if actual["state"]=="NEED_DECISION":
                                self.assertEqual(step["writes"],())
                                self.assertLess(judgments,judgment_cap)
                                answer=f.answer(actual);judgments+=1
                                q=actual["request"]
                                if q["cycle"]==2 and q["stage"]=="PLAN":
                                    prior=q["context"]["previous"]["response"]
                                    for dest,src in (("question","next_question"),("method","next_method"),
                                            ("expected_evidence","next_expected_evidence"),("stop_condition","next_stop_condition")):
                                        answer["payload"][dest]=prior[src]
                                from app.siwc_transport import answer_text as gpt_text
                                from app.deepseek_provider import answer_text as ds_text
                                template=legacy.trading_lab_template(q)
                                name,model_name,body_bytes=manifest.fixture_provider_body(state,saved,q)
                                model=dict(answer["payload"])
                                typed=q["stage"]=="ANALYSIS"
                                if typed:
                                    model["numeric_claims"]=[dict(field=k,value=v,unit=legacy.HLT_MEASUREMENT_UNITS[k])
                                        for k,v in template["observed"].items()]
                                artificial=dict(status="completed",output=[dict(type="message",role="assistant",
                                    content=[dict(type="output_text",text=json.dumps(model,ensure_ascii=False))])],
                                    usage=dict(input_tokens=10,output_tokens=15))
                                def fixture_send(raw):
                                    self.assertEqual(raw,body_bytes)
                                    accounted_calls.append(raw)
                                    return artificial
                                if seq==1:
                                    before_refusal=account_store.read()
                                    with self.assertRaisesRegex(provider.BudgetError,"RCV_CHILD_FRESH_PROOF"):
                                        manifest.execute_first_child_fixture(child_runtime,child_ledger,child_ledger_lock,
                                            e,auth,parent_run_id=rid,parent_ledger_rows=ledger._rows()[1],pairing=child_pair,
                                            now=lambda:103,provider_name=name,model=model_name,decision_sha256=q["request_sha256"],
                                            request_body=body_bytes,fixture_send=fixture_send,day="2026-12-02",
                                            fixture_approved=True,verify_history=True,current_proof=lambda:False)
                                    self.assertEqual(account_store.read(),before_refusal)
                                    self.assertEqual(accounted_calls,[])
                                prepared_send=fixture_send
                            else:
                                answer=None
                                if seq==2:
                                    self.assertEqual((actual["state"],actual["stage"]),("SAVED","ANALYSIS"))
                                    self.assertEqual(request["body"]["response"],first_accounted_answer)
                                    self.assertEqual(len(accounted_calls),1)
                                    print("RCV01_FIRST_CHILD_ACCOUNTED_RECEIPT PASS existing reservation settlement ledger and authenticated saved answer",flush=True)
                                if actual["state"] in ("COMPLETE","STOPPED"):
                                    self.assertTrue(full)
                                    self.assertEqual(seq,ceiling)
                        def send_fixture(q,raw):
                            self.assertEqual(actual["request"],q)
                            return prepared_send(raw)
                        def after_decision(q,value):
                            nonlocal answer,first_accounted_answer
                            answer=value;seq=request["seq"]
                            if seq==1:first_accounted_answer=deepcopy(answer)
                            accounted=account_store.read()
                            ar=accounted["runs"][child_runtime.id]
                            self.assertEqual((ar["requests"],ar["input_tokens"],ar["output_tokens"],ar["usage_missing"]),
                                (judgments,10*judgments,15*judgments,0))
                            rr=accounted[provider.ROOT][ar["strict_reservation_id"]]
                            self.assertEqual((rr["state"],rr["recovery"]["phase"]),("SETTLED","LEDGER_RECORDED"))
                            self.assertEqual(child_ledger._rows()[1][rr["ledger_id"]]["state"],"reported")
                            self.assertEqual(accounted["runs"][rid],child_hub_state["runs"][rid])
                            self.assertEqual(len(accounted_calls),judgments)
                        def before_stop(final_lineage,last,last_request):
                            self.assertEqual(last,actual)
                            self.assertEqual(last_request,request)
                            self.assertEqual(judgments,judgment_cap)
                            accounting=account_store.read()
                            ar=accounting["runs"][child_runtime.id]
                            self.assertEqual(child_runtime.data["rcv_controller_fixture"]["state"],"ACCOUNTING_CLOSED")
                            self.assertEqual(child_runtime.data["turns"],ceiling)
                            with self.assertRaisesRegex(provider.BudgetError,"RCV_CONTROLLER_HOLD"):
                                runner.tick(request)
                            self.assertIsNone(final_lineage["pending_request"])
                            self.assertEqual(final_lineage["committed_judgments"],judgments)
                            self.assertEqual(final_lineage["cumulative_tokens"],budget["tokens_used"]+25*judgments)
                            self.assertEqual(len(accounted_calls),judgments)
                            print("RCV01_RECOVERY_CONTROLLER PASS durable mutation intent authenticated commit accounting closure",flush=True)
                            print("RCV01_ALL_CHILD_ACCOUNTED PASS all authenticated decisions and retained provider ledger cumulative usage",flush=True)
                            if full:
                                # Existing uninterrupted fixture intentionally ends
                                # at its evaluator stop condition after two cycles.
                                self.assertEqual((actual["state"],actual["reason"]),("STOPPED","EVALUATOR_STOP"))
                                self.assertEqual(actual["completed_cycles"],2)
                                self.assertEqual(actual["research_access"],"LOCKED")
                                self.assertEqual(actual["holdout"],"LOCKED")
                                self.assertEqual(budget["mutations_used"]+ceiling,18)
                                self.assertEqual(budget["judgments_used"]+judgments,8)
                                self.assertEqual(actual["scientific_evaluation"],"NOT_PERFORMED")
                                self.assertEqual(actual["independent_review"],"UNVERIFIED")
                                self.assertEqual(recovery_wire.decode(projected["synthetic_cycle_terminal.local.json"]),actual)
                            else:
                                self.assertEqual(set(projected)-set(initial),{"synthetic_cycle_01/analysis.local.json"})
                            with journal._connection(replay) as db:
                                limit,_,rows=journal._inspect(db,pair2,sid2,codec.PROFILE_SHA256,sha2)
                            self.assertEqual(limit,ceiling)
                            self.assertEqual(len(rows),ceiling)
                            self.assertTrue(all(row[5] is not None for row in rows))
                            self.assertLessEqual(budget["mutations_used"]+len(rows),budget["mutations_limit"])
                            self.assertLessEqual(budget["judgments_used"]+judgments,budget["judgments_limit"])
                            self.assertLessEqual(budget["reservations_used"]+judgments,budget["reservations_limit"])
                            receipt=read_receipt(ceiling,request)
                            self.assertEqual(receipt["result"],actual)
                            db_before=(replay/journal.NAME).read_bytes()
                            with self.assertRaisesRegex(ValueError,"STALE:SEQUENCE"):
                                journal.claim(replay,request,step,snapshot=replay_io.snapshot,
                                    now=103,authorized=lambda:True,contract_sha256=sha2)
                            if not full:
                                next_request=dict(request,seq=3,request_id="%032x"%3,body={"response":None})
                                next_step=planner.project(projected,child_session,replay_rt,next_request,
                                    now=103,authorized=True,key=child_pair.key,
                                    fixed_result_bound=replay_rt["pilot_expected"]())
                                with self.assertRaisesRegex(ValueError,"STALE:SEQUENCE"):
                                    journal.claim(replay,next_request,next_step,snapshot=replay_io.snapshot,
                                        now=103,authorized=lambda:True,contract_sha256=sha2)
                            with self.assertRaisesRegex(ValueError,"RCV_SNAPSHOT_PREFIX"):
                                recovery.audit_prefix(replay,replay_rt,pairing_id=pair2,session_id=sid2,contract_sha256=sha2)
                            child_audit=recovery.audit_staged_child_fixture(fresh.root,stage,replay,replay_rt,
                                evidence=e,candidate=auth,child_session=child_session,challenge=peer_consumed,
                                hold=peer_hold,header=stage_header)
                            self.assertEqual(child_audit["state"],"INHERITED_PREFIX_VERIFIED_LOCAL_ONLY")
                            self.assertEqual(child_audit["child_prefix"]["committed"],ceiling)
                            self.assertEqual(child_audit["child_prefix"]["terminal"],full)
                            self.assertEqual(child_audit["cumulative_mutations"],budget["mutations_used"]+ceiling)
                            self.assertEqual(child_audit["cumulative_saved_decisions"],budget["judgments_used"]+judgments)
                            self.assertEqual(child_audit["provider_accounting"],"REQUIRED")
                            self.assertEqual(child_audit["further_continuation"],"NOT_AUTHORIZED")
                            self.assertEqual((replay/journal.NAME).read_bytes(),db_before)
                            self.assertEqual(replay_io.snapshot(),projected)
                            print("RCV01_JOINT_INHERITED_AUDIT PASS persisted receipts cumulative limits no authority",flush=True)
                            if full:
                                print("RCV01_FULL_FIXTURE_CONTINUATION PASS two cycles 18 cumulative ticks 8 judgments no recompute",flush=True)
                            else:
                                print("RCV01_JOINT_CHILD_JOURNAL PASS two committed receipts exact cap duplicate and excess refused",flush=True)
                            # Stop through the signed wire after auditing the exact
                            # committed prefix. No later mutation or host reattach.
                        fixture=dict(fixture_send=send_fixture,ledger_lock=child_ledger_lock,
                            day="2026-12-02",before_tick=before_tick,after_tick=after_tick,
                            after_decision=after_decision,before_stop=before_stop)
                        if full:
                            self.assertEqual(review_view.submit_recovery_fixture(runner,approved=True,**fixture),
                                "RUNNING_REVIEW")
                            import time as worker_time
                            deadline=worker_time.monotonic()+90
                            while worker_time.monotonic()<deadline:
                                review_view.poll(force=True)
                                if activation_review.state!="RUNNING_REVIEW":break
                                worker_time.sleep(.02)
                            if activation_review.worker_error is not None:
                                raise activation_review.worker_error
                            self.assertEqual(activation_review.state,"WAITING_CLOSURE")
                            self.assertFalse(review_view.o.scheduler.jobs)
                            outcome=activation_review.worker_result
                            print("RCV01_EXISTING_SCHEDULER_FIXTURE PASS finite child loop existing scheduler and signed stop",flush=True)
                        else:
                            outcome=runner.run_bounded_fixture(**fixture)
                        stopped=outcome["stop"]
                        with self.assertRaisesRegex(provider.BudgetError,"RCV_STOP_ALREADY_ATTEMPTED"):
                            runner.stop_peer()
                        self.assertEqual(stopped["state"],"STOPPED")
                        self.assertTrue(journal.stopped(replay,pair2,sid2,codec.PROFILE_SHA256,contract_sha256=sha2))
                        self.assertTrue((replay/cycles.REVOKED).exists())
                        print("RCV01_JOINT_AUTHENTICATED_RESUME PASS signed loopback actual installed child receipts and stop",flush=True)
                    installed_after=snapshot(child_link.root)
                    if full:
                        closure_path=base/manifest.RECOVERY_CLOSURE_REVIEW
                        closure_bytes=closure_path.read_bytes()
                        self.assertEqual(codec.decode(closure_bytes),child_link.recovery_review.closure)
                        # Lab audit hashes reconstructed logical history,
                        # excluding revocation. Verify revocation separately.
                        expected_records=dict(projected)
                        self.assertNotIn(cycles.REVOKED,expected_records)
                        self.assertEqual(replay_io.snapshot(),dict(expected_records,**{
                            cycles.REVOKED:replay_io.snapshot()[cycles.REVOKED]}))
                        self.assertEqual(recovery_wire.decode(replay_io.snapshot()[cycles.REVOKED]),
                            dict(session_sha256=hashlib.sha256(json.dumps(child_session,
                                sort_keys=True,ensure_ascii=True,allow_nan=False,
                                separators=(",",":")).encode()).hexdigest()))
                        expected_snapshot=hashlib.sha256(codec.canonical({name:hashlib.sha256(raw).hexdigest()
                            for name,raw in expected_records.items()})).hexdigest()
                        closure_args=dict(parent_run_id=rid,evidence=e,candidate=auth,
                            parent_ledger_rows=ledger._rows()[1],child_ledger_rows=child_ledger._rows()[1],
                            pairing=child_pair,intent=durable,ready_host=report["records"]["READY_HOST_ATTEMPT"],
                            expected_snapshot_sha256=expected_snapshot)
                        before_closure=account_store.read()
                        with self.assertRaisesRegex(provider.BudgetError,"RCV_CLOSURE_SNAPSHOT"):
                            manifest.accept_recovery_closure_review(account_store,base,child_runtime.id,
                                **dict(closure_args,expected_snapshot_sha256="0"*64))
                        self.assertEqual(account_store.read(),before_closure)
                        closed=manifest.accept_recovery_closure_review(account_store,base,child_runtime.id,**closure_args)
                        self.assertEqual(closed["state"],"JOINT_CLOSURE_MATCH_REVIEW")
                        self.assertEqual(closed["peer"]["cumulative_mutations"],18)
                        self.assertEqual(closed["peer"]["cumulative_saved_decisions"],8)
                        self.assertEqual(closed["cumulative_tokens"],200)
                        self.assertTrue(closed["snapshot_independently_matched"])
                        self.assertEqual(activation_review.accept_closed(child_runtime.id,account_store=account_store),
                            "CLOSED_REVIEW")
                        self.assertFalse(review_view.busy())
                        restart=type(review_view)(NS(store=Store(vault_factory(
                            base/"activation-dispatch-review.json")),scheduler=Scheduler(),
                            busy=False,lab_open=False),legacy)
                        self.assertFalse(restart.busy())
                        print("RCV01_RESTART_DISPATCH_EXCLUSION PASS incomplete held verified closure available",flush=True)
                        print("RCV01_HUB_DESKTOP_LIFECYCLE PASS embedded owner poll proposal approval ACK closure",flush=True)
                        with self.assertRaisesRegex(provider.BudgetError,"RCV_CLOSURE_NOT_OUTSTANDING"):
                            manifest.accept_recovery_closure_review(account_store,base,child_runtime.id,**closure_args)
                        self.assertEqual(closure_path.read_bytes(),closure_bytes)
                        print("RCV01_JOINT_FINAL_CLOSURE PASS signed stop drain prefix snapshot terminal and 200 cumulative tokens",flush=True)
                        if real_dpapi:
                            # Same-user independent process verifies stored
                            # recovery/accounting evidence, not secret output.
                            import subprocess
                            code=("import sys,json,hashlib,win32crypt; from pathlib import Path; "
                                "v=json.loads(win32crypt.CryptUnprotectData(Path(sys.argv[1]).read_bytes(),None,None,None,1)[1]); "
                                "print(hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest())")
                            for store in (hs,review_view.o.store,account_store):
                                state_copy=store.read();blob=store.vault.path.read_bytes()
                                self.assertNotEqual(blob,json.dumps(state_copy).encode())
                                expected=hashlib.sha256(json.dumps(state_copy,sort_keys=True,
                                    ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
                                result=subprocess.run([sys.executable,"-c",code,str(store.vault.path)],
                                    capture_output=True,text=True,check=True,timeout=15)
                                self.assertEqual(result.stdout.strip(),expected)
                            print("RCV01_JOINT_WINDOWS_DPAPI PASS actual Hub vault and Lab protected pairing/approval across full scheduler closure",flush=True)
                    self.assertFalse(child_link.execution_allowed())
                    self.assertFalse((child_link.root/desktop.EXECUTION_CONSENT).exists())
                    self.assertFalse((child_link.root/desktop.EXECUTION_CLAIM).exists())
                    self.assertEqual(recovery.read_install_fixture(base,e["parent_use_sha256"]),report)
                    self.assertEqual(inspect_stage(),inherited)
                    self.assertEqual(len(provider_calls),cp["saved_decisions"])
                    self.assertEqual(f.computations,1)
                    print("RCV01_ISOLATED_RESUME_STEP PASS copied bytes real kernel next analysis saved two ticks no compute or provider",flush=True)
                    # Corruption injections confined to disposable stage.
                    name=next(iter(inherited))
                    (stage/name).write_bytes(b"corrupt fixture")
                    with self.assertRaisesRegex(ValueError,"RCV_STAGE_RECORD_DIGEST"):
                        inspect_stage()
                    (stage/name).write_bytes(inherited[name])
                    extra=stage/"unexpected.local.json";extra.write_bytes(b"{}")
                    with self.assertRaisesRegex(ValueError,"RCV_STAGE_RECORD_SET"):
                        inspect_stage()
                    extra.unlink()
                    self.assertEqual(inspect_stage(),inherited)
                    (stage/recovery.STAGE_MARKER).unlink()
                    with self.assertRaisesRegex(ValueError,"RCV_STAGE_INCOMPLETE"):
                        inspect_stage()
                    self.assertEqual(snapshot(fresh.root),closed_after)
                    self.assertEqual(snapshot(child_link.root),installed_after)
                    self.assertEqual(hs.read(),child_hub_state)
                    self.assertEqual(claim_store.read(),persisted)
                    self.assertEqual(f.computations,1)
                    print("RCV01_ISOLATED_STAGE_FIXTURE PASS actual allowlisted bytes partial corruption refused no import",flush=True)
                    print("RCV01_FRESH_SETUP_CHILD_PROOF PASS fresh protected pairing and contract no execution consent",flush=True)
                    print("RCV01_PROTECTED_PARENT_MUTUAL_HOLD PASS actual parent candidate mutual proof consumed replay refused",flush=True)
                    print("RCV01_PROTECTED_PARENT_PREVIEW PASS closed desktop binding independent accounting fixed result preserved",flush=True)
                    return
                self.assertEqual(saved["hlt_terminal"]["completed_cycles"],2)
                self.assertEqual((saved["turns"],saved["tools"],saved["requests"]),(18,18,8))
                self.assertEqual((saved["input_tokens"],saved["output_tokens"],saved["usage_missing"]),(80,120,0))
                self.assertEqual((provider_calls.count("GPT"),provider_calls.count("DeepSeek")),(5,3))
                self.assertEqual(state[provider.EXECUTION_STOPS][p.session_id]["state"],"STOPPED")
                self.assertTrue(state[provider.EXECUTION_CONSENTS][p.session_id]["revoked"])
                self.assertEqual(f.computations,1)
                self.assertTrue(journal.stopped(fresh.root,p.pairing_id,p.session_id,
                    recovery_wire.PROFILE,contract_sha256=out["contract_sha256"]))
                self.assertEqual(saved["hlt_memory_capture"]["count"],7)
                self.assertEqual(snapshot(old.root),before)
                # Verify actual persisted v2 journals, not mocked evidence.
                from app.hlt_desktop import DesktopLink
                owner_view=NS(store=hs,scheduler=scheduler,ledger=ledger,ledger_lock=ledger_lock,
                    hlt_v2_saved_journals=provider._saved_journals,
                    hlt_v2_recovery_assessment=provider.recovery_assessment)
                view=DesktopLink(owner_view,legacy)
                sid='v2:'+p.session_id
                before_view=hs.read()
                ev=view.v2_evidence_view(before_view,sid)
                self.assertEqual(ev['mutation_receipts'],18)
                self.assertEqual(ev['decisions_committed'],8)
                self.assertTrue(ev['provider_usage']['runtime_ledger_reconciled'])
                self.assertEqual(ev['stop']['state'],'STOPPED')
                self.assertEqual(len(ev['recovery']['reservations']),8)
                self.assertTrue(ev['recovery']['attempt_count_matches'])
                self.assertEqual(ev['recovery']['unbound_decisions'],0)
                self.assertFalse(ev['recovery']['automatic_retry'])
                self.assertTrue(all(x['diagnosis']=='REUSE_COMMITTED_DECISION_CANDIDATE'
                    for x in ev['recovery']['reservations']))
                self.assertEqual(hs.read(),before_view)
                proof=provider.saved_common_prefix(before_view,saved)
                self.assertEqual(proof["committed"],18)
                # Compare against the independent Lab candidate's actual
                # durable journal and pure record projection, not Hub ticks.
                from runner_rcv01_checkpoint_audit import audit_prefix
                peer=audit_prefix(fresh.root, fresh.host._args["runtime"],
                    pairing_id=p.pairing_id,session_id=p.session_id,
                    contract_sha256=out["contract_sha256"])
                self.assertEqual(peer["state"],"PREFIX_VERIFIED_LOCAL_ONLY")
                self.assertEqual(provider.compare_common_prefix(proof,
                    dict(schema=1,committed=peer["committed"],
                         common_prefix_sha256=peer["common_prefix_sha256"]))["state"],"MATCH")
                print("RCV01_COMMON_PREFIX PASS independent Hub and Lab full 18 committed rows",flush=True)
                import copy
                # Reconstruct each of the eight real fixture decisions from
                # saved normalized provider responses, using original request
                # bytes, ledger usage and the existing validators.
                ticks,decisions=provider._saved_journals(before_view,saved)
                rows=ledger._rows()[1]
                for claim in decisions:
                    candidate=provider.reconstruct_saved_decision(before_view,saved,rows,
                        claim["request_sha256"])
                    self.assertEqual(candidate["answer"],claim["answer"])
                    self.assertEqual(candidate["answer_sha256"],claim["answer_sha256"])
                    self.assertTrue(candidate["already_committed"])
                    self.assertFalse(candidate["automatic_retry"])

                checkpoint=provider.saved_provider_checkpoint(before_view,saved,rows)
                self.assertEqual(checkpoint["requests"],8)
                self.assertEqual(checkpoint["input_tokens"]+checkpoint["output_tokens"],200)
                self.assertEqual(checkpoint["authority"],"NOT_ESTABLISHED")
                from app import hlt_v2_rcv_manifest as manifest
                quota=manifest.local_budget_checkpoint(before_view,saved,rows)
                self.assertEqual(quota["budget"]["mutations_used"],18)
                self.assertEqual(quota["budget"]["judgments_used"],8)
                self.assertEqual(quota["budget"]["tokens_used"],200)
                self.assertEqual(quota["reservations_used"],8)
                self.assertEqual(quota["reservations_limit"],saved["budget"]["requests"])
                self.assertEqual(quota["reservations_remaining"],saved["budget"]["requests"]-8)
                self.assertEqual(quota["provider_lineage_sha256"],checkpoint["evidence_sha256"])
                self.assertEqual(quota["authority"],"NOT_ESTABLISHED")
                changed=copy.deepcopy(before_view)
                changed["runs"][rid]["budget"]["requests"]+=1
                with self.assertRaisesRegex(provider.BudgetError,"RCV_LOCAL_ORIGINAL_LIMITS"):
                    manifest.local_budget_checkpoint(changed,changed["runs"][rid],rows)
                changed=copy.deepcopy(before_view)
                changed["runs"][rid]["turns"]-=1
                with self.assertRaisesRegex(provider.BudgetError,"RCV_LOCAL_CUMULATIVE_COUNTS"):
                    manifest.local_budget_checkpoint(changed,changed["runs"][rid],rows)
                print("RCV01_LOCAL_BUDGET PASS original consent cumulative limits separate reservations",flush=True)

                self.assertEqual(provider.saved_provider_checkpoint(before_view,saved,rows),
                    checkpoint)
                bad_rows=copy.deepcopy(rows)
                # Use the actual linked reservation, not an unrelated ledger row.
                first=next(v for v in before_view[provider.ROOT].values() if v["run_id"]==rid)
                bad_rows[first["ledger_id"]].update(state="unknown",usage=None)
                with self.assertRaisesRegex(provider.BudgetError,"RCV_PROVIDER_CHECKPOINT_HOLD"):
                    provider.saved_provider_checkpoint(before_view,saved,bad_rows)
                bad_totals=copy.deepcopy(before_view)
                bad_totals["runs"][rid]["input_tokens"]+=1
                with self.assertRaisesRegex(provider.BudgetError,"RCV_PROVIDER_TOTAL_MISMATCH"):
                    provider.saved_provider_checkpoint(bad_totals,bad_totals["runs"][rid],rows)
                print("RCV01_PROVIDER_CHECKPOINT PASS eight decisions 200 tokens unknown and totals refused",flush=True)
                # Artificial historical snapshot at the last decision
                # boundary, after response/usage but before decision commit.
                partial=copy.deepcopy(before_view)
                sid0=p.session_id
                final=decisions[-1]
                pending=partial["hlt_v2_decisions"][sid0]["decisions"][-1]
                pending.update(answer=None,answer_sha256=None)
                prefix=partial["hlt_v2_sessions"][sid0]["ticks"]
                last_need=next(t["seq"] for t in prefix if t["result"]["state"]=="NEED_DECISION"
                    and t["result"]["request"]["request_sha256"]==final["request_sha256"])
                del prefix[last_need:]
                candidate=provider.reconstruct_saved_decision(partial,partial["runs"][rid],rows,
                    final["request_sha256"])
                self.assertEqual(candidate["answer"],final["answer"])
                self.assertFalse(candidate["already_committed"])
                self.assertIsNone(pending["answer"])
                bad=copy.deepcopy(partial)
                reserved=next(v for v in bad[provider.ROOT].values()
                    if v["decision_sha256"]==final["request_sha256"])
                reserved["request_sha256"]="f"*64
                # Both stored references changed; rebuild from actual context
                # must still reject the substituted request bytes.
                attempt=next(a for a in bad["runs"][rid]["hlt_provider_attempts"]
                    if a["reservation_id"]==candidate["reservation_id"])
                attempt["request_sha256"]="f"*64
                with self.assertRaisesRegex(provider.BudgetError,"RCV_REQUEST_BYTES_CHANGED"):
                    provider.reconstruct_saved_decision(bad,bad["runs"][rid],rows,final["request_sha256"])
                self.assertEqual(hs.read(),before_view)
                self.assertEqual(len(provider_calls),8)
                print("RCV01_DECISION_RECONSTRUCT PASS 8_exact plus_pending no_send no_commit",flush=True)
                bad=copy.deepcopy(before_view)
                bad['hlt_v2_sessions'][p.session_id]['ticks'][0]['result_sha256']='0'*64
                with self.assertRaises((ValueError,provider.BudgetError)):
                    view.v2_evidence_view(bad,sid)
                self.assertEqual(hs.read(),before_view)
                print("RCV01_V2_EVIDENCE PASS 18_committed 8_decisions ledger_match corrupted_digest_refused read_only",flush=True)
                print("CQ02_RECOVERY_E2E PASS canceled_to_fresh_two_cycles old_bytes_unchanged 18_ticks 8_mocked_AI 200_tokens",flush=True)
            finally:
                if fresh.lifecycle is not None:
                    fresh.stop(approved=True)
                    fresh.lifecycle._drain.join(timeout=15)
                    self.assertTrue(fresh.lifecycle.drained())
                    fresh.poll()
            self.assertEqual(snapshot(old.root),before)

    def test_rcv01_stopped_parent_joint_preview(self):
        self._joint_fixture("rcv_preview")

    def _joint_fixture(self,mode):
        preview=mode=="rcv_preview"
        exact_boundary=mode=="exact"
        reported_boundary=mode=="reported"
        reported=mode in ("reported","reported_normal","host_start","rcv_preview")
        threshold=100 if reported_boundary else 70 if exact_boundary else 30000
        policy=provider.REPORTED_POLICY if reported else provider.STRICT_POLICY
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq01_capacity_candidates as capacity
        import runner_hlt_v2_wire as lab_codec
        import runner_hlt_v2_host as lab_host
        import runner_hlt_v2_validators as lab_validators
        from runner_hlt_lifecycle import ListenerLifecycle
        import runner_hlt_v2_control as lab_control
        from runner_hlt_v2_records import RecordIO
        import runner_hlt_v2_journal as db
        import runner_hlt_v2_plan as planner
        import runner_hlt_journal as old_db
        import runner_synthetic_cycles as cycles
        import test_runner_zip_synthetic_cycles as fixture

        f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.s=lab_validators.bind_runtime(capacity.existing.scope)
        original_compute=f.s["pilot_compare"]
        def compute():
            f.computations+=1
            return original_compute()
        f.s["pilot_compare"]=compute
        (f.root/cycles.SESSION).write_bytes(lab_codec.canonical(f.session))
        record_io=RecordIO(f.root)
        snapshot=record_io.snapshot
        pair="a"*32;sid=f.session["session_id"];key=capacity.KEY
        ids=dict(pairing_id=pair,session_id=sid)
        old_db.provision(f.root,pair,sid,40)
        old_bytes=(f.root/old_db.NAME).read_bytes()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        hs=Store(FileFixtureVault(root/"hub.json"))
        hs.change(lambda state:state.setdefault("projects",{}).update(fixture={"root":str(root)}))
        lab_control.provision(f.root,pair,sid,approved=True)
        peer=lab_control.ControlHost(f.root,key,pair,sid,allowed=lambda:True,
                                    now=lambda:101,fixture_ephemeral=True)
        combined=lab_control.CombinedHost(peer)
        allowed=False;cancel=threading.Event()
        public=dict(state="WAITING",reason=None,completed_cycles=0)
        calls=[]
        def authority():return allowed
        def transition(answer):
            out=cycles.tick(f.root,f.session,f.s,now=lambda:101,authorized=lambda _:authority(),
                     execution_lock=f.lock,response=answer,record_io=record_io)
            public.update(state=out["state"],reason=out.get("reason"),
                          completed_cycles=out.get("completed_cycles"))
            return out
        def revoke():
            nonlocal allowed
            allowed=False
            if preview:
                from runner_rcv01_checkpoint_audit import _digest
                record_io.once(f.root/cycles.REVOKED,{"session_sha256":_digest(f.session)})
            return True
        lifecycle=ListenerLifecycle(combined,0)
        self.assertFalse(lifecycle.blocks_update())
        lifecycle.start()
        control_calls=[]
        def control_transport(port,raw):
            control_calls.append(codec.decode(raw)["op"])
            return client.control_post(port,raw)
        def transport(port,raw):
            calls.append(codec.decode(raw)["op"])
            return client.loopback_post(port,raw)
        link=None
        try:
            self.assertTrue(lifecycle.blocks_update())
            p=legacy.Pairing(lifecycle._server.server_port,pair,sid,key)
            cc=control.ControlClient(hs,p,transport=control_transport,
                                      allowed=lambda:True,now=lambda:101)
            binding=cc.setup("fixture")
            self.assertEqual(binding,peer.read_binding())
            contract=binding["contract_sha256"]
            cc.connection.invalidate()
            # Contract authentication alone must never create a data journal.
            self.assertFalse((f.root/db.NAME).exists())
            self.assertFalse(hs.read().get(client.NAMESPACE))
            def open_link(store,approved=True):
                return client.ExecutionLink(store,p,"fixture",approved=approved,
                    authorized=lambda:True,max_ticks=40,control_transport=control_transport,
                    data_transport=transport,now=lambda:101)
            with self.assertRaises(codec.CodecError):open_link(hs,approved=False)
            self.assertEqual(len(control_calls),4)
            with self.assertRaises(codec.CodecError):open_link(hs)
            self.assertFalse(hs.read().get(client.NAMESPACE))
            self.assertFalse((f.root/db.NAME).exists())
            # Separate explicit fixture authority, not granted by control HTTP.
            db.provision(f.root,pair,sid,40,profile=lab_codec.PROFILE,contract_sha256=contract)
            with self.assertRaisesRegex(ValueError,"PROFILE_MISMATCH"):
                db.status(f.root,pair,sid,lab_codec.PROFILE,contract_sha256="0"*64)
            args=dict(root=f.root,key=key,pairing=pair,session=f.session,runtime=f.s,
                now=lambda:101,pin=peer.read_binding,authorized=authority,can_read=authority,
                snapshot=snapshot,transition=transition,mutation_lock=threading.Lock(),
                cancel=cancel,revoke=revoke,public_status=lambda:dict(public),
                app_version="CQ2_FIXTURE",fixed_result_bound=f.s["pilot_expected"]())
            host=lab_host.Host(fixture_ephemeral=True,**args)
            allowed=True
            combined.attach(host,approved=True)
            from app.foundation_runtime import Control,Scheduler
            from app.collaboration_ledger import Ledger
            import time,hashlib
            ledger=Ledger(FileFixtureVault(root/"ledger.json"))
            ledger_lock=threading.RLock()
            scheduler=Scheduler()
            roles={stage:dict(provider="DeepSeek",model="deepseek-flash") if stage in ("CRITIQUE","REASSESS")
                   else dict(provider="GPT",model="fixture-gpt") for stage in legacy.STAGES}
            from app.siwc_login import Session
            from app.siwc_desktop_core import account_key
            from app.deepseek_provider import DeepSeekClient
            from unittest.mock import patch
            session=Session("fixture","subject","secret","id","refresh",
                            "resource.invoke chatgpt.tokens.use.direct",time.time()+300)
            ds=DeepSeekClient("sk-syntheticfixture")
            identity={"GPT":account_key(session),"DeepSeek":ds.account_identity()}
            provider_calls=[]
            if reported:
                before=hs.read()
                peer_deadline=client.fresh_execution_deadline(hs,p,"fixture",allowed=lambda:True,
                    now=lambda:101,control_transport=control_transport,data_transport=transport)
                self.assertEqual(peer_deadline,f.session["expires"])
                self.assertEqual(hs.read(),before)
                self.assertFalse(hs.read().get(client.NAMESPACE))
                self.assertEqual(calls.count("tick"),0)
                print("CQ02_PEER_DEADLINE PASS signed read_only no_grant_or_tick",flush=True)
            if mode=="host_start":
                # Exercise the actual fresh installed host entry, not a
                # manually provisioned consent or manually resumed Runtime.
                original=provider.ReportedProviderDecision.__call__
                def mocked_transport(adapter,q,runtime):
                    answer=f.answer(dict(state="NEED_DECISION",request=q,
                                         completed_cycles=q["cycle"]-1))
                    payload=answer["payload"]
                    if q["cycle"]==2 and q["stage"]=="PLAN":
                        prior=q["context"]["previous"]["response"]
                        for dest,src in (("question","next_question"),("method","next_method"),
                                ("expected_evidence","next_expected_evidence"),("stop_condition","next_stop_condition")):
                            payload[dest]=prior[src]
                    model=dict(payload);template=legacy.trading_lab_template(q)
                    if q["stage"]=="ANALYSIS":
                        model["numeric_claims"]=[dict(field=k,value=v,unit=legacy.HLT_MEASUREMENT_UNITS[k])
                                                 for k,v in template["observed"].items()]
                    response=dict(status="completed",output=[dict(type="message",role="assistant",
                        content=[dict(type="output_text",text=json.dumps(model,ensure_ascii=False))])],
                        usage=dict(input_tokens=10,output_tokens=15))
                    role=roles[q["stage"]];is_gpt=role["provider"]=="GPT"
                    opener="app.siwc_transport.build_opener" if is_gpt else "app.deepseek_provider.build_opener"
                    parser="app.siwc_transport.parse_http_response" if is_gpt else "app.deepseek_provider.parse_sse"
                    with patch(opener) as net,patch(parser,return_value=response):
                        net.return_value.open.return_value.__enter__.return_value.headers.get_content_type.return_value="text/event-stream"
                        assembled=original(adapter,q,runtime)
                        self.assertEqual(net.return_value.open.call_count,1)
                        provider_calls.append(role["provider"])
                        return assembled
                kwargs=dict(allowed=lambda:True,roles=roles,provider_identity=identity,
                    current_identity=lambda:identity,catalog=[{"slug":"fixture-gpt"}],
                    session_for=lambda:session,deepseek_client=ds,capability_ready=lambda:True,
                    now=lambda:101,control_transport=control_transport,data_transport=transport)
                before=hs.read();before_calls=(len(calls),len(control_calls))
                with self.assertRaises(provider.BudgetError):
                    provider.start_reported_host(hs,p,"fixture",scheduler,Control(),ledger,ledger_lock,
                        approved=False,**kwargs)
                self.assertEqual(hs.read(),before)
                self.assertEqual((len(calls),len(control_calls)),before_calls)
                with patch.object(provider.ReportedProviderDecision,"__call__",mocked_transport):
                    rid=provider.start_reported_host(hs,p,"fixture",scheduler,Control(),ledger,ledger_lock,
                        approved=True,**kwargs)
                    until=time.monotonic()+60
                    while time.monotonic()<until:
                        with scheduler.lock:
                            if not scheduler.jobs:break
                        time.sleep(.02)
                    else:self.fail("fresh host did not finish")
                state=hs.read();saved=state["runs"][rid]
                cfg=state[provider.EXECUTION_CONSENTS][sid]
                self.assertTrue(cfg["revoked"])
                self.assertEqual(cfg["deadline"],f.session["expires"])
                self.assertEqual(saved["hlt_terminal"]["completed_cycles"],2)
                self.assertEqual((saved["turns"],saved["tools"],saved["requests"]),(18,18,8))
                self.assertEqual((saved["input_tokens"],saved["output_tokens"],saved["usage_missing"]),(80,120,0))
                self.assertEqual((provider_calls.count("GPT"),provider_calls.count("DeepSeek")),(5,3))
                self.assertEqual(f.computations,1)
                self.assertEqual(calls.count("tick"),18)
                self.assertEqual(calls.count("stop"),1)
                self.assertEqual(state[provider.EXECUTION_STOPS][sid]["state"],"STOPPED")
                self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
                self.assertEqual((f.root/old_db.NAME).read_bytes(),old_bytes)
                self.assertEqual(saved["hlt_memory_capture"]["count"],7)
                print("CQ02_FRESH_HOST PASS two_cycles 18_ticks 8_AI_mocked 200_tokens one_stop no_manual_runtime",flush=True)
                return
            consent=provider.ExecutionConsent.provision(hs,p,"fixture",issued=100,deadline=700,
                roles=roles,provider_identity=identity,catalog=[{"slug":"fixture-gpt"}],
                current_identity=lambda:identity,approved=True,capability_ready=lambda:True,
                tokens=threshold,policy=policy,
                reported_capability_ready=lambda:reported)
            def prepare():
                return provider.prepare_consented_execution(consent,scheduler,Control(),
                    allowed=lambda:True,control_transport=control_transport,
                    data_transport=transport,now=lambda:101)
            link,rt,dj=prepare()
            j=link.journal;c=link.client
            self.assertEqual(hs.read()[provider.EXECUTION_LAUNCHES][sid]["run_id"],rt.id)
            self.assertEqual(rt.budget.tokens,threshold)
            self.assertEqual(consent.snapshot()["policy"],policy)
            def fixture_bound(name,model,body):
                self.assertIn(dict(provider=name,model=model),roles.values())
                return dict(input_bound=30,output_bound=40,request_sha256=hashlib.sha256(body).hexdigest(),
                            evidence="ARTIFICIAL_EXACT_BOUND_NOT_PROVIDER_PROOF")
            decisions=0;long_fields=0;max_prompt=0
            def decide(q,runtime):
                nonlocal decisions,long_fields,max_prompt
                answer=f.answer(dict(state="NEED_DECISION",request=q,
                                     completed_cycles=q["cycle"]-1))
                payload=answer["payload"];template=legacy.trading_lab_template(q)
                prompt=provider.prepare_prompt(q,template)
                max_prompt=max(max_prompt,len(prompt))
                if q["cycle"]==2 and q["stage"]=="PLAN":
                    prior=q["context"]["previous"]["response"]
                    for dest,src in (("question","next_question"),("method","next_method"),
                            ("expected_evidence","next_expected_evidence"),("stop_condition","next_stop_condition")):
                        payload[dest]=prior[src]
                else:
                    for obj,k in capacity.fields(payload,q["stage"]):
                        marker=f"{q['cycle']}:{q['stage']}:{k}:"
                        obj[k]=marker+capacity.sample("判",600-len(marker))
                        long_fields+=1
                model=dict(payload)
                if q["stage"]=="ANALYSIS":
                    model["numeric_claims"]=[dict(field=k,value=v,unit=legacy.HLT_MEASUREMENT_UNITS[k])
                                             for k,v in template["observed"].items()]
                    prompt=provider.prepare_prompt(q,template,typed_analysis=True)
                    max_prompt=max(max_prompt,len(prompt))
                    checked=provider.verify_analysis(runtime.store.read(),runtime.id,q,model["numeric_claims"])
                    self.assertEqual(checked["status"],"ALL_TYPED_VALUES_MATCH")
                    wrong=[dict(x) for x in model["numeric_claims"]];wrong[0]["value"]+=1
                    self.assertEqual(provider.verify_analysis(runtime.store.read(),runtime.id,q,wrong)["status"],"HOLD_MISMATCH")
                raw=prompt.encode("utf-8")
                role=roles[q["stage"]]
                if reported:
                    response=dict(status="completed",output=[dict(type="message",role="assistant",
                        content=[dict(type="output_text",text=json.dumps(model,ensure_ascii=False))])],
                        usage=dict(input_tokens=95,output_tokens=20) if reported_boundary
                        else dict(input_tokens=10,output_tokens=15))
                    is_gpt=role["provider"]=="GPT"
                    opener="app.siwc_transport.build_opener" if is_gpt else "app.deepseek_provider.build_opener"
                    parser="app.siwc_transport.parse_http_response" if is_gpt else "app.deepseek_provider.parse_sse"
                    adapter=provider.ReportedProviderDecision(consent,ledger,ledger_lock,
                        catalog=[{"slug":"fixture-gpt"}],session_for=lambda:session,
                        deepseek_client=ds,now=lambda:101)
                    with patch(opener) as net,patch(parser,return_value=response):
                        net.return_value.open.return_value.__enter__.return_value.headers.get_content_type.return_value="text/event-stream"
                        assembled=adapter(q,runtime)
                        self.assertEqual(net.return_value.open.call_count,1)
                        sent=json.loads(net.return_value.open.call_args.args[0].data)
                        self.assertEqual(sent["input"],[dict(role="user",content=prompt)])
                        self.assertEqual(sent["model"],role["model"])
                        provider_calls.append(role["provider"])
                else:
                    response=provider.execute_bounded_request(runtime,ledger,ledger_lock,provider=role["provider"],
                        model=role["model"],decision_sha256=q["request_sha256"],
                        request_body=raw,authorized=lambda:consent.egress(role["provider"],role["model"],q,101),
                        send=lambda body:dict(text=json.dumps(model,ensure_ascii=False),
                            usage=dict(input_tokens=30,output_tokens=40) if exact_boundary
                            else dict(input_tokens=10,output_tokens=15)),bound_adapter=fixture_bound)
                    assembled=provider.validate_decision_response(q,runtime,response)
                self.assertEqual(assembled,payload)
                decisions+=1
                return assembled
            before=hs.read()
            with self.assertRaisesRegex(provider.BudgetError,"UNSUPPORTED_CAPABILITY"):
                provider.submit_execution(link,rt,dj,scheduler,allowed=lambda:True,decide=decide)
            self.assertEqual(hs.read(),before)
            self.assertFalse(scheduler.jobs)
            # Preserve the first checkpoint, then reopen the durable link and
            # Runtime using the existing restart path before scheduling.
            rt.on_tool()
            first=link.tick(None)
            rt.data.update(turns=1,phase="checkpoint",last_answer=first["state"])
            rt.state("stopped")
            link.close()
            hs=Store(FileFixtureVault(root/"hub.json"))
            consent=provider.ExecutionConsent(hs,p,"fixture",current_identity=lambda:identity,
                capability_ready=lambda:True,policy=policy,reported_capability_ready=lambda:reported)
            previous_run=rt.id
            link,rt,dj=prepare()
            j=link.journal
            self.assertEqual(rt.id,previous_run)
            self.assertEqual(j.next_seq(),2)
            def continue_at_checkpoint():
                # Stop before the next operation, after the fixed receipt is
                # durable on both peers. Do not fabricate or truncate journals.
                if not preview:return True
                ticks=j.snapshot()["ticks"]
                return not any(t["result"] is not None and
                    t["result"].get("stage")=="FIXED_COMPUTATION" for t in ticks)
            provider.submit_execution(link,rt,dj,scheduler,allowed=continue_at_checkpoint,
                decide=decide,capability_ready=lambda:True,consent=consent)
            until=time.monotonic()+60
            while time.monotonic()<until:
                with scheduler.lock:
                    if not scheduler.jobs:break
                time.sleep(.02)
            else:self.fail("scheduler did not finish bounded fixture")
            saved=hs.read()["runs"][rt.id]
            self.assertFalse(consent.active(101))
            self.assertTrue(hs.read()[provider.EXECUTION_CONSENTS][sid]["revoked"])
            stop=hs.read()[provider.EXECUTION_STOPS][sid]
            self.assertEqual(stop["state"],"STOPPED")
            self.assertEqual(stop["reason"],"REVOKED")
            self.assertTrue(hs.read()[client.NAMESPACE][sid]["stop_latched"])
            self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
            self.assertEqual(calls.count("stop"),1)
            before_terminal=hs.read()
            before_calls=(len(control_calls),len(calls))
            self.assertEqual(provider.stop_consented_peer(consent,control_transport=control_transport,
                data_transport=transport,now=lambda:101),"STOPPED")
            self.assertEqual((len(control_calls),len(calls)),before_calls)
            self.assertEqual(hs.read(),before_terminal)
            print("CQ02_PEER_STOP PASS signed_revocation durable_once no_replay",flush=True)
            with self.assertRaisesRegex(provider.BudgetError,"EXECUTION_AUTHORITY"):prepare()
            self.assertEqual(hs.read(),before_terminal)
            print("CQ02_CONSENT_START PASS durable_claim same_run_resume role_bound terminal_revocation",flush=True)
            if preview:
                from app import hlt_v2_rcv_manifest as manifest
                import runner_rcv01_manifest as lab_manifest
                from runner_rcv01_checkpoint_audit import audit_prefix,preview_child_baseline
                before=hs.read();saved=before["runs"][rt.id]
                lab_before=snapshot()
                parent_args=dict(pairing_id=pair,session_id=sid,contract_sha256=contract)
                audited=audit_prefix(f.root,f.s,describe=True,**parent_args)
                self.assertFalse(audited["terminal"])
                self.assertTrue(audited["revoked"] and audited["journal_stopped"])
                self.assertEqual(f.computations,1)
                common=provider.saved_common_prefix(before,saved)
                self.assertEqual(common["common_prefix_sha256"],audited["common_prefix_sha256"])
                local=manifest.local_budget_checkpoint(before,saved,ledger._rows()[1])
                b=dict(local["budget"],reservations_limit=local["reservations_limit"],
                       reservations_used=local["reservations_used"])
                cp=audited["checkpoint"]
                self.assertEqual(b["judgments_used"],cp["saved_decisions"])
                # Kernel/storage and fresh-child identities are synthetic
                # candidate inputs, not authenticated execution authority.
                kw=dict(common=common,provider_lineage_sha256=local["provider_lineage_sha256"],
                    kernel_sha256="4"*64,storage_binding_sha256=None,budget=b,schema=2)
                e=manifest.checkpoint_evidence(cp,**kw)
                self.assertEqual(codec.canonical(e),codec.canonical(lab_manifest.checkpoint_evidence(cp,**kw)))
                child=dict(profile_sha256=codec.PROFILE_SHA256,pairing_id="c"*32,
                    session_id="d"*32,contract_sha256="f"*64)
                opts=dict(consent_sha256="5"*64,issued=102,expires=699,now=103,
                    allowances=dict(mutations=2,judgments=1,tokens=100,reservations=1),
                    consumed_parent_ids=frozenset())
                auth=manifest.child_authorization(e,child,**opts)
                self.assertEqual(codec.canonical(auth),codec.canonical(lab_manifest.child_authorization(e,child,**opts)))
                sess=dict(f.session,session_id=child["session_id"],issued=102,expires=699)
                result=preview_child_baseline(f.root,f.s,**parent_args,evidence=e,
                    candidate=auth,child_session=sess,now=103)
                self.assertEqual(result["next_step"]["stage"],"ANALYSIS")
                self.assertTrue(result["fixed_result_reused"])
                self.assertEqual(result["minimum_next_mutations"],2)
                self.assertEqual(result["authority"],"NOT_ESTABLISHED")
                short=manifest.child_authorization(e,child,**dict(opts,
                    allowances=dict(opts["allowances"],mutations=1)))
                with self.assertRaisesRegex(ValueError,"INSUFFICIENT_NEXT_TICKS"):
                    preview_child_baseline(f.root,f.s,**parent_args,evidence=e,
                        candidate=short,child_session=sess,now=103)
                self.assertEqual(snapshot(),lab_before)
                self.assertEqual(hs.read(),before)
                self.assertEqual(f.computations,1)
                self.assertEqual(len(provider_calls),cp["saved_decisions"])
                print("RCV01_STOPPED_PARENT_PREVIEW PASS actual saved nonterminal prefix and quota fixed result reused no authority",flush=True)
                return
            if exact_boundary or reported_boundary:
                self.assertEqual(saved["state"],"needs_review")
                self.assertEqual(saved["phase"],"response_received")
                self.assertEqual((saved["turns"],saved["tools"],saved["requests"]),(1,1,1))
                self.assertEqual((saved["input_tokens"],saved["output_tokens"],saved["usage_missing"]),
                                 (95,20,0) if reported_boundary else (30,40,0))
                rows=dj.snapshot()["decisions"]
                self.assertEqual(len(rows),1)
                self.assertIsNotNone(rows[0]["answer"])
                self.assertIsNotNone(rows[0]["answer_sha256"])
                self.assertEqual(len(hs.read()[provider.ROOT]),1)
                self.assertEqual(next(iter(hs.read()[provider.ROOT].values()))["state"],"SETTLED")
                self.assertEqual(decisions,1)
                self.assertEqual(calls.count("tick"),1)
                self.assertEqual(calls.count("stop"),1)
                self.assertEqual(f.computations,0)
                if reported_boundary:
                    row=next(iter(hs.read()[provider.ROOT].values()))
                    self.assertTrue(row["threshold_reached"])
                    self.assertEqual(row["budget_policy"],policy)
                    self.assertEqual(provider_calls,["GPT"])
                    print("CQ02_REPORTED_BOUNDARY PASS actual_115_over_100 saved_decision no_extra_tick",flush=True)
                else:print("CQ02_EXACT_BOUNDARY PASS saved_decision no_extra_tick no_replay",flush=True)
                return
            self.assertIn(saved["state"],("completed","stopped"))
            self.assertEqual(saved["hlt_terminal"]["completed_cycles"],2)
            self.assertEqual((saved["turns"],saved["tools"],saved["requests"]), (18,18,8))
            self.assertEqual((saved["input_tokens"],saved["output_tokens"],saved["usage_missing"]),(80,120,0))
            self.assertEqual(len(dj.snapshot()["decisions"]),8)
            self.assertEqual(len(hs.read()[provider.ROOT]),8)
            self.assertTrue(all(x["state"]=="SETTLED" for x in hs.read()[provider.ROOT].values()))
            self.assertEqual(decisions,8)
            if reported:
                self.assertEqual(provider_calls.count("GPT"),5)
                self.assertEqual(provider_calls.count("DeepSeek"),3)
                self.assertTrue(all(x["budget_policy"]==policy for x in hs.read()[provider.ROOT].values()))
                print("CQ02_REPORTED_ADAPTER PASS two_cycles actual_transport_entry mocked_http GPT5 DeepSeek3",flush=True)
            from app.foundation_store import LocalKnowledge
            self.assertEqual(saved["hlt_memory_capture"]["status"],"CAPTURED")
            self.assertEqual(saved["hlt_memory_capture"]["count"],7)
            checks=[a for a in saved["hlt_provider_attempts"] if a["stage"]=="ANALYSIS"]
            self.assertEqual(len(checks),2)
            self.assertEqual(sum(len(a["numeric_review"]["comparisons"]) for a in checks),14)
            reopened=Store(FileFixtureVault(root/"hub.json"))
            knowledge=LocalKnowledge(reopened,"fixture")
            # Run the exact installed GUI source-routing methods against
            # saved evidence, without constructing a Tk window or contacting AI.
            import ast
            from types import SimpleNamespace
            from app.foundation_runtime import local_run_memory
            from app.siwc_protocol import ProtocolError
            methods={"memory_evidence_projection","memory_knowledge_facts","memory_capture_knowledge"}
            def select_class(path,name):
                tree=ast.parse((Path(__file__).resolve().parent/path).read_text(encoding="utf-8"))
                cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==name)
                cls.body=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in methods]
                if name=="FoundationApp":cls.bases=[]
                return cls
            loader_calls=[]
            def load_v2():
                loader_calls.append("v2")
                return {"v2_provider":provider}
            ns=dict(hlt_v2_modules=load_v2,ProtocolError=ProtocolError)
            tree=ast.Module(body=[select_class("app/foundation_ui.py","FoundationApp"),
                                  select_class("app/integrated_ui.py","IntegratedApp")],type_ignores=[])
            exec(compile(tree,"<installed memory routes>","exec"),ns)
            owner=ns["IntegratedApp"]()
            owner.store=reopened
            old_calls=[]
            owner.hlt_link=SimpleNamespace(hlt=SimpleNamespace(
                local_knowledge_facts=lambda *args:old_calls.append("facts") or [],
                local_memory_projection=lambda *args:old_calls.append("view") or {"legacy":True},
                capture_local_knowledge=lambda *args:old_calls.append("capture")))
            before_view=reopened.read()
            self.assertEqual(owner.memory_knowledge_facts(before_view,"fixture","a"*32),[])
            self.assertEqual(owner.memory_evidence_projection(before_view,{"conversation":"hlt:legacy"}),{"legacy":True})
            self.assertEqual(old_calls,["facts","view"])
            self.assertEqual(loader_calls,[])
            view=local_run_memory(reopened,rt.id,project="fixture",conversation="hlt-v2:"+sid,
                                  evidence_projector=owner.memory_evidence_projection)
            self.assertEqual(view["measurements"]["status"],"RECEIPT_BOUND")
            self.assertEqual(len(view["measurements"]["results"]),2)
            self.assertEqual(view["external_egress"],"NOT_AUTHORIZED")
            self.assertEqual(view["authority"],"NOT_ESTABLISHED")
            self.assertEqual(knowledge.find(owner.memory_knowledge_facts)["total"],7)
            self.assertEqual(reopened.read(),before_view)
            self.assertEqual(owner.memory_capture_knowledge("fixture",rt.id)["count"],7)
            self.assertEqual(reopened.read(),before_view)
            self.assertEqual(old_calls,["facts","view"])
            self.assertEqual(knowledge.find(provider.knowledge_facts)["total"],7)
            print("CQ02_MEMORY_GUI_ROUTE PASS legacy_default v2_readback seven_facts local_only",flush=True)
            self.assertEqual(provider.capture_terminal_memory(reopened,"fixture",rt.id)["knowledge_ids"],
                             saved["hlt_memory_capture"]["knowledge_ids"])
            # Tamper only a copied local snapshot, never the original results.
            import copy
            altered=copy.deepcopy(reopened.read())
            altered["runs"][rt.id]["hlt_provider_attempts"][0]["response_validation"]="REJECTED"
            # Numeric review corruption must prevent new capture in a disposable copy.
            a=next(a for a in altered["runs"][rt.id]["hlt_provider_attempts"] if a["stage"]=="ANALYSIS")
            a["numeric_review"]["status"]="HOLD_MISMATCH"
            bad=Store(FileFixtureVault(root/"bad-memory.json"))
            bad.change(lambda s:s.update(altered))
            before_bad=bad.read()
            with self.assertRaises(provider.BudgetError):provider.capture_terminal_memory(bad,"fixture",rt.id)
            self.assertEqual(bad.read(),before_bad)
            owner.store=bad
            with self.assertRaises(provider.BudgetError):owner.memory_capture_knowledge("fixture",rt.id)
            self.assertEqual(bad.read(),before_bad)
            print("CQ02_TYPED_MEMORY PASS 14_matches 7_unique_facts durable_reopen no_duplicate mismatch_refused",flush=True)
            # A terminal STOPPED run must not reopen the execution adapter.
            # Renew only the control proof for explicit status/stop/receipt.
            cc=control.ControlClient(hs,p,transport=control_transport,
                allowed=lambda:True,now=lambda:101)
            cc.reconnect()
            j=client.Journal(hs,p,"fixture",contract_sha256=contract,
                pin_reader=cc.connection.read)
            c=client.Client(j,allowed=lambda op:op in ("status","stop","receipt"),
                transport=transport,now=lambda:101)
            self.assertEqual(len(j.snapshot()["ticks"]),18)
            for entry in j.snapshot()["ticks"]:
                self.assertEqual(entry["result_sha256"],lab_codec.journal_result_digest(entry["result"]))
            self.assertEqual(f.computations,1)
            self.assertEqual(db.status(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract)["next_seq"],19)
            self.assertEqual(len(j.snapshot()["ticks"]),18)
            self.assertEqual((f.root/old_db.NAME).read_bytes(),old_bytes)
            status=c.call("status")
            self.assertEqual(status["completed_cycles"],2)
            self.assertEqual(status["state"],"STOPPED")
            self.assertFalse(status["authorized"])
            self.assertEqual(calls.count("stop"),1)
            last=j.snapshot()["ticks"][-1]
            self.assertEqual(c.call("receipt",{"seq":last["seq"],"request_sha256":last["request_sha256"]})["state"],"METADATA_ONLY")
            self.assertEqual(calls.count("tick"),18)
            self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
            self.assertTrue(lifecycle.blocks_update())
            self.assertEqual(f.computations,1)
            print("CQ02_JOINT_HTTP "+json.dumps(dict(cycles=2,ticks=18,decisions=decisions,
                actual_compute=1,long_fields=long_fields,max_prompt_chars=max_prompt,
                http_calls=len(calls),control_http_calls=len(control_calls),same_port_control=True,
                explicit_execution_link=True,consented_start=True,peer_stop_confirmed=True,scheduler=True,strict_reservations=8,typed_matches=14,knowledge_facts=7,fixture_usage_tokens=200,hub_saved=18,lab_sqlite_saved=18,legacy_unchanged=True,
                independent_dispatch=True,fixture_listener=False,independent_control=True,
                lab_host_candidate=True,product_source_modules=True,
                dynamic_kernel_clone=False,ast_validator_rewrite=False,
                contract_bound_sqlite=True,
                real_ai=0,activated=False),sort_keys=True),flush=True)
        finally:
            if link is not None:link.close()
            lifecycle.begin_drain()
            lifecycle._drain.join(timeout=15)
            self.assertTrue(lifecycle.drained())
            self.assertFalse(lifecycle.blocks_update())
        self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
        print("CQ02_JOINT_LIFECYCLE PASS actual_lab_host drain update_gate durable_stop fixture_only",flush=True)
