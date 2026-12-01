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
