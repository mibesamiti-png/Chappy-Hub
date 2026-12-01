"""G4 candidate: authenticated v2 responses and a profile-bound Store journal.

No listener, network, grant, provider or released GUI wiring. A trusted host
must verify the bilateral durable pin and current grant, and supply exactly
one transport call. The journal is separate from v1 and never replays ticks.
"""
import http.client
import re
import threading
import time
import uuid
from app import hlt_local as legacy
from app import hlt_v2_codec as codec

NAMESPACE = "hlt_v2_sessions"
PROFILE = codec.PROFILE_SHA256


def require(ok, category, detail):
    codec.require(ok,category,detail)


def validate_response(raw, key, request, app="Chappy-Trading-Lab"):
    body=codec.verify_response_envelope(raw,key,request)
    try:
        return legacy.validate_response_body(body,request,app)
    except (legacy.HLTError,TypeError,KeyError,ValueError):
        raise codec.CodecError("MALFORMED","RESPONSE_BODY") from None


class Journal:
    """Single-installation Store journal; explicit new session only.

    pin_reader is a trusted local adapter returning the current verified
    bilateral pin digest, not a hash supplied by the peer or model. G4 must
    connect actual N2 persistent proof; this class does not establish it.
    """
    def __init__(self,store,pairing,project,*,contract_sha256,pin_reader,
                 create=False,max_ticks=None):
        self.store=store;self.pairing=pairing;self.sid=pairing.session_id
        self.pin_reader=pin_reader
        require(legacy.hexstr(contract_sha256,64) and type(project) is str
                and 0<len(project)<=128,"MALFORMED","JOURNAL_BINDING")
        self.binding=dict(profile_sha256=PROFILE,contract_sha256=contract_sha256,
            pairing_id=pairing.pairing_id,session_id=self.sid,project=project,
            app=pairing.app,port=pairing.port)
        self.check_pin()
        if create:
            require(legacy.integer(max_ticks,1,40),"MALFORMED","TICK_LIMIT")
            def init(s):
                rows=s.setdefault(NAMESPACE,{})
                require(self.sid not in rows and self.sid not in s.get("hlt_sessions",{})
                        and len(rows)<16,"PROFILE_MISMATCH","SESSION_EXISTS_OR_LIMIT")
                rows[self.sid]=dict(schema=2,binding=self.binding,max_ticks=max_ticks,
                                    ticks=[],stop_latched=False)
            store.change(init)
        else:
            require(max_ticks is None,"MALFORMED","JOURNAL_REOPEN")
        self.snapshot()

    def check_pin(self):
        pin=self.pin_reader()
        require(type(pin) is dict and set(pin)=={"profile_sha256","contract_sha256",
                "pairing_id","session_id"} and all(pin[k]==self.binding[k] for k in pin),
                "PROFILE_MISMATCH","PIN")

    def _row(self,s):
        r=s.get(NAMESPACE,{}).get(self.sid)
        require(legacy.keys(r,("schema","binding","max_ticks","ticks","stop_latched"))
                and type(r["schema"]) is int and r["schema"]==2
                and r["binding"]==self.binding and legacy.integer(r["max_ticks"],1,40)
                and type(r["stop_latched"]) is bool and type(r["ticks"]) is list
                and len(r["ticks"])<=r["max_ticks"],"PROFILE_MISMATCH","JOURNAL")
        for i,t in enumerate(r["ticks"],1):
            require(legacy.keys(t,("seq","request_sha256","result","result_sha256"))
                    and legacy.integer(t["seq"],i,i) and legacy.hexstr(t["request_sha256"],64),
                    "UNCERTAIN_COMMIT","JOURNAL_ENTRY")
            if t["result"] is None:
                require(i==len(r["ticks"]) and t["result_sha256"] is None,
                        "UNCERTAIN_COMMIT","PENDING")
            else:
                legacy.validate_tick(t["result"])
                require(len(codec.canonical(t["result"]))<=codec.FRAME_BYTES
                        and t["result_sha256"]==codec.journal_result_digest(t["result"]),
                        "UNCERTAIN_COMMIT","RESULT_DIGEST")
                if t["result"]["state"] not in ("SAVED","NEED_DECISION"):
                    require(i==len(r["ticks"]),"UNCERTAIN_COMMIT","TERMINAL_ORDER")
        return r

    def snapshot(self):
        self.check_pin()
        return self._row(self.store.read())

    def pending(self):
        ticks=self.snapshot()["ticks"]
        if ticks and ticks[-1]["result"] is None:
            return {k:ticks[-1][k] for k in ("seq","request_sha256")}
        return None

    def next_seq(self):
        r=self.snapshot();ticks=r["ticks"]
        require(not r["stop_latched"] and len(ticks)<r["max_ticks"],
                "UNAUTHORIZED","STOP_OR_LIMIT")
        require(not ticks or ticks[-1]["result"] is not None,
                "UNCERTAIN_COMMIT","PENDING")
        require(not ticks or ticks[-1]["result"]["state"] in ("SAVED","NEED_DECISION"),
                "STALE","TERMINAL")
        return len(ticks)+1

    def record_intent(self,seq,request_sha256):
        self.check_pin()
        require(legacy.integer(seq,1,40) and legacy.hexstr(request_sha256,64),
                "MALFORMED","INTENT")
        def tx(s):
            r=self._row(s);ticks=r["ticks"]
            require(not r["stop_latched"] and seq==len(ticks)+1<=r["max_ticks"],
                    "STALE","INTENT_ORDER")
            require(not ticks or (ticks[-1]["result"] is not None
                and ticks[-1]["result"]["state"] in ("SAVED","NEED_DECISION")),
                "UNCERTAIN_COMMIT","PENDING_OR_TERMINAL")
            ticks.append(dict(seq=seq,request_sha256=request_sha256,result=None,result_sha256=None))
        self.store.change(tx)

    def record_receipt(self,seq,request_sha256,result):
        self.check_pin()
        legacy.validate_tick(result)
        require(len(codec.canonical(result))<=codec.FRAME_BYTES,"CAPACITY","JOURNAL_RESULT")
        entry=dict(seq=seq,request_sha256=request_sha256,result=result,
                   result_sha256=codec.journal_result_digest(result))
        def tx(s):
            ticks=self._row(s)["ticks"]
            require(bool(ticks) and seq==len(ticks) and ticks[-1]["request_sha256"]==request_sha256,
                    "STALE","RECEIPT_BINDING")
            if ticks[-1]["result"] is not None:
                require(ticks[-1]==entry,"UNCERTAIN_COMMIT","RECEIPT_CHANGED")
                return
            ticks[-1]=entry
        self.store.change(tx)

    def latch_stop(self):
        # Local stop remains possible even when the peer pin cannot be read.
        def tx(s):
            self._row(s)["stop_latched"]=True
        self.store.change(tx)


