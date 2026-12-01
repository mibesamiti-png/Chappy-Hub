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


# Product-control envelope proposal, separate from the frozen data-plane.
# Peer interop requires explicit Lab review. No authority is established here.
CONTROL_PATH="/hlt/v2/control"
CONTROL_BYTES=8192
CONTROL_OPS=("OFFER","CONFIRM","RECONNECT","PROVE")
CONTROL_INTENTS="cq02_v2_setup_intents"


def _control_shape(value,pairing,kind):
    fields={"schema","protocol","kind","pairing_id","session_id","request_id","op","body"}
    fields.add("issued" if kind=="request" else "request_sha256")
    require(type(value) is dict and set(value)==fields
            and type(value["schema"]) is int and value["schema"]==1
            and value["protocol"]==PROTOCOL and value["kind"]==kind
            and value["pairing_id"]==pairing.pairing_id
            and value["session_id"]==pairing.session_id
            and legacy.hexstr(value["request_id"],32)
            and value["op"] in CONTROL_OPS and type(value["body"]) is dict,
            "CONTROL_ENVELOPE")
    body_fields={
        "request":{"OFFER":("hub",),"CONFIRM":("hub","lab","hub_confirmation","lab_confirmation"),
                   "RECONNECT":("challenge",),"PROVE":("proof",)},
        "response":{"OFFER":("lab","lab_confirmation"),"CONFIRM":("contract_sha256",),
                    "RECONNECT":("proof","challenge"),"PROVE":("contract_sha256",)}
    }
    require(legacy.keys(value["body"],body_fields[kind][value["op"]]),"CONTROL_BODY")
    if kind=="request":
        require(legacy.integer(value["issued"],1,2**63-1),"CONTROL_CLOCK")
    else:
        require(legacy.hexstr(value["request_sha256"],64),"CONTROL_REQUEST_DIGEST")


def _control_sign(value,pairing,kind):
    _control_shape(value,pairing,kind)
    raw=codec.canonical(dict(value,mac=_tag(pairing.key,PROTOCOL,value)))
    require(len(raw)<=CONTROL_BYTES,"CONTROL_CAPACITY")
    return raw


def _control_verify(raw,pairing,kind):
    value=codec.decode(raw,ceiling=CONTROL_BYTES)
    require(type(value) is dict and legacy.hexstr(value.get("mac"),64),"CONTROL_MAC")
    unsigned=dict(value)
    mac=unsigned.pop("mac")
    require(hmac.compare_digest(mac,_tag(pairing.key,PROTOCOL,unsigned)),"CONTROL_MAC")
    _control_shape(unsigned,pairing,kind)
    return unsigned


def verify_control_request(raw,pairing,now):
    req=_control_verify(raw,pairing,"request")
    require(type(now) is int and abs(now-req["issued"])<=60,"CONTROL_STALE")
    return req


def sign_control_response(request,pairing,body):
    _control_shape(request,pairing,"request")
    unsigned=dict(schema=1,protocol=PROTOCOL,kind="response",
        pairing_id=pairing.pairing_id,session_id=pairing.session_id,
        request_id=request["request_id"],op=request["op"],
        request_sha256=digest(request),body=body)
    return _control_sign(unsigned,pairing,"response")


