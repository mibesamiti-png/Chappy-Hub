"""Finite G1 checks against the independently reviewed G0 bytes and legacy shapes."""
import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys
import unittest

from app import hlt_v2_codec as v2
from app import hlt_local as v1

ROOT=Path(__file__).resolve().parent
LAB=os.environ.get("CHAPPY_HLT_LAB")


class G1Tests(unittest.TestCase):
    def setUp(self):
        self.v=json.loads((ROOT/"docs/CQ02_P1_G0_VECTORS.json").read_text(encoding="utf-8"))
        self.key=bytes.fromhex(self.v["fixture_key_hex"])
        self.req=self.v["request"]["unsigned"]
        self.kw=dict(pairing_id=self.req["pairing_id"],session_id=self.req["session_id"],now=101)

    def test_frozen_manifest_and_exact_vectors(self):
        raw=(ROOT/"docs/CQ02_P1_PROFILE_CANDIDATE.json").read_bytes()
        m=v2.verify_manifest(raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),self.v["profile_sha256"])
        self.assertEqual(len(raw),self.v["profile_utf8_bytes"])
        self.assertEqual(set(m["request_fields"]),v2.REQ|{"mac"})
        self.assertEqual(set(m["response_fields"]),v2.RES|{"mac"})
        self.assertEqual(v2.canonical(self.v["canonical_unicode"]["value"]).hex(),
                         self.v["canonical_unicode"]["utf8_hex"])
        extra=bytes.fromhex(self.v["additional_canonical_unicode"]["canonical_utf8_hex"])
        self.assertEqual(v2.canonical(v2.decode(extra)),extra)
        self.assertEqual(v2.decode(extra)["max"],2**63-1)
        self.assertEqual(v2.decode(extra)["min"],-(2**63))
        req_raw=v2.sign_request(self.req,self.key,**self.kw)
        self.assertEqual(req_raw.hex(),self.v["request"]["canonical_signed_utf8_hex"])
        self.assertEqual(v2.verify_request(req_raw,self.key,**self.kw),self.req)
        self.assertEqual(v2.request_digest(self.req),self.v["request"]["request_binding_sha256"])
        body=self.v["response"]["unsigned"]["body"]
        raw=v2.sign_response(self.req,body,self.key)
        self.assertEqual(raw.hex(),self.v["response"]["canonical_signed_utf8_hex"])
        self.assertEqual(v2.verify_response_envelope(raw,self.key,self.req),body)
        self.assertEqual(v2.journal_result_digest(self.v["journal_result"]["value"]),
                         self.v["journal_result"]["sha256"])

    def test_malformed_and_depth(self):
        bad=[b'\xef\xbb\xbf{}',b'{"a":1,"a":2}',b'{"a":1,"\\u0061":2}',
             b'{"s":"\\ud800"}',b'{"x":NaN}',b'{"x":1.0}',b'{"x":1e309}',
             b'{"x":9223372036854775808}',b'{"x":-9223372036854775809}',b'{"x":-0}',
             b'{"x": 1}',b'{"x":"\xff"}',b'['*33+b'0'+b']'*33]
        for raw in bad:
            with self.subTest(raw=raw[:80]),self.assertRaises(v2.CodecError):
                v2.decode(raw)
        raw=b'['*32+b'0'+b']'*32
        self.assertEqual(v2.canonical(v2.decode(raw)),raw)
        self.assertEqual(v2.decode(v2.canonical({"text":'[{\\"]}'})),{"text":'[{\\"]}'})
        with self.assertRaises(v2.CodecError):v2.canonical({"x":float("inf")})
        with self.assertRaises(v2.CodecError):v2.canonical({"x":"\ud800"})

    def test_binding_and_legacy_isolation(self):
        raw=v2.sign_request(self.req,self.key,**self.kw)
        for changes in (dict(v=True),dict(issued=True),dict(profile_sha256="0"*64),dict(v=1)):
            bad=dict(self.req,**changes)
            with self.assertRaises(v2.CodecError):v2.sign_request(bad,self.key,**self.kw)
        for key,kw in ((b"z"*32,self.kw),(self.key,dict(self.kw,now=162)),
                       (self.key,dict(self.kw,session_id="d"*32))):
            with self.assertRaises(v2.CodecError):v2.verify_request(raw,key,**kw)
        bad=v2.decode(raw);bad["mac"]="0"*64
        with self.assertRaises(v2.CodecError):v2.verify_request(v2.canonical(bad),self.key,**self.kw)
        response=v2.sign_response(self.req,{"state":"fixture"},self.key)
        with self.assertRaises(v2.CodecError):
            v2.verify_response_envelope(response,self.key,dict(self.req,request_id="d"*32))
        old={k:v for k,v in self.req.items() if k!="profile_sha256"};old["v"]=1
        before=v1.sign(old,self.key)
        with self.assertRaises(v2.CodecError):v2.verify_request(before,self.key,**self.kw)
        self.assertEqual(v1.sign(old,self.key),before)
        self.assertEqual(v1.verify(before,self.key,v1.REQ_KEYS),old)
        self.assertNotEqual(v1.digest(old),v2.request_digest(self.req))

    @unittest.skipUnless(LAB,"exact Lab fixture checkout required")
    def test_real_stage_shapes_and_payload_boundary(self):
        sys.path[:0]=[str(Path(LAB)/"operations"),str(Path(LAB)/"tests")]
        import test_runner_zip_synthetic_cycles as fixture
        f=fixture.SyntheticCycleTests("test_two_cycles_one_revision_saved_evaluation_and_restart_without_recompute")
        f.setUp()
        seen=[]
        try:
            for seq in range(1,41):
                out=f.run_tick()
                # Check real legacy semantic shapes, but v2 envelopes separately.
                v1.validate_tick(out)
                r=dict(self.req,op="tick",seq=seq,body={"response":None})
                raw=v2.sign_response(r,out,self.key)
                self.assertEqual(v2.verify_response_envelope(raw,self.key,r),out)
                if out["state"] in ("COMPLETE","STOPPED"):
                    self.assertEqual(out["completed_cycles"],2);break
                if out["state"]!="NEED_DECISION":continue
                q=out["request"];answer=f.answer(out);seen.append((q["cycle"],q["stage"]))
                self.assertEqual(v1.digest(q["context"]),q["request_sha256"])
                r["body"]["response"]=answer
                raw=v2.sign_request(r,self.key,**self.kw)
                self.assertEqual(v2.verify_request(raw,self.key,**self.kw),r)
                if q["cycle"]==1 and q["stage"]=="PLAN":
                    for size in (32767,32768,32769):
                        probe=copy.deepcopy(r);p=probe["body"]["response"]["payload"]
                        p["method"]=""
                        p["method"]="a"*(size-len(v2.canonical(p)))
                        self.assertEqual(len(v2.canonical(p)),size)
                        if size<=32768:
                            self.assertEqual(v2.verify_request(v2.sign_request(probe,self.key,**self.kw),
                                             self.key,**self.kw),probe)
                        else:
                            with self.assertRaisesRegex(v2.CodecError,"CAPACITY:DECISION_PAYLOAD"):
                                v2.sign_request(probe,self.key,**self.kw)
                self.assertEqual(f.run_tick(answer)["state"],"SAVED")
            else:self.fail("finite fixture did not stop")
            self.assertEqual(len(seen),8)
            self.assertEqual(f.computations,1)
        finally:f.doCleanups()

    def test_signed_frame_boundary(self):
        # Outer-envelope boundary only. Actual receipt/record shapes remain G2.
        base={"text":""}
        overhead=len(v2.sign_response(self.req,base,self.key))
        for size in (65535,65536,65537):
            body={"text":"a"*(size-overhead)}
            if size<=65536:
                raw=v2.sign_response(self.req,body,self.key)
                self.assertEqual(len(raw),size)
                self.assertEqual(v2.verify_response_envelope(raw,self.key,self.req),body)
            else:
                with self.assertRaisesRegex(v2.CodecError,"CAPACITY:SIGNED_FRAME"):
                    v2.sign_response(self.req,body,self.key)
