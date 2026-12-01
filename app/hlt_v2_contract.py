"""CQ2 G4 candidate control plane using the frozen profile and N1/N2-P shapes.

Separate from v1 and v2 data-plane MACs. No grant, pairing creation,
network negotiation endpoint or automatic activation. Both peers must
independently persist the same contract, then verify a fresh challenge.
"""
import hashlib
import hmac
import secrets
from copy import deepcopy
from app import hlt_v2_codec as codec
from app import hlt_local as legacy

PROTOCOL="CQ01-HLT-V2-NEGOTIATION"
CONFIRM="CQ01-HLT-V2-CONFIRM"
RECONNECT="CQ01-HLT-V2-RECONNECT"
PROFILE={"id":"CQ01-P1-UTF8-C32K","sha256":codec.PROFILE_SHA256}
PIN_KEY="cq02_v2_contract_pins"
MAX_PINS=16
ROLES=("HUB","LAB")


def require(ok,detail):
    codec.require(ok,"PROFILE_MISMATCH",detail)


def digest(value):
    return hashlib.sha256(codec.canonical(value)).hexdigest()


def _tag(key,domain,body):
    require(type(key) is bytes and len(key)==32,"CONTROL_KEY")
    return hmac.new(key,domain.encode("ascii")+b"\0"+codec.canonical(body),
                    hashlib.sha256).hexdigest()


def new_nonce():
    return secrets.token_hex(16)


def offer(role,nonce,*,supported=True):
    require(role in ROLES and legacy.hexstr(nonce,32) and type(supported) is bool,"OFFER")
    return dict(schema=1,protocol=PROTOCOL,role=role,nonce=nonce,
                profiles=[dict(PROFILE)] if supported else [])


def _offer(value,role):
    require(legacy.keys(value,("schema","protocol","role","nonce","profiles"))
            and type(value["schema"]) is int and value["schema"]==1
            and value["protocol"]==PROTOCOL and value["role"]==role
            and legacy.hexstr(value["nonce"],32) and type(value["profiles"]) is list,
            "OFFER")
    require(value["profiles"]==[PROFILE],"NO_COMMON_PROFILE")


def transcript(hub,lab,*,pairing_id,session_id):
    _offer(hub,"HUB");_offer(lab,"LAB")
    require(legacy.hexstr(pairing_id,32) and legacy.hexstr(session_id,32)
            and hub["nonce"]!=lab["nonce"],"TRANSCRIPT")
    return dict(schema=1,protocol=PROTOCOL,pairing_id=pairing_id,session_id=session_id,
                hub_offer_sha256=digest(hub),lab_offer_sha256=digest(lab),
                profile=dict(PROFILE),authority="NOT_ESTABLISHED",production_execution=False)


def confirmation(key,role,t):
    require(role in ROLES,"ROLE")
    body=dict(domain=CONFIRM,role=role,transcript_sha256=digest(t))
    return dict(body,mac=_tag(key,CONFIRM,body))


def _verify_proof(actual,expected):
    require(type(actual) is dict and set(actual)==set(expected)
            and all(type(actual[k]) is type(v) and actual[k]==v
                    for k,v in expected.items() if k!="mac")
            and legacy.hexstr(actual.get("mac"),64)
            and hmac.compare_digest(actual["mac"],expected["mac"]),"CONTROL_PROOF")


def pin_candidate(key,role,hub,lab,*,pairing_id,session_id,hub_confirmation,lab_confirmation):
    require(role in ROLES,"ROLE")
    t=transcript(hub,lab,pairing_id=pairing_id,session_id=session_id)
    _verify_proof(hub_confirmation,confirmation(key,"HUB",t))
    _verify_proof(lab_confirmation,confirmation(key,"LAB",t))
    contract=dict(transcript=t,contract_sha256=digest(t),state="CONFIRMED",
                  authority="NOT_ESTABLISHED",production_execution=False)
    body=dict(schema=1,role=role,hub=hub,lab=lab,hub_confirmation=hub_confirmation,
              lab_confirmation=lab_confirmation,contract=contract)
    return dict(body=deepcopy(body),sha256=digest(body))