def loopback_post(port,raw):
    """One direct loopback data exchange, no retry."""
    return _loopback_post(port,raw,"/hlt/v2/rpc",codec.FRAME_BYTES)


def control_post(port,raw):
    """Explicit control endpoint only. No fallback to either RPC version."""
    from app.hlt_v2_contract import CONTROL_PATH, CONTROL_BYTES
    return _loopback_post(port,raw,CONTROL_PATH,CONTROL_BYTES)


def _loopback_post(port,raw,path,ceiling):
    require(legacy.integer(port,1,65535) and type(raw) is bytes
            and 0<len(raw)<=ceiling,"MALFORMED","TRANSPORT")
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
    try:
        conn.request("POST",path,body=raw,
                     headers={"Content-Type":"application/json","Connection":"close"})
        reply=conn.getresponse()
        require(reply.status==200 and reply.getheader("Content-Type")=="application/json"
                and reply.getheader("Transfer-Encoding") is None,
                "UNCERTAIN_COMMIT","HTTP")
        lengths=reply.headers.get_all("Content-Length",[])
        require(len(lengths)==1 and re.fullmatch("[0-9]{1,6}",lengths[0])
                and 0<int(lengths[0])<=ceiling,"UNCERTAIN_COMMIT","HTTP_LENGTH")
        data=reply.read(int(lengths[0])+1)
        require(len(data)==int(lengths[0]),"UNCERTAIN_COMMIT","HTTP_LENGTH")
        return data
    except (OSError,http.client.HTTPException):
        raise codec.CodecError("UNCERTAIN_COMMIT","TRANSPORT") from None
    finally:conn.close()


