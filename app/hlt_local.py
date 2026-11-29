"""HLT v1 candidate client, synthetic scope only; no live application wiring.

Trusted application code must bind the fixed endpoint, current authority,
local intent/receipt persistence, and separately approved data/AI egress.
No discovery, credentials in URLs, redirects, retries, or grant creation.
"""
import hashlib
import hmac
import http.client
import json
import re
import time
import uuid
from dataclasses import dataclass, field

MAX_BYTES=65536
SCOPE="LOCAL_FIXED_SYNTHETIC_CYCLES_ONLY"
OPS=("status","tick","receipt","stop")
STAGES=("PLAN","CRITIQUE","REVISION","REASSESS","ANALYSIS")
STATES=("DISABLED","WAITING","RUNNING","NEED_DECISION","SAVED","COMPLETE",
        "STOPPED","BLOCKED","ERROR","NEEDS_REVIEW","STOP_PENDING")
REQ_KEYS={"v","kind","pairing_id","session_id","request_id","issued","op","seq","body"}
RES_KEYS={"v","kind","pairing_id","session_id","request_id","request_sha256","op","seq","body"}

class HLTError(ValueError):
    """Fixed error code, never embed wire payloads or credentials."""

def require(value,reason):
    if not value:raise HLTError(reason)

def canonical(value):
    try:return json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(",",":")).encode("utf-8")
    except (ValueError,TypeError,RecursionError,UnicodeError):raise HLTError("HLT_JSON") from None

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def strict_json(raw):
    def pairs(items):
        result={}
        for k,v in items:
            require(k not in result,"HLT_DUPLICATE_KEY")
            result[k]=v
        return result
    def bad(_):raise HLTError("HLT_NONFINITE")
    require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,"HLT_SIZE")
    try:value=json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad)
    except (ValueError,UnicodeError,RecursionError):raise HLTError("HLT_JSON") from None
    require(type(value) is dict,"HLT_OBJECT")
    # The signed canonical envelope also must fit; peers use the same byte limit.
    require(len(canonical(value))<=MAX_BYTES,"HLT_SIZE")
    return value

def hexstr(value,n):
    return type(value) is str and re.fullmatch("[0-9a-f]{"+str(n)+"}",value) is not None

def integer(value,low,high):
    return type(value) is int and low<=value<=high

def keys(value,expected):
    return type(value) is dict and set(value)==set(expected)

def sign(unsigned,key):
    require(type(key) is bytes and len(key)==32,"HLT_KEY")
    require(type(unsigned) is dict and "mac" not in unsigned,"HLT_ENVELOPE")
    signed=dict(unsigned,mac=hmac.new(key,canonical(unsigned),hashlib.sha256).hexdigest())
    raw=canonical(signed)
    require(len(raw)<=MAX_BYTES,"HLT_SIZE")
    return raw

def verify(raw,key,expected):
    require(type(key) is bytes and len(key)==32,"HLT_KEY")
    signed=strict_json(raw)
    require(set(signed)==set(expected)|{"mac"},"HLT_ENVELOPE")
    mac=signed.pop("mac")
    require(hexstr(mac,64) and hmac.compare_digest(mac,hmac.new(key,canonical(signed),hashlib.sha256).hexdigest()),"HLT_AUTH")
    return signed

def decision(value):
    require(keys(value,("cycle","stage","request_sha256","payload")) and integer(value["cycle"],1,2)
        and value["stage"] in STAGES and hexstr(value["request_sha256"],64)
        and type(value["payload"]) is dict,"HLT_DECISION")
    return value

def validate_request(req,pairing_id,session_id,now):
    require(keys(req,REQ_KEYS) and type(req["v"]) is int and req["v"]==1 and req["kind"]=="request","HLT_VERSION")
    require(hexstr(pairing_id,32) and hexstr(session_id,32) and req["pairing_id"]==pairing_id
        and req["session_id"]==session_id and hexstr(req["request_id"],32),"HLT_ID")
    require(type(now) is int and integer(req["issued"],1,2**63-1) and abs(now-req["issued"])<=60,"HLT_CLOCK")
    op=req["op"];body=req["body"]
    require(op in OPS and type(body) is dict,"HLT_OP")
    if op=="tick":
        require(integer(req["seq"],1,40) and keys(body,("response",)),"HLT_TICK")
        if body["response"] is not None:decision(body["response"])
    else:
        require(req["seq"] is None,"HLT_SEQ")
        if op=="receipt":
            require(keys(body,("seq","request_sha256")) and integer(body["seq"],1,40)
                and hexstr(body["request_sha256"],64),"HLT_RECEIPT")
        else:require(body=={},"HLT_BODY")
    return req