def validate_pin(record,key,role,pairing_id,session_id):
    require(legacy.keys(record,("body","sha256")) and legacy.hexstr(record["sha256"],64)
            and type(record["body"]) is dict and digest(record["body"])==record["sha256"],
            "PIN_CORRUPT")
    body=record["body"]
    require(legacy.keys(body,("schema","role","hub","lab","hub_confirmation","lab_confirmation","contract"))
            and type(body["schema"]) is int and body["schema"]==1 and body["role"]==role,"PIN_ROLE")
    expected=pin_candidate(key,role,body["hub"],body["lab"],pairing_id=pairing_id,
                           session_id=session_id,hub_confirmation=body["hub_confirmation"],
                           lab_confirmation=body["lab_confirmation"])
    require(codec.canonical(record)==codec.canonical(expected),"PIN_CHANGED")
    return expected


def read_pin(store,key,role,pairing_id,session_id):
    rows=store.read().get(PIN_KEY,{})
    require(type(rows) is dict and len(rows)<=MAX_PINS and session_id in rows,"PIN_MISSING")
    return validate_pin(rows[session_id],key,role,pairing_id,session_id)


def save_pin(store,key,role,record,*,pairing_id,session_id):
    candidate=validate_pin(record,key,role,pairing_id,session_id)
    def tx(state):
        rows=state.setdefault(PIN_KEY,{})
        require(type(rows) is dict and len(rows)<=MAX_PINS,"PIN_CAPACITY")
        if session_id in rows:
            require(validate_pin(rows[session_id],key,role,pairing_id,session_id)==candidate,"PIN_CONFLICT")
            return
        require(len(rows)<MAX_PINS,"PIN_CAPACITY")
        rows[session_id]=candidate
    store.change(tx)
    require(read_pin(store,key,role,pairing_id,session_id)==candidate,"PIN_READBACK")
    return candidate


def proof(store,key,role,*,pairing_id,session_id,challenge):
    require(legacy.hexstr(challenge,32),"CHALLENGE")
    pin=read_pin(store,key,role,pairing_id,session_id)
    body=dict(domain=RECONNECT,role=role,challenge=challenge,
              contract_sha256=pin["body"]["contract"]["contract_sha256"])
    return dict(body,mac=_tag(key,RECONNECT,body))


class ConnectionProof:
    """One-use challenge verification; process-local connection proof only.

    Durable local pins are independently reverified each read. The caller
    must invalidate on disconnect, require a new proof on reconnect and
    separately enforce current execution authority. No proof is a grant.
    """
    def __init__(self,store,pairing,role):
        require(role in ROLES,"ROLE")
        self.store=store;self.pairing=pairing;self.role=role
        self.challenge=None;self.verified=None

    def begin(self):
        self.invalidate()
        self.challenge=new_nonce()
        return self.challenge

    def accept(self,peer_proof):
        challenge=self.challenge
        self.invalidate()
        require(challenge is not None,"CHALLENGE_USED")
        p=self.pairing
        record=read_pin(self.store,p.key,self.role,p.pairing_id,p.session_id)
        sha=record["body"]["contract"]["contract_sha256"]
        other="LAB" if self.role=="HUB" else "HUB"
        body=dict(domain=RECONNECT,role=other,challenge=challenge,contract_sha256=sha)
        _verify_proof(peer_proof,dict(body,mac=_tag(p.key,RECONNECT,body)))
        self.verified=sha
        return self.read()

    def read(self):
        p=self.pairing
        record=read_pin(self.store,p.key,self.role,p.pairing_id,p.session_id)
        sha=record["body"]["contract"]["contract_sha256"]
        require(self.verified is not None and sha==self.verified,"PEER_NOT_CONFIRMED")
        return dict(profile_sha256=codec.PROFILE_SHA256,contract_sha256=sha,
                    pairing_id=p.pairing_id,session_id=p.session_id)

    def invalidate(self):
        self.challenge=None;self.verified=None