class Client:
    """One synchronous request; no retry or automatic legacy fallback.

    A successful tick reply is provisional. Only authenticated FOUND from
    the exact receipt request can resolve a pending intent, including STOPPED.
    Old authorized stop is a separate caller-owned control path.
    """
    def __init__(self,journal,*,allowed,transport,now=lambda:int(time.time())):
        self.journal=journal;self.pairing=journal.pairing;self.allowed=allowed
        self.transport=transport;self.now=now;self.lock=threading.Lock()

    def call(self,op,body=None,*,seq=None):
        require(self.lock.acquire(blocking=False),"STALE","BUSY")
        try:
            j=self.journal;p=self.pairing
            j.check_pin()
            require(self.allowed(op) is True,"UNAUTHORIZED","CURRENT_GRANT")
            req=dict(v=2,kind="request",profile_sha256=PROFILE,pairing_id=p.pairing_id,
                session_id=p.session_id,request_id=uuid.uuid4().hex,issued=self.now(),
                op=op,seq=seq,body={} if body is None else body)
            raw=codec.sign_request(req,p.key,pairing_id=p.pairing_id,
                                   session_id=p.session_id,now=self.now())
            if op=="tick":
                j.record_intent(seq,codec.request_digest(req))
            j.check_pin()
            require(self.allowed(op) is True,"UNAUTHORIZED","CURRENT_GRANT")
            out=validate_response(self.transport(p.port,raw),p.key,req,p.app)
            j.check_pin()
            require(self.allowed(op) is True,"UNAUTHORIZED","CURRENT_GRANT")
            return out
        finally:self.lock.release()

    def reconcile(self):
        pending=self.journal.pending()
        require(pending is not None,"STALE","NO_PENDING")
        out=self.call("receipt",pending)
        if out["state"]=="FOUND":
            self.journal.record_receipt(pending["seq"],pending["request_sha256"],out["result"])
        return out["state"]


# Versioned initial setup is separate from a grant or a live connection.
# Candidate handoff format for bilateral review; not a released Lab export.
PAIRING_FILENAME="hlt_v2_pairing.dpapi"
PAIRING_FIELDS=("schema","app","scope","port","pairing_id","session_id","key_hex","profile_sha256")

def import_pairing_record(raw):
    """Never accept a v1 record, an unknown profile or a downgrade."""
    require(type(raw) is str and 0<len(raw)<=2048,"MALFORMED","PAIRING_RECORD")
    obj=codec.decode(raw.encode("utf-8"))
    require(legacy.keys(obj,PAIRING_FIELDS) and type(obj["schema"]) is int
            and obj["schema"]==2 and obj["scope"]==legacy.SCOPE
            and obj["profile_sha256"]==PROFILE and legacy.hexstr(obj["key_hex"],64),
            "PROFILE_MISMATCH","PAIRING_RECORD")
    return legacy.Pairing(obj["port"],obj["pairing_id"],obj["session_id"],
                          bytes.fromhex(obj["key_hex"]),obj["app"])


def import_protected_pairing(path,*,unprotect=None):
    from pathlib import Path
    from app.foundation_projects import reject_link
    p=Path(path)
    require(p.is_absolute() and p.name==PAIRING_FILENAME
            and not str(p).startswith(("\\\\","//")),"MALFORMED","PAIRING_FILE")
    for ancestor in (p,*p.parents):reject_link(ancestor)
    require(p.is_file() and 1<=p.stat().st_size<=16384,"MALFORMED","PAIRING_FILE")
    if unprotect is None:
        import win32crypt
        unprotect=lambda data:win32crypt.CryptUnprotectData(data,None,None,None,1)[1]
    try:
        with p.open("rb") as stream:data=stream.read(16385)
        require(1<=len(data)<=16384,"MALFORMED","PAIRING_FILE")
        return import_pairing_record(unprotect(data).decode("utf-8"))
    except Exception:
        raise codec.CodecError("MALFORMED","PAIRING_UNREADABLE") from None


