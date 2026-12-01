"""G4 Hub transport/journal slice. No production Lab RPC or authority activation."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest

from app import hlt_v2_client as v2
from app import hlt_v2_codec as codec
from app import hlt_local as legacy
from app.foundation_store import Store
from dev_cq02_g3_test import FileFixtureVault

LAB=os.environ.get("CHAPPY_HLT_LAB")


class G4HubTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"store.json"
        self.store=Store(FileFixtureVault(self.path))
        self.pair=legacy.Pairing(8765,"a"*32,"b"*32,b"x"*32)
        self.pin=dict(profile_sha256=codec.PROFILE_SHA256,contract_sha256="c"*64,
                      pairing_id=self.pair.pairing_id,session_id=self.pair.session_id)
        self.kw=dict(contract_sha256="c"*64,pin_reader=lambda:copy.deepcopy(self.pin))
        self.j=v2.Journal(self.store,self.pair,"fixture",create=True,max_ticks=40,**self.kw)
        self.allowed=True
        self.out=dict(state="SAVED",cycle=1,stage="PLAN",completed_cycles=0)

    def client(self,transport,journal=None):
        return v2.Client(journal or self.j,allowed=lambda op:self.allowed,
                         transport=transport,now=lambda:101)

    def peer(self,port,raw):
        self.assertEqual(port,self.pair.port)
        req=codec.verify_request(raw,self.pair.key,pairing_id=self.pair.pairing_id,
                                 session_id=self.pair.session_id,now=101)
        if req["op"]=="tick":
            return codec.sign_response(req,self.out,self.pair.key)
        return codec.sign_response(req,dict(state="FOUND",result=self.out,**req["body"]),self.pair.key)

    def test_pending_reopen_receipt_and_no_replay(self):
        calls=[]
        def transport(port,raw):
            calls.append(codec.decode(raw)["op"])
            return self.peer(port,raw)
        c=self.client(transport)
        self.assertEqual(c.call("tick",{"response":None},seq=1),self.out)
        p=self.j.pending()
        self.assertIsNotNone(p)
        self.assertEqual(calls,["tick"])
        reopened=v2.Journal(Store(FileFixtureVault(self.path)),self.pair,"fixture",**self.kw)
        with self.assertRaises(codec.CodecError):reopened.next_seq()
        with self.assertRaises(codec.CodecError):
            self.client(transport,reopened).call("tick",{"response":None},seq=1)
        self.assertEqual(calls,["tick"])
        self.assertEqual(self.client(transport,reopened).reconcile(),"FOUND")
        self.assertEqual(calls,["tick","receipt"])
        self.assertEqual(reopened.next_seq(),2)
        self.assertEqual(reopened.snapshot()["ticks"][0]["result_sha256"],
                         codec.journal_result_digest(self.out))
        self.assertIsNone(reopened.pending())
        self.assertNotIn("hlt_sessions",reopened.store.read())

    def test_lost_reply_or_invalid_signed_body_keeps_pending(self):
        def fail(*args):raise OSError("fixture disconnect")
        with self.assertRaises(OSError):
            self.client(fail).call("tick",{"response":None},seq=1)
        p=self.j.pending()
        def invalid(port,raw):
            req=codec.verify_request(raw,self.pair.key,pairing_id=self.pair.pairing_id,
                                     session_id=self.pair.session_id,now=101)
            return codec.sign_response(req,dict(state="FOUND",result={"state":"invalid"},**req["body"]),self.pair.key)
        with self.assertRaisesRegex(codec.CodecError,"RESPONSE_BODY"):
            self.client(invalid).reconcile()
        self.assertEqual(self.j.pending(),p)
        self.assertEqual(self.client(self.peer).reconcile(),"FOUND")

    def test_pin_change_authority_and_local_stop(self):
        before=self.store.read()
        self.allowed=False
        with self.assertRaisesRegex(codec.CodecError,"UNAUTHORIZED"):
            self.client(self.peer).call("tick",{"response":None},seq=1)
        self.assertEqual(self.store.read(),before)
        self.allowed=True;self.pin["contract_sha256"]="d"*64
        with self.assertRaisesRegex(codec.CodecError,"PROFILE_MISMATCH"):
            self.client(self.peer).call("tick",{"response":None},seq=1)
        self.assertEqual(self.store.read(),before)
        self.j.latch_stop()
        self.pin["contract_sha256"]="c"*64
        self.assertTrue(self.j.snapshot()["stop_latched"])
        with self.assertRaises(codec.CodecError):self.j.next_seq()

    @unittest.skipUnless(LAB,"exact Lab candidate required")
    def test_independent_lab_codec_receipt(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import cq02_g1_codec_candidate as lab
        calls=[]
        def peer(port,raw):
            req=lab.verify_request(raw,key=self.pair.key,pairing_id=self.pair.pairing_id,
                                   session_id=self.pair.session_id,now=101)
            calls.append(req["op"])
            result=self.out if req["op"]=="tick" else dict(state="FOUND",result=self.out,**req["body"])
            reply=dict(v=2,kind="response",profile_sha256=lab.PROFILE,
                       request_sha256=lab.request_digest(req),body=result,
                       **{k:req[k] for k in ("pairing_id","session_id","request_id","op","seq")})
            return lab.sign(reply,"response",key=self.pair.key)
        c=self.client(peer)
        self.assertEqual(c.call("tick",{"response":None},seq=1),self.out)
        self.assertEqual(c.reconcile(),"FOUND")
        self.assertEqual(calls,["tick","receipt"])
        self.assertEqual(self.j.snapshot()["ticks"][0]["result_sha256"],lab.journal_result_digest(self.out))