def validate_status(body,app):
    require(keys(body,("state","app","app_version","capabilities","scope","authorized","expires","max_ticks",
        "next_seq","completed_cycles","last_receipt","reason","research_access","holdout")),"HLT_STATUS")
    require(body["state"] in STATES and body["app"]==app and type(body["app_version"]) is str
        and 0<len(body["app_version"])<=64 and type(body["capabilities"]) is list
        and len(body["capabilities"])==len(OPS) and all(type(x) is str for x in body["capabilities"])
        and set(body["capabilities"])==set(OPS)
        and body["scope"]==SCOPE and type(body["authorized"]) is bool and integer(body["max_ticks"],0,40)
        and integer(body["next_seq"],1,41) and body["research_access"]==body["holdout"]=="LOCKED","HLT_STATUS")
    require(body["expires"] is None or integer(body["expires"],1,2**63-1),"HLT_STATUS")
    require(body["completed_cycles"] is None or integer(body["completed_cycles"],0,2),"HLT_STATUS")
    last=body["last_receipt"]
    require(last is None or (keys(last,("seq","request_sha256")) and integer(last["seq"],1,40)
        and hexstr(last["request_sha256"],64) and last["seq"]==body["next_seq"]-1),"HLT_STATUS_RECEIPT")
    require(body["reason"] is None or (type(body["reason"]) is str and re.fullmatch("[A-Z0-9_]{1,64}",body["reason"])),"HLT_REASON")
    return body

def validate_tick(body):
    require(type(body) is dict and "completed_cycles" in body and body.get("state") in ("NEED_DECISION","SAVED","COMPLETE","STOPPED","BLOCKED","ERROR","NEEDS_REVIEW"),"HLT_STATE")
    count=body.get("completed_cycles")
    require(count is None or integer(count,0,2),"HLT_PROGRESS")
    if body["state"]=="NEED_DECISION":
        require(keys(body,("state","request","completed_cycles")),"HLT_NEED_DECISION")
        req=body["request"]
        require(keys(req,("cycle","stage","context","request_sha256")) and integer(req["cycle"],1,2)
            and req["stage"] in STAGES and type(req["context"]) is dict
            and hexstr(req["request_sha256"],64) and hmac.compare_digest(digest(req["context"]),req["request_sha256"])
            and count==req["cycle"]-1,"HLT_CONTEXT")
    elif body["state"]=="SAVED":
        require(keys(body,("state","cycle","stage","completed_cycles")) and integer(body["cycle"],1,2)
            and body["stage"] in STAGES+("FIXED_COMPUTATION",) and count==body["cycle"]-1,"HLT_SAVED")
    else:
        # Native kernel terminal evidence and the authority-inactive variant.
        require(set(body)<= {"state","completed_cycles","reason","scope","computation","scientific_evaluation",
            "independent_review","research_access","holdout","saved_results"},"HLT_TERMINAL")
        require(type(body.get("reason")) is str and re.fullmatch("[A-Z0-9_]{1,64}",body["reason"]),"HLT_REASON")
        for k,v in (("scope",SCOPE),("computation","SHARED_FIXED_FIXTURE_ONLY"),
                    ("scientific_evaluation","NOT_PERFORMED"),("independent_review","UNVERIFIED"),
                    ("research_access","LOCKED"),("holdout","LOCKED"),("saved_results","PRESERVED")):
            require(k not in body or body[k]==v,"HLT_SCOPE")
        if body["state"]=="COMPLETE":
            require(count==2 and all(k in body for k in ("scope","computation","scientific_evaluation",
                "independent_review","research_access","holdout")),"HLT_TERMINAL")
    return body