def check_initial_pairing(store,pairing,project):
    """Read-only setup eligibility. No new authority or persistent claim.
    Never reuse any existing v1/v2 session or a missing project.
    """
    state=store.read()
    row=state.get("projects",{}).get(project)
    require(type(row) is dict and type(row.get("root")) is str and bool(row["root"]),
            "UNAUTHORIZED","PROJECT")
    sid=pairing.session_id
    for namespace in ("hlt_project_bindings","hlt_sessions","hlt_v2_sessions",
                      "cq02_v2_contract_pins","cq02_v2_setup_intents"):
        require(sid not in state.get(namespace,{}),"PROFILE_MISMATCH","SESSION_ALREADY_BOUND")
    return dict(version=2,profile_sha256=PROFILE,state="SETUP_ONLY",
                authority="NOT_ESTABLISHED",production_execution=False)


def control_setup_mode(store,pairing,project):
    """Read-only selection for the separate control plane, not a grant."""
    from app import hlt_v2_contract as control
    state=store.read()
    row=state.get("projects",{}).get(project)
    require(type(row) is dict and type(row.get("root")) is str and bool(row["root"]),
            "UNAUTHORIZED","PROJECT")
    sid=pairing.session_id
    for ns in ("hlt_project_bindings","hlt_sessions","hlt_v2_sessions"):
        require(sid not in state.get(ns,{}),"PROFILE_MISMATCH","SESSION_ALREADY_BOUND")
    intent=state.get(control.CONTROL_INTENTS,{}).get(sid)
    if intent is None:
        check_initial_pairing(store,pairing,project)
        return "SETUP"
    require(type(intent) is dict and intent.get("state")=="CONFIRMED"
            and intent.get("project")==project
            and intent.get("project_root_sha256")==control.digest(row["root"])
            and intent.get("pairing_id")==pairing.pairing_id
            and intent.get("session_id")==sid and intent.get("profile_sha256")==PROFILE,
            "PROFILE_MISMATCH","CONTROL_SETUP_REVIEW")
    pin=control.read_pin(store,pairing.key,"HUB",pairing.pairing_id,sid)
    require(pin["body"]["contract"]["contract_sha256"]==intent.get("contract_sha256"),
            "PROFILE_MISMATCH","CONTROL_PIN_CHANGED")
    return "RECONNECT"


def exchange_control(store,pairing,project,*,mode,approved,allowed,
                     transport=control_post,now=lambda:int(time.time())):
    """One explicit setup-only exchange. Do not retain an execution-capable proof.
    No API egress, execution grant, runtime, data-plane journal or tick.
    Caller owns the existing desktop setup lock and cancels via allowed().
    """
    from app import hlt_v2_contract as control
    require(approved is True and allowed() is True,"UNAUTHORIZED","CONTROL_SETUP")
    require(mode in ("SETUP","RECONNECT") and control_setup_mode(store,pairing,project)==mode,
            "PROFILE_MISMATCH","CONTROL_SETUP_CHANGED")
    root=store.read()["projects"][project]["root"]
    def current():
        return (allowed() is True and store.read().get("projects",{}).get(project,{}).get("root")==root)
    cc=control.ControlClient(store,pairing,transport=transport,allowed=current,now=now)
    try:
        binding=cc.setup(project) if mode=="SETUP" else cc.reconnect()
        require(current(),"UNAUTHORIZED","CONTROL_SETUP_CHANGED")
        require(control_setup_mode(store,pairing,project)=="RECONNECT",
                "PROFILE_MISMATCH","CONTROL_SETUP_CHANGED")
        return dict(state="CONTROL_CONFIRMED",version=2,profile_sha256=PROFILE,
                    contract_sha256=binding["contract_sha256"],authority="NOT_ESTABLISHED",
                    production_execution=False)
    finally:cc.connection.invalidate()


