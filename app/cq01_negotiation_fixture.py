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


# N2-P: persistence/reconnect experiment only. The Store adapter is a local
# fixture, not a new runtime permission. Existing HLT v1 remains untouched.
PIN_KEY="cq01_fixture_pins"
PIN_LIMIT=16

def pin_candidate(key,role,hub,lab,*,pairing_id,session_id,required_profile,
                  hub_confirmation,lab_confirmation):
    require(role in ROLES,"CQ_PIN_ROLE")
    result=verify_pair(key,hub,lab,pairing_id=pairing_id,session_id=session_id,
        required_profile=required_profile,hub_confirmation=hub_confirmation,
        lab_confirmation=lab_confirmation)
    from copy import deepcopy
    body=dict(schema=1,role=role,hub=hub,lab=lab,hub_confirmation=hub_confirmation,
        lab_confirmation=lab_confirmation,contract=result)
    return {"body":deepcopy(body),"sha256":digest(body)}

def validate_pin(record,key,role,pairing_id,session_id):
    require(type(record) is dict and set(record)=={"body","sha256"}
        and hexid(record["sha256"],64) and type(record["body"]) is dict
        and digest(record["body"])==record["sha256"],"CQ_PIN_CORRUPT")
    b=record["body"]
    require(set(b)=={"schema","role","hub","lab","hub_confirmation","lab_confirmation","contract"}
        and type(b["schema"]) is int and b["schema"]==1 and b["role"]==role,"CQ_PIN_ROLE")
    expected=pin_candidate(key,role,b["hub"],b["lab"],pairing_id=pairing_id,
        session_id=session_id,required_profile=profile(),hub_confirmation=b["hub_confirmation"],
        lab_confirmation=b["lab_confirmation"])
    require(record==expected,"CQ_PIN_CHANGED")
    return expected

def read_pin(store,key,role,pairing_id,session_id):
    state=store.read()
    rows=state.get(PIN_KEY,{})
    require(type(rows) is dict and len(rows)<=PIN_LIMIT,"CQ_PIN_STORE")
    require(session_id in rows,"CQ_PIN_MISSING")
    return validate_pin(rows[session_id],key,role,pairing_id,session_id)

def save_pin(store,key,role,record,*,pairing_id,session_id):
    """Insert-only, readback-verified. Failure never grants authority or retries."""
    candidate=validate_pin(record,key,role,pairing_id,session_id)
    def update(state):
        rows=state.setdefault(PIN_KEY,{})
        require(type(rows) is dict and len(rows)<=PIN_LIMIT,"CQ_PIN_STORE")
        if session_id in rows:
            require(validate_pin(rows[session_id],key,role,pairing_id,session_id)==candidate,
                    "CQ_PIN_CONFLICT")
            return
        require(len(rows)<PIN_LIMIT,"CQ_PIN_LIMIT")
        rows[session_id]=candidate
    state=store.read()
    if session_id in state.get(PIN_KEY,{}):
        require(read_pin(store,key,role,pairing_id,session_id)==candidate,"CQ_PIN_CONFLICT")
        return candidate
    store.change(update)
    require(read_pin(store,key,role,pairing_id,session_id)==candidate,"CQ_PIN_READBACK")
    return candidate

def reconnect_proof(store,key,role,*,pairing_id,session_id,challenge):
    """Proof of a verified local pin, bound to a caller's fresh fixture challenge.
    Real network freshness/replay storage and key lifecycle remain N2 work.
    """
    require(hexid(challenge,32),"CQ_CHALLENGE")
    record=read_pin(store,key,role,pairing_id,session_id)
    body=dict(domain="CQ01_FIXTURE_RECONNECT_V1",role=role,challenge=challenge,
              contract_sha256=record["body"]["contract"]["contract_sha256"])
    return dict(body,mac=hmac.new(key,canonical(body),hashlib.sha256).hexdigest())

def verify_reconnect(store,key,role,peer_proof,*,pairing_id,session_id,challenge):
    require(role in ROLES and hexid(challenge,32),"CQ_CHALLENGE")
    local=read_pin(store,key,role,pairing_id,session_id)
    other="LAB" if role=="HUB" else "HUB"
    body=dict(domain="CQ01_FIXTURE_RECONNECT_V1",role=other,challenge=challenge,
              contract_sha256=local["body"]["contract"]["contract_sha256"])
    mac=hmac.new(key,canonical(body),hashlib.sha256).hexdigest()
    require(type(peer_proof) is dict and set(peer_proof)==set(body)|{"mac"}
        and all(peer_proof[k]==v for k,v in body.items())
        and hexid(peer_proof["mac"],64) and hmac.compare_digest(peer_proof["mac"],mac),
        "CQ_RECONNECT_MISMATCH")
    return dict(state="FIXTURE_PIN_MATCHED",contract_sha256=body["contract_sha256"],
                authority="NOT_ESTABLISHED",production_execution=False)
