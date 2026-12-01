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
import types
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
    def test_two_cycles_actual_dispatch_and_sqlite(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq01_capacity_candidates as capacity
        import runner_hlt_v2_wire as lab_codec
        import runner_hlt_v2_host as lab_host
        import runner_hlt_v2_validators as lab_validators
        from runner_hlt_lifecycle import ListenerLifecycle
        import runner_hlt_v2_contract as lab_control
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
        def snapshot():
            return {name:(f.root/name).read_bytes() for name in planner.FILES
                    if (f.root/name).exists()}
        def read(path):return lab_codec.decode(path.read_bytes())
        def once(path,value):
            raw=lab_codec.canonical(value)
            if len(raw)>lab_codec.LIMIT:raise ValueError("CAPACITY:RECORD")
            with path.open("xb") as stream:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
        record_io=types.SimpleNamespace(directory=cycles._directory,read=read,once=once,
            exists=os.path.lexists,mkdir=lambda path:path.mkdir(exist_ok=True),
            encode_decision=lambda obj:json.dumps(obj,ensure_ascii=False))
        pair="a"*32;sid=f.session["session_id"];key=capacity.KEY
        ids=dict(pairing_id=pair,session_id=sid)
        old_db.provision(f.root,pair,sid,40)
        old_bytes=(f.root/old_db.NAME).read_bytes()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        hs=Store(FileFixtureVault(root/"hub.json"))
        lab_root=root/"lab-control"
        lab_root.mkdir()
        offers=(control.offer("HUB","1"*32),lab_control.offer("2"*32))
        t=control.transcript(*offers,**ids)
        lt=lab_control.transcript(*offers,pair,sid)
        self.assertEqual(codec.canonical(t),lab_codec.canonical(lt))
        contract=control.digest(t)
        self.assertEqual(contract,lab_control.digest(lt))
        proofs=dict(hub_confirmation=control.confirmation(key,"HUB",t),
                    lab_confirmation=lab_control.confirmation(key,"LAB",lt))
        hp=control.pin_candidate(key,"HUB",*offers,**ids,**proofs)
        lp=lab_control.candidate(key,*offers,pair,sid,proofs["hub_confirmation"],proofs["lab_confirmation"])
        control.save_pin(hs,key,"HUB",hp,**ids)
        lab_control.save_pin(lab_root,key,pair,sid,lp)
        self.assertEqual(hp["body"]["contract"],lp["body"]["contract"])
        db.provision(f.root,pair,sid,40,profile=lab_codec.PROFILE,contract_sha256=contract)
        with self.assertRaisesRegex(ValueError,"PROFILE_MISMATCH"):
            db.status(f.root,pair,sid,lab_codec.PROFILE,contract_sha256="0"*64)
        allowed=True;cancel=threading.Event()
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
            return True
        outer=self
        # Control transcript uses pairing/session/key, not the port.
        # The ephemeral fixture port is assigned by the actual Lab listener.
        p=legacy.Pairing(1,pair,sid,key)
        hc=control.ConnectionProof(hs,p,"HUB")
        lc=lab_control.Connection(lab_root,key,pair,sid)
        def connect():
            ch=hc.begin();hc.accept(lab_control.proof(lab_root,key,pair,sid,ch))
            ch=lc.begin();lc.accept(control.proof(hs,key,"HUB",challenge=ch,**ids))
            outer.assertEqual(hc.read(),lc.read())
        connect()
        def pin():
            return lc.read()
        args=dict(root=f.root,key=key,pairing=pair,session=f.session,runtime=f.s,
            now=lambda:101,pin=pin,authorized=authority,can_read=authority,
            snapshot=snapshot,transition=transition,mutation_lock=threading.Lock(),
            cancel=cancel,revoke=revoke,public_status=lambda:dict(public),
            app_version="CQ2_FIXTURE",fixed_result_bound=f.s["pilot_expected"]())
        host=lab_host.Host(fixture_ephemeral=True,**args)
        lifecycle=ListenerLifecycle(host,0)
        self.assertFalse(lifecycle.blocks_update())
        lifecycle.start()
        try:
            self.assertTrue(lifecycle.blocks_update())
            p=legacy.Pairing(lifecycle._server.server_port,pair,sid,key)
            def transport(port,raw):
                calls.append(codec.decode(raw)["op"])
                return client.loopback_post(port,raw)
            kw=dict(contract_sha256=control.digest(t),pin_reader=hc.read)
            j=client.Journal(hs,p,"fixture",create=True,max_ticks=40,**kw)
            c=client.Client(j,allowed=lambda op:authority() or op in ("status","receipt","stop"),
                            transport=transport,now=lambda:101)
            self.assertEqual(c.call("status")["next_seq"],1)
            answer=None;decisions=0;long_fields=0;max_prompt=0
            for n in range(1,31):
                seq=j.next_seq()
                self.assertEqual(seq,n)
                out=c.call("tick",{"response":answer},seq=seq)
                self.assertEqual(c.reconcile(),"FOUND")
                pending=j.snapshot()["ticks"][-1]
                self.assertEqual(pending["result"],out)
                self.assertEqual(pending["result_sha256"],lab_codec.journal_result_digest(out))
                if n==1:
                    # Reopen Hub journal and both pin stores, reauthenticate,
                    # then continue without replaying the confirmed tick.
                    hc.invalidate();lc.invalidate()
                    hs=Store(FileFixtureVault(root/"hub.json"))
                    hc=control.ConnectionProof(hs,p,"HUB")
                    lc=lab_control.Connection(lab_root,key,pair,sid)
                    connect();kw["pin_reader"]=hc.read
                    j=client.Journal(hs,p,"fixture",**kw)
                    c=client.Client(j,allowed=lambda op:authority() or op in ("status","receipt","stop"),
                                    transport=transport,now=lambda:101)
                    self.assertEqual(j.next_seq(),2)
                if out["state"] in ("COMPLETE","STOPPED"):
                    self.assertEqual(out["completed_cycles"],2);break
                answer=None
                if out["state"]=="NEED_DECISION":
                    q=out["request"];answer=f.answer(out);payload=answer["payload"]
                    template=legacy.trading_lab_template(q)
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
                    answer["payload"]=provider.assemble_payload(payload,template,q)
                    self.assertEqual(answer["payload"],payload)
                    decisions+=1
            else:self.fail("finite chain exceeded")
            self.assertEqual(n,18);self.assertEqual(decisions,8)
            self.assertEqual(f.computations,1)
            self.assertEqual(db.status(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract)["next_seq"],19)
            self.assertEqual(len(j.snapshot()["ticks"]),18)
            self.assertEqual((f.root/old_db.NAME).read_bytes(),old_bytes)
            self.assertEqual(c.call("status")["completed_cycles"],2)
            self.assertEqual(c.call("stop")["state"],"STOPPED")
            self.assertEqual(c.call("status")["state"],"STOPPED")
            last=j.snapshot()["ticks"][-1]
            self.assertEqual(c.call("receipt",{"seq":last["seq"],"request_sha256":last["request_sha256"]})["state"],"METADATA_ONLY")
            self.assertEqual(calls.count("tick"),18)
            self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
            self.assertTrue(lifecycle.blocks_update())
            self.assertEqual(f.computations,1)
            print("CQ02_JOINT_HTTP "+json.dumps(dict(cycles=2,ticks=18,decisions=decisions,
                actual_compute=1,long_fields=long_fields,max_prompt_chars=max_prompt,
                http_calls=len(calls),hub_saved=18,lab_sqlite_saved=18,legacy_unchanged=True,
                independent_dispatch=True,fixture_listener=False,independent_control=True,
                lab_host_candidate=True,product_source_modules=True,
                dynamic_kernel_clone=False,ast_validator_rewrite=False,
                contract_bound_sqlite=True,
                real_ai=0,activated=False),sort_keys=True),flush=True)
        finally:
            lifecycle.begin_drain()
            lifecycle._drain.join(timeout=15)
            self.assertTrue(lifecycle.drained())
            self.assertFalse(lifecycle.blocks_update())
        self.assertTrue(db.stopped(f.root,pair,sid,lab_codec.PROFILE,contract_sha256=contract))
        print("CQ02_JOINT_LIFECYCLE PASS actual_lab_host drain update_gate durable_stop fixture_only",flush=True)