def fresh_execution_deadline(store,pairing,project,*,allowed,now,
                             control_transport=control_post,data_transport=loopback_post):
    """Read-only signed peer expiry before issuing local execution consent."""
    from app import hlt_v2_contract as control
    require(allowed() is True and control_setup_mode(store,pairing,project)=="RECONNECT",
            "UNAUTHORIZED","CONTROL_SETUP")
    root=store.read()["projects"][project]["root"]
    def current():
        return allowed() is True and store.read().get("projects",{}).get(project,{}).get("root")==root
    cc=control.ControlClient(store,pairing,transport=control_transport,allowed=current,now=now)
    try:
        pin=cc.reconnect()
        cc.connection.read()
        require(current(),"UNAUTHORIZED","CURRENT_GRANT")
        p=pairing
        req=dict(v=2,kind="request",profile_sha256=PROFILE,pairing_id=p.pairing_id,
                 session_id=p.session_id,request_id=uuid.uuid4().hex,issued=now(),
                 op="status",seq=None,body={})
        raw=codec.sign_request(req,p.key,pairing_id=p.pairing_id,
                               session_id=p.session_id,now=now())
        status=validate_response(data_transport(p.port,raw),p.key,req,p.app)
        cc.connection.read()
        require(current() and pin["contract_sha256"]==
                store.read()[control.CONTROL_INTENTS][p.session_id]["contract_sha256"],
                "PROFILE_MISMATCH","EXECUTION_CONTRACT")
        require(status["authorized"] is True and type(status["expires"]) is int
                and now()<status["expires"] and status["max_ticks"]==40
                and status["state"]=="WAITING" and status["next_seq"]==1
                and status["last_receipt"] is None,
                "UNAUTHORIZED","REMOTE_GRANT")
        return status["expires"]
    finally:cc.connection.invalidate()