def validate_response(raw,key,req,app):
    res=verify(raw,key,RES_KEYS)
    require(type(res["v"]) is int and res["v"]==1 and res["kind"]=="response","HLT_VERSION")
    require(all(res[k]==req[k] and type(res[k]) is type(req[k]) for k in ("pairing_id","session_id","request_id","op","seq"))
        and hexstr(res["request_sha256"],64) and hmac.compare_digest(res["request_sha256"],digest(req)),"HLT_BINDING")
    body=res["body"];op=req["op"]
    if op=="status":validate_status(body,app)
    elif op=="tick":validate_tick(body)
    elif op=="receipt":
        # Candidate precise receipt shape; counterpart review pending.
        require(type(body) is dict and body.get("state") in ("FOUND","NOT_FOUND","NEEDS_REVIEW","METADATA_ONLY"),"HLT_RECEIPT")
        require(set(body)<= {"state","seq","request_sha256","result","completed_cycles","reason"}
            and body.get("seq")==req["body"]["seq"] and type(body["seq"]) is int
            and body.get("request_sha256")==req["body"]["request_sha256"],"HLT_RECEIPT_BINDING")
        if body["state"]=="FOUND":
            require(keys(body,("state","seq","request_sha256","result")),"HLT_RECEIPT")
            validate_tick(body["result"])
        else:
            require("result" not in body and (body.get("completed_cycles") is None or integer(body["completed_cycles"],0,2))
                and ("reason" not in body or type(body["reason"]) is str and re.fullmatch("[A-Z0-9_]{1,64}",body["reason"])),"HLT_RECEIPT")
    else:
        require(keys(body,("state","reason")) and body["state"] in ("STOPPED","STOP_PENDING","NEEDS_REVIEW")
            and type(body["reason"]) is str and re.fullmatch("[A-Z0-9_]{1,64}",body["reason"]),"HLT_STOP")
    return body

@dataclass(frozen=True)
class Pairing:
    port:int
    pairing_id:str
    session_id:str
    key:bytes=field(repr=False)
    app:str="Chappy-Trading-Lab"
    def __post_init__(self):
        require(integer(self.port,1,65535) and hexstr(self.pairing_id,32) and hexstr(self.session_id,32)
            and type(self.key) is bytes and len(self.key)==32 and self.app=="Chappy-Trading-Lab","HLT_PAIRING")

def loopback_post(port,raw):
    """Exactly one HTTP exchange. No proxy or redirect handling."""
    require(integer(port,1,65535) and type(raw) is bytes and 0<len(raw)<=MAX_BYTES,"HLT_TRANSPORT")
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
    try:
        conn.request("POST","/hlt/v1/rpc",body=raw,headers={"Content-Type":"application/json","Connection":"close"})
        reply=conn.getresponse()
        require(reply.status==200 and reply.getheader("Content-Type")=="application/json"
            and reply.getheader("Transfer-Encoding") is None,"HLT_HTTP")
        lengths=reply.headers.get_all("Content-Length",[])
        require(len(lengths)==1 and re.fullmatch("[0-9]{1,6}",lengths[0]) and 0<int(lengths[0])<=MAX_BYTES,"HLT_HTTP_LENGTH")
        data=reply.read(int(lengths[0])+1)
        require(len(data)==int(lengths[0]),"HLT_HTTP_LENGTH")
        return data
    except (OSError,http.client.HTTPException):raise HLTError("HLT_TRANSPORT_UNCERTAIN") from None
    finally:conn.close()

class Client:
    """One synchronous request at a time. Caller owns durable sequence and journal.
    Not registered in the released GUI; never creates a pairing or grant.
    """
    def __init__(self,pairing,*,allowed,record_intent,record_receipt,transport=loopback_post,now=lambda:int(time.time())):
        self.pairing=pairing;self.allowed=allowed;self.record_intent=record_intent
        self.record_receipt=record_receipt;self.transport=transport;self.now=now
        import threading
        self._lock=threading.Lock()
    def call(self,op,body=None,*,seq=None):
        require(self._lock.acquire(blocking=False),"HLT_BUSY")
        try:
            p=self.pairing
            req=dict(v=1,kind="request",pairing_id=p.pairing_id,session_id=p.session_id,
                request_id=uuid.uuid4().hex,issued=self.now(),op=op,seq=seq,body={} if body is None else body)
            validate_request(req,p.pairing_id,p.session_id,self.now())
            require(self.allowed(op) is True,"HLT_AUTHORITY")
            raw=sign(req,p.key)
            if op=="tick":
                # Only the digest and binding need to be journalled, never a key.
                require(self.record_intent(seq,digest(req)) is True,"HLT_INTENT")
            require(self.allowed(op) is True,"HLT_AUTHORITY")
            response=validate_response(self.transport(p.port,raw),p.key,req,p.app)
            require(self.allowed(op) is True,"HLT_AUTHORITY")
            if op=="tick":require(self.record_receipt(seq,digest(req),response) is True,"HLT_SAVE_RECEIPT")
            return response
        finally:self._lock.release()
