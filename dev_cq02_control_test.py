"""Finite candidate control exchange: no research, grants or live provider."""
import tempfile
import unittest
from pathlib import Path
from app import hlt_v2_contract as c
from app import hlt_v2_client as wire
from app import hlt_v2_codec as codec
from app import hlt_local as old
from app.foundation_store import Store
from dev_cq02_g3_test import FileFixtureVault


class ControlTests(unittest.TestCase):
    def test_explicit_setup_reconnect_and_uncertainty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            hs=Store(FileFixtureVault(root/"hub.json"))
            ls=Store(FileFixtureVault(root/"lab.json"))
            hs.change(lambda s:s.setdefault("projects",{}).update(p={"root":str(root)}))
            p=old.Pairing(47831,"a"*32,"b"*32,b"x"*32)
            ids=dict(pairing_id=p.pairing_id,session_id=p.session_id)
            lc=c.ConnectionProof(ls,p,"LAB")
            pending=[];calls=[];seen=set()
            def peer(port,raw):
                self.assertEqual(port,p.port)
                q=c.verify_control_request(raw,p,101)
                self.assertNotIn(q["request_id"],seen);seen.add(q["request_id"])
                op=q["op"];b=q["body"];calls.append(op)
                if op=="OFFER":
                    self.assertFalse(pending)
                    lab=c.offer("LAB","2"*32)
                    t=c.transcript(b["hub"],lab,**ids)
                    pending.extend([b["hub"],lab])
                    out=dict(lab=lab,lab_confirmation=c.confirmation(p.key,"LAB",t))
                elif op=="CONFIRM":
                    self.assertEqual(pending,[b["hub"],b["lab"]]);pending.clear()
                    pin=c.pin_candidate(p.key,"LAB",b["hub"],b["lab"],**ids,
                        hub_confirmation=b["hub_confirmation"],lab_confirmation=b["lab_confirmation"])
                    c.save_pin(ls,p.key,"LAB",pin,**ids)
                    out=dict(contract_sha256=pin["body"]["contract"]["contract_sha256"])
                elif op=="RECONNECT":
                    out=dict(proof=c.proof(ls,p.key,"LAB",challenge=b["challenge"],**ids),
                             challenge=lc.begin())
                else:
                    out=dict(contract_sha256=lc.accept(b["proof"])["contract_sha256"])
                return c.sign_control_response(q,p,out)
            cc=c.ControlClient(hs,p,transport=peer,allowed=lambda:True,now=lambda:101)
            got=cc.setup("p")
            self.assertEqual(got,lc.read())
            self.assertEqual(calls,["OFFER","CONFIRM","RECONNECT","PROVE"])
            self.assertEqual(hs.read()[c.CONTROL_INTENTS][p.session_id]["state"],"CONFIRMED")
            self.assertNotIn("hlt_project_bindings",hs.read())
            self.assertNotIn("hlt_v2_sessions",hs.read())
            reopened=Store(FileFixtureVault(root/"hub.json"))
            cc=c.ControlClient(reopened,p,transport=peer,allowed=lambda:True,now=lambda:101)
            self.assertEqual(cc.reconnect(),got)
            self.assertEqual(calls[-2:],["RECONNECT","PROVE"])
            with self.assertRaises(codec.CodecError):cc.setup("p")
            self.assertEqual(len(calls),6)
            def lost(port,raw):
                peer(port,raw)
                raise OSError("fixture lost reply")
            cc=c.ControlClient(reopened,p,transport=lost,allowed=lambda:True,now=lambda:101)
            with self.assertRaises(OSError):cc.reconnect()
            with self.assertRaises(codec.CodecError):cc.connection.read()
            # Fresh initial attempt with lost reply: durable pending, no retry.
            p2=old.Pairing(47832,"d"*32,"e"*32,b"z"*32)
            def unavailable(*_):raise OSError("fixture")
            initial=c.ControlClient(hs,p2,transport=unavailable,allowed=lambda:True,now=lambda:101)
            with self.assertRaises(OSError):initial.setup("p")
            self.assertEqual(hs.read()[c.CONTROL_INTENTS][p2.session_id]["state"],"PENDING")
            with self.assertRaisesRegex(codec.CodecError,"CONTROL_SESSION_ALREADY_BOUND"):initial.setup("p")
            with self.assertRaisesRegex(codec.CodecError,"CONTROL_SETUP_NOT_CONFIRMED"):initial.reconnect()
            print("CQ02_CONTROL_CLIENT PASS four_step_setup two_step_reconnect no_retry no_grant fixture_peer")


    def test_desktop_exchange_with_independent_lab_http(self):
        import os
        import sys
        import ast
        from types import SimpleNamespace as NS
        lab=os.environ.get("CHAPPY_HLT_V2_LAB")
        if not lab:self.skipTest("pinned independent Lab source required")
        sys.path[:0]=[str(Path(lab)/"operations"),str(Path(lab)/"tests")]
        from runner_hlt_v2_control import ControlHost,provision,NAME
        from runner_hlt_lifecycle import ListenerLifecycle
        from runner_hlt_v2_journal import NAME as JOURNAL
        from runner_synthetic_cycles import SESSION
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            lr=root/"lab";lr.mkdir()
            hs=Store(FileFixtureVault(root/"hub.json"))
            hs.change(lambda s:s.setdefault("projects",{}).update(p={"root":str(root)}))
            pair="a"*32;sid="b"*32;key=b"x"*32
            provision(lr,pair,sid,approved=True)
            host=ControlHost(lr,key,pair,sid,allowed=lambda:True,now=lambda:101,fixture_ephemeral=True)
            life=ListenerLifecycle(host,0);life.start()
            try:
                p=old.Pairing(life._server.server_port,pair,sid,key)
                before=hs.read();lab_before=(lr/NAME).read_bytes()
                self.assertEqual(wire.control_setup_mode(hs,p,"p"),"SETUP")
                with self.assertRaises(codec.CodecError):
                    wire.exchange_control(hs,p,"p",mode="SETUP",approved=False,allowed=lambda:True,now=lambda:101)
                self.assertEqual(hs.read(),before)
                self.assertEqual((lr/NAME).read_bytes(),lab_before)
                calls=[]
                def transport(port,raw):
                    calls.append(codec.decode(raw)["op"])
                    return wire.control_post(port,raw)
                # Exercise the actual desktop method, with only the protected
                # file decoding replaced by its already verified fixture key.
                source=Path(__file__).resolve().parent/"app/integrated_ui.py"
                cls=next(n for n in ast.parse(source.read_text(encoding="utf-8")).body
                         if isinstance(n,ast.ClassDef) and n.name=="IntegratedApp")
                method=next(n for n in cls.body if isinstance(n,ast.FunctionDef)
                            and n.name=="hlt_v2_prepare_control")
                def exchange(*args,**kw):
                    return wire.exchange_control(*args,**kw,transport=transport,now=lambda:101)
                ns={"hlt_v2_modules":lambda:{"v2_client":NS(
                    import_protected_pairing=lambda _:p,control_setup_mode=wire.control_setup_mode,
                    exchange_control=exchange)},"ProtocolError":old.HLTError}
                exec(compile(ast.Module(body=[method],type_ignores=[]),"<desktop>","exec"),ns)
                owner=NS(store=hs,scheduler=NS(jobs={},updating=False),busy=False,lab_open=False,
                         hlt_link=NS(active=lambda:False))
                prepare=ns["hlt_v2_prepare_control"]
                run,mode=prepare(owner,"fixture","p")
                self.assertEqual(mode,"SETUP")
                self.assertEqual(hs.read(),before)
                out=run(approved=True,allowed=lambda:True)
                self.assertEqual(out["state"],"CONTROL_CONFIRMED")
                self.assertEqual(out["contract_sha256"],host.read_binding()["contract_sha256"])
                self.assertEqual(out["authority"],"NOT_ESTABLISHED")
                self.assertFalse(out["production_execution"])
                self.assertEqual(calls,["OFFER","CONFIRM","RECONNECT","PROVE"])
                owner.store=Store(FileFixtureVault(root/"hub.json"))
                run,mode=prepare(owner,"fixture","p")
                self.assertEqual(mode,"RECONNECT")
                self.assertEqual(run(approved=True,allowed=lambda:True),out)
                self.assertEqual(calls[-2:],["RECONNECT","PROVE"])
                self.assertEqual(len(calls),6)
                state=owner.store.read()
                self.assertFalse(state.get("hlt_project_bindings"))
                self.assertFalse(state.get("hlt_v2_sessions"))
                self.assertFalse(state.get("runs"))
                self.assertFalse((lr/JOURNAL).exists())
                self.assertFalse((lr/SESSION).exists())
                owner.store.change(lambda s:s["projects"]["p"].update(root=str(lr)))
                with self.assertRaises(codec.CodecError):prepare(owner,"fixture","p")
                self.assertEqual(len(calls),6)
                print("CQ02_DESKTOP_CONTROL PASS independent_http four_setup two_reconnect no_grant no_ai")
            finally:
                life.begin_drain();life._drain.join(timeout=15)
                self.assertTrue(life.drained())
