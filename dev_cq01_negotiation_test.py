import unittest
from copy import deepcopy
from app import cq01_negotiation_fixture as n

class NegotiationFixtureTests(unittest.TestCase):
    def setUp(self):
        self.key=b"x"*32
        self.h=n.offer("HUB","1"*32)
        self.l=n.offer("LAB","2"*32)
        self.kw=dict(pairing_id="a"*32,session_id="b"*32,required_profile=n.profile())
        self.t=n.select(self.h,self.l,**self.kw)
        self.hc=n.confirmation(self.key,"HUB",self.t)
        self.lc=n.confirmation(self.key,"LAB",self.t)
    def verify(self,hub=None,lab=None,hc=None,lc=None,**kw):
        return n.verify_pair(self.key,self.h if hub is None else hub,self.l if lab is None else lab,
            hub_confirmation=self.hc if hc is None else hc,lab_confirmation=self.lc if lc is None else lc,
            **dict(self.kw,**kw))
    def test_both_confirm_exact_same_contract_without_authority(self):
        result=self.verify()
        self.assertEqual(result["state"],"FIXTURE_CONFIRMED")
        self.assertEqual(result["contract_sha256"],n.digest(self.t))
        self.assertEqual(result["authority"],"NOT_ESTABLISHED")
        self.assertIs(result["production_execution"],False)
        print("CQ01_N1_VECTOR "+n.canonical(dict(hub=self.h,lab=self.l,transcript=self.t,
            hub_confirmation=self.hc,lab_confirmation=self.lc,contract_sha256=result["contract_sha256"])).decode())
    def test_missing_unknown_and_downgrade_refuse(self):
        with self.assertRaisesRegex(ValueError,"CQ_NO_COMMON_PROFILE"):
            self.verify(lab=n.offer("LAB","2"*32,supported=False))
        for p in ({"id":"legacy-300","sha256":"a"*64},{"id":n.MANIFEST["id"],"sha256":"a"*64}):
            with self.assertRaisesRegex(ValueError,"CQ_UNKNOWN_PROFILE"):
                self.verify(lab=dict(self.l,profiles=[p]))
        with self.assertRaisesRegex(ValueError,"CQ_REQUIRED_PROFILE"):
            self.verify(required_profile={"id":"legacy-300","sha256":"a"*64})
    def test_authentication_binding_role_and_fresh_transcript(self):
        with self.assertRaisesRegex(ValueError,"CQ_CONFIRM_MISMATCH"):self.verify(hc=self.lc)
        with self.assertRaisesRegex(ValueError,"CQ_CONFIRM_MISMATCH"):self.verify(session_id="c"*32)
        with self.assertRaisesRegex(ValueError,"CQ_CONFIRM_MISMATCH"):self.verify(lab=n.offer("LAB","3"*32))
        with self.assertRaisesRegex(ValueError,"CQ_NONCE"):self.verify(lab=n.offer("LAB","1"*32))
        with self.assertRaisesRegex(ValueError,"CQ_CONFIRM_MISMATCH"):self.verify(lc=dict(self.lc,mac="0"*64))
    def test_strict_shape_no_authority_or_peer_limit_injection(self):
        for bad in (dict(self.l,authority=True),dict(self.l,schema=True),
                    dict(self.l,profiles=[n.profile(),n.profile()])):
            with self.assertRaisesRegex(ValueError,"CQ_OFFER"):self.verify(lab=bad)
        p=dict(n.profile(),wire_bytes=1000000)
        with self.assertRaisesRegex(ValueError,"CQ_UNKNOWN_PROFILE"):self.verify(lab=dict(self.l,profiles=[p]))
