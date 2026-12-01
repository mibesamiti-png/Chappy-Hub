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


class PinFixtureTests(unittest.TestCase):
    def setUp(self):
        NegotiationFixtureTests.setUp(self)
        from app.foundation_store import Store
        class Vault:
            def __init__(self):
                self.state={"existing_grant":{"revoked":True},"existing_history":[1,2]}
                self.writes=0;self.fail=False
            def load(self):return deepcopy(self.state)
            def save(self,value):
                self.writes+=1
                if self.fail:raise OSError("fixture write failure")
                self.state=deepcopy(value)
        self.hv=Vault();self.lv=Vault()
        self.hs=Store(self.hv);self.ls=Store(self.lv)
        self.bind={k:self.kw[k] for k in ("pairing_id","session_id")}
    def candidate(self,role,hub=None,lab=None):
        hub=self.h if hub is None else hub
        lab=self.l if lab is None else lab
        transcript=n.select(hub,lab,**self.kw)
        return n.pin_candidate(self.key,role,hub,lab,**self.kw,
            hub_confirmation=n.confirmation(self.key,"HUB",transcript),
            lab_confirmation=n.confirmation(self.key,"LAB",transcript))
    def persist(self):
        for role,store in (("HUB",self.hs),("LAB",self.ls)):
            n.save_pin(store,self.key,role,self.candidate(role),**self.bind)
    def test_cq01_pin_restart_idempotence_and_independent_authority(self):
        self.persist()
        from app.foundation_store import Store
        self.hs=Store(self.hv);self.ls=Store(self.lv)
        for role,store,vault in (("HUB",self.hs,self.hv),("LAB",self.ls,self.lv)):
            self.assertEqual(n.read_pin(store,self.key,role,**self.bind),self.candidate(role))
            n.save_pin(store,self.key,role,self.candidate(role),**self.bind)
            self.assertEqual(vault.writes,1)
            self.assertEqual(vault.state["existing_grant"],{"revoked":True})
            self.assertEqual(vault.state["existing_history"],[1,2])
        challenge="3"*32
        peer=n.reconnect_proof(self.ls,self.key,"LAB",challenge=challenge,**self.bind)
        out=n.verify_reconnect(self.hs,self.key,"HUB",peer,challenge=challenge,**self.bind)
        self.assertEqual(out["contract_sha256"],n.digest(self.t))
        self.assertEqual(out["authority"],"NOT_ESTABLISHED")
        self.assertIs(out["production_execution"],False)
    def test_cq01_half_commit_failure_does_not_establish_reconnect(self):
        self.lv.fail=True
        n.save_pin(self.hs,self.key,"HUB",self.candidate("HUB"),**self.bind)
        with self.assertRaises(OSError):
            n.save_pin(self.ls,self.key,"LAB",self.candidate("LAB"),**self.bind)
        with self.assertRaisesRegex(ValueError,"CQ_PIN_MISSING"):
            n.reconnect_proof(self.ls,self.key,"LAB",challenge="3"*32,**self.bind)
        self.assertEqual(self.lv.writes,1)
        self.assertEqual(self.lv.state["existing_grant"],{"revoked":True})
    def test_cq01_reconnect_rejects_stale_reflected_and_changed_contract(self):
        self.persist()
        peer=n.reconnect_proof(self.ls,self.key,"LAB",challenge="3"*32,**self.bind)
        with self.assertRaisesRegex(ValueError,"CQ_RECONNECT_MISMATCH"):
            n.verify_reconnect(self.hs,self.key,"HUB",peer,challenge="4"*32,**self.bind)
        reflected=n.reconnect_proof(self.hs,self.key,"HUB",challenge="3"*32,**self.bind)
        with self.assertRaisesRegex(ValueError,"CQ_RECONNECT_MISMATCH"):
            n.verify_reconnect(self.hs,self.key,"HUB",reflected,challenge="3"*32,**self.bind)
        changed=self.candidate("HUB",hub=n.offer("HUB","4"*32))
        with self.assertRaisesRegex(ValueError,"CQ_PIN_CONFLICT"):
            n.save_pin(self.hs,self.key,"HUB",changed,**self.bind)
        self.assertEqual(self.hv.writes,1)
    def test_cq01_corrupt_pin_and_wrong_session_refuse(self):
        self.persist()
        row=self.hv.state[n.PIN_KEY][self.bind["session_id"]]
        row["body"]["contract"]["production_execution"]=True
        row["sha256"]=n.digest(row["body"]) # even recomputing unkeyed hash is insufficient
        with self.assertRaisesRegex(ValueError,"CQ_PIN_CHANGED"):
            n.reconnect_proof(self.hs,self.key,"HUB",challenge="3"*32,**self.bind)
        with self.assertRaisesRegex(ValueError,"CQ_PIN_MISSING"):
            n.read_pin(self.ls,self.key,"LAB",self.bind["pairing_id"],"c"*32)