class ExecutionLink:
    """Trusted execution-host adapter, separate from contract-only desktop setup.

    Requires existing explicit finite local consent and the host's current
    authorization callback. It creates no grant or Runtime, invokes no AI,
    and cannot infer consent from a peer's status. Installed host must own
    the project/egress locks and provider-capability gate before using it.
    """
    def __init__(self,store,pairing,project,*,approved,authorized,max_ticks,
                 control_transport=control_post,data_transport=loopback_post,
                 now=lambda:int(time.time())):
        from app import hlt_v2_contract as control
        require(approved is True and authorized() is True,"UNAUTHORIZED","EXECUTION_CONSENT")
        require(legacy.integer(max_ticks,1,40),"MALFORMED","TICK_LIMIT")
        self.store=store;self.pairing=pairing;self.project=project
        self.authorized=authorized;self.now=now;self.data_transport=data_transport
        self.max_ticks=max_ticks
        self.lock=threading.Lock()
        state=store.read();sid=pairing.session_id
        row=state.get(control.CONTROL_INTENTS,{}).get(sid)
        root=state.get("projects",{}).get(project,{}).get("root")
        require(type(root) is str and bool(root) and type(row) is dict
                and row.get("state")=="CONFIRMED" and row.get("project")==project
                and row.get("project_root_sha256")==control.digest(root)
                and row.get("pairing_id")==pairing.pairing_id
                and row.get("session_id")==sid and row.get("profile_sha256")==PROFILE
                and sid not in state.get("hlt_project_bindings",{})
                and sid not in state.get("hlt_sessions",{}),
                "PROFILE_MISMATCH","EXECUTION_BINDING")
        self.root=root;self.intent=row
        self.control=control.ControlClient(store,pairing,transport=control_transport,
                                          allowed=self.current,now=now)
        self.journal=None;self.client=None
        try:
            pin=self.control.reconnect()
            require(pin["contract_sha256"]==row.get("contract_sha256"),
                    "PROFILE_MISMATCH","EXECUTION_CONTRACT")
            # Check signed current peer state before creating a mutation journal.
            status=self._status()
            require(status["authorized"] is True and type(status["expires"]) is int
                    and self.now()<status["expires"] and status["max_ticks"]==max_ticks,
                    "UNAUTHORIZED","REMOTE_GRANT")
            self.peer_expires=status["expires"]
            existing=sid in store.read().get(NAMESPACE,{})
            if not existing:
                require(status["next_seq"]==1 and status["last_receipt"] is None
                        and status["state"]=="WAITING","STALE","REMOTE_NOT_NEW")
            kw=dict(contract_sha256=pin["contract_sha256"],pin_reader=self.control.connection.read)
            self.journal=Journal(store,pairing,project,**kw) if existing else Journal(
                store,pairing,project,create=True,max_ticks=max_ticks,**kw)
            local=self.journal.snapshot()
            require(local["max_ticks"]==max_ticks and not local["stop_latched"],
                    "UNAUTHORIZED","LOCAL_STOP_OR_LIMIT")
            self.client=Client(self.journal,allowed=lambda op:self.current(),
                               transport=data_transport,now=now)
            # A pending request may be reconciled, never reissued.
            if self.journal.pending() is not None:
                require(self.client.reconcile()=="FOUND","UNCERTAIN_COMMIT","PENDING_RECEIPT")
                status=self._status()
            self._match(status)
        except BaseException:
            self.close()
            raise

    def current(self):
        from app import hlt_v2_contract as control
        state=self.store.read();sid=self.pairing.session_id
        return (self.authorized() is True
                and (not hasattr(self,"peer_expires") or self.now()<self.peer_expires)
                and state.get("projects",{}).get(self.project,{}).get("root")==self.root
                and state.get(control.CONTROL_INTENTS,{}).get(sid)==self.intent
                and sid not in state.get("hlt_project_bindings",{})
                and sid not in state.get("hlt_sessions",{}))

    def _status(self):
        self.control.connection.read()
        require(self.current(),"UNAUTHORIZED","CURRENT_GRANT")
        p=self.pairing
        req=dict(v=2,kind="request",profile_sha256=PROFILE,pairing_id=p.pairing_id,
                 session_id=p.session_id,request_id=uuid.uuid4().hex,issued=self.now(),
                 op="status",seq=None,body={})
        raw=codec.sign_request(req,p.key,pairing_id=p.pairing_id,
                               session_id=p.session_id,now=self.now())
        out=validate_response(self.data_transport(p.port,raw),p.key,req,p.app)
        self.control.connection.read()
        require(self.current(),"UNAUTHORIZED","CURRENT_GRANT")
        return out

    def _match(self,status):
        row=self.journal.snapshot();ticks=row["ticks"]
        last=None if not ticks else {k:ticks[-1][k] for k in ("seq","request_sha256")}
        require(status["authorized"] is True and type(status["expires"]) is int
                and self.now()<status["expires"] and status["expires"]==self.peer_expires
                and status["max_ticks"]==self.max_ticks
                and status["next_seq"]==len(ticks)+1 and status["last_receipt"]==last
                and status["state"] not in ("STOPPED","NEEDS_REVIEW","ERROR","BLOCKED"),
                "UNCERTAIN_COMMIT","REMOTE_CHECKPOINT")

    def tick(self,answer):
        require(self.lock.acquire(blocking=False),"STALE","BUSY")
        try:
            # Startup/reopen matches remote checkpoint. Subsequent signed
            # tick/receipt exchanges already enforce peer authority and sequence.
            require(self.current(),"UNAUTHORIZED","CURRENT_GRANT")
            seq=self.journal.next_seq()
            result=self.client.call("tick",{"response":answer},seq=seq)
            require(self.client.reconcile()=="FOUND","UNCERTAIN_COMMIT","RECEIPT")
            require(self.journal.snapshot()["ticks"][-1]["result"]==result,
                    "UNCERTAIN_COMMIT","RECEIPT_CHANGED")
            return result
        except BaseException:
            self.close()
            raise
        finally:self.lock.release()

    def close(self):
        self.control.connection.invalidate()
