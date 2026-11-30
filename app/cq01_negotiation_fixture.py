"""CQ-01 N1: pure experimental contract negotiation, NOT installed or runtime enabled.
No network, storage, API, pairing creation, consent or execution. Only fixture keys.
"""
import hashlib
import hmac
import json
import re

PROTOCOL="CQ01_NEGOTIATION_FIXTURE"
ROLES=("HUB","LAB")
# This registry proves the handshake shape, not the new communication capacity.
# No profile is eligible for production execution. Final limits pending CQ1.
MANIFEST={
    "id":"CQ01-FIXTURE-ONLY-1","version":1,"mode":"EXPERIMENT_ONLY",
    "wire":"HLT_V1_BASELINE_REFERENCE","schema":"CQ01_FIXTURE",
    "serializer":"CANONICAL_ASCII_JSON_V1",
    "operations":["status","tick","receipt","stop"],
    "verification":["EXACT_TYPED_FACTS","RECEIPT_BINDING","FREE_TEXT_UNVERIFIED"],
    "text_policy":"CAPACITY_UNDECIDED",
    "references":"NO_UNRESOLVED_REFERENCE",
    "capacity":{"wire_bytes_ceiling":65536,"decision_bytes":None,"storage_bytes":None,
                "max_ticks_ceiling":40,"max_decisions_ceiling":10,"seconds_ceiling":1800},
    "responsibility":{"tokens":"HUB","receive_storage":"LAB"},
    "authority":"NOT_ESTABLISHED"
}

def canonical(v):
    return json.dumps(v,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(",",":")).encode()

def digest(v):
    return hashlib.sha256(canonical(v)).hexdigest()

def require(ok,code):
    if not ok:raise ValueError(code)

def hexid(x,n):
    return type(x) is str and re.fullmatch("[0-9a-f]{%d}"%n,x) is not None

def profile():
    return {"id":MANIFEST["id"],"sha256":digest(MANIFEST)}

def offer(role,nonce,*,supported=True):
    require(role in ROLES and hexid(nonce,32) and type(supported) is bool,"CQ_OFFER")
    return dict(schema=1,protocol=PROTOCOL,role=role,nonce=nonce,
                profiles=[profile()] if supported else [])

def validate_offer(v,role):
    require(type(v) is dict and set(v)=={"schema","protocol","role","nonce","profiles"}
        and type(v["schema"]) is int and v["schema"]==1 and v["protocol"]==PROTOCOL
        and v["role"]==role and hexid(v["nonce"],32) and type(v["profiles"]) is list
        and len(v["profiles"])<=1,"CQ_OFFER")
    require(all(type(p) is dict and p==profile() for p in v["profiles"]),"CQ_UNKNOWN_PROFILE")
    return v

def select(hub,lab,*,pairing_id,session_id,required_profile):
    require(hexid(pairing_id,32) and hexid(session_id,32),"CQ_BINDING")
    validate_offer(hub,"HUB");validate_offer(lab,"LAB")
    require(hub["nonce"]!=lab["nonce"],"CQ_NONCE")
    require(required_profile==profile(),"CQ_REQUIRED_PROFILE")
    require(required_profile in hub["profiles"] and required_profile in lab["profiles"],"CQ_NO_COMMON_PROFILE")
    return dict(schema=1,protocol=PROTOCOL,pairing_id=pairing_id,session_id=session_id,
                hub_offer_sha256=digest(hub),lab_offer_sha256=digest(lab),
                profile=dict(required_profile),authority="NOT_ESTABLISHED",
                production_execution=False)

def confirmation(key,role,transcript):
    require(type(key) is bytes and len(key)==32 and role in ROLES,"CQ_CONFIRM")
    body=dict(domain="CQ01_FIXTURE_CONFIRM_V1",role=role,transcript_sha256=digest(transcript))
    return dict(body,mac=hmac.new(key,canonical(body),hashlib.sha256).hexdigest())

def verify_pair(key,hub,lab,*,pairing_id,session_id,required_profile,hub_confirmation,lab_confirmation):
    expected=select(hub,lab,pairing_id=pairing_id,session_id=session_id,required_profile=required_profile)
    for role,actual in (("HUB",hub_confirmation),("LAB",lab_confirmation)):
        want=confirmation(key,role,expected)
        require(type(actual) is dict and set(actual)==set(want)
            and all(actual[k]==want[k] for k in want if k!="mac")
            and hexid(actual["mac"],64) and hmac.compare_digest(actual["mac"],want["mac"]),
            "CQ_CONFIRM_MISMATCH")
    return dict(transcript=expected,contract_sha256=digest(expected),
                state="FIXTURE_CONFIRMED",authority="NOT_ESTABLISHED",production_execution=False)