class ControlClient:
    """Explicit setup/reconnect only; trusted caller owns host/egress lock.
    Initial uncertainty is durable and never automatically renegotiated.
    No journal, grant, scheduler or provider calls. Injected transport must
    make exactly one bounded exchange with the paired loopback endpoint.
    """
    def __init__(self,store,pairing,*,transport,allowed,now):
        import threading
        self.store=store;self.pairing=pairing;self.transport=transport
        self.allowed=allowed;self.now=now
        self.connection=ConnectionProof(store,pairing,"HUB")
        self._lock=threading.Lock()

    def _check(self):
        require(self.allowed() is True,"CONTROL_NOT_ALLOWED")

    def _call(self,op,body):
        self._check()
        p=self.pairing
        req=dict(schema=1,protocol=PROTOCOL,kind="request",pairing_id=p.pairing_id,
            session_id=p.session_id,request_id=new_nonce(),issued=self.now(),op=op,body=body)
        raw=_control_sign(req,p,"request")
        reply=_control_verify(self.transport(p.port,raw),p,"response")
        require(reply["request_id"]==req["request_id"] and reply["op"]==op
                and hmac.compare_digest(reply["request_sha256"],digest(req)),
                "CONTROL_RESPONSE_BINDING")
        self._check()
        return reply["body"]

    def _claim_setup(self,project,hub):
        p=self.pairing
        def tx(state):
            self._check()
            row=state.get("projects",{}).get(project)
            require(type(row) is dict and type(row.get("root")) is str and bool(row["root"]),"CONTROL_PROJECT")
            sid=p.session_id
            for ns in ("hlt_project_bindings","hlt_sessions","hlt_v2_sessions",PIN_KEY,CONTROL_INTENTS):
                require(sid not in state.get(ns,{}),"CONTROL_SESSION_ALREADY_BOUND")
            rows=state.setdefault(CONTROL_INTENTS,{})
            require(len(rows)<MAX_PINS,"CONTROL_CAPACITY")
            rows[sid]=dict(state="PENDING",project=project,project_root_sha256=digest(row["root"]),
                pairing_id=p.pairing_id,session_id=sid,profile_sha256=codec.PROFILE_SHA256,
                hub_offer_sha256=digest(hub))
        self.store.change(tx)

    def _confirmed(self,project,sha):
        p=self.pairing
        def tx(state):
            self._check()
            row=state[CONTROL_INTENTS][p.session_id]
            require(row["state"]=="PENDING" and row["project"]==project
                    and row["pairing_id"]==p.pairing_id
                    and row["project_root_sha256"]==digest(state["projects"][project]["root"]),
                    "CONTROL_SETUP_CHANGED")
            row.update(state="CONFIRMED",contract_sha256=sha)
        self.store.change(tx)

    def setup(self,project):
        require(self._lock.acquire(blocking=False),"CONTROL_BUSY")
        try:
            self.connection.invalidate()
            p=self.pairing;self._check()
            hub=offer("HUB",new_nonce())
            self._claim_setup(project,hub)
            first=self._call("OFFER",dict(hub=hub))
            lab=first["lab"];ids=dict(pairing_id=p.pairing_id,session_id=p.session_id)
            t=transcript(hub,lab,**ids)
            proofs=dict(hub_confirmation=confirmation(p.key,"HUB",t),
                        lab_confirmation=first["lab_confirmation"])
            candidate=pin_candidate(p.key,"HUB",hub,lab,**ids,**proofs)
            sha=digest(t)
            ack=self._call("CONFIRM",dict(hub=hub,lab=lab,**proofs))
            require(ack==dict(contract_sha256=sha),"CONTROL_CONFIRM_BINDING")
            save_pin(self.store,p.key,"HUB",candidate,**ids)
            binding=self._reconnect()
            self._confirmed(project,sha)
            return binding
        except BaseException:
            self.connection.invalidate()
            raise
        finally:self._lock.release()

    def _reconnect(self):
        p=self.pairing
        first=self._call("RECONNECT",dict(challenge=self.connection.begin()))
        require(legacy.hexstr(first["challenge"],32),"CONTROL_CHALLENGE")
        binding=self.connection.accept(first["proof"])
        ours=proof(self.store,p.key,"HUB",pairing_id=p.pairing_id,
                   session_id=p.session_id,challenge=first["challenge"])
        ack=self._call("PROVE",dict(proof=ours))
        require(ack==dict(contract_sha256=binding["contract_sha256"]),"CONTROL_PROVE_BINDING")
        return self.connection.read()

    def reconnect(self):
        require(self._lock.acquire(blocking=False),"CONTROL_BUSY")
        try:
            self.connection.invalidate()
            row=self.store.read().get(CONTROL_INTENTS,{}).get(self.pairing.session_id)
            require(type(row) is dict and row.get("state")=="CONFIRMED"
                    and row.get("pairing_id")==self.pairing.pairing_id,
                    "CONTROL_SETUP_NOT_CONFIRMED")
            binding=self._reconnect()
            require(binding["contract_sha256"]==row.get("contract_sha256"),"CONTROL_PIN_CHANGED")
            return binding
        except BaseException:
            self.connection.invalidate()
            raise
        finally:self._lock.release()
