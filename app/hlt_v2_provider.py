"""G3 isolated candidate. No provider egress or active runtime wiring.
Use the existing Store transaction and usage counters; G4 must bind the
exclusive accounting path, installed provider capability and execution grant.
"""
from datetime import date
import hashlib
import json
import re
from app import hlt_local as old
from app import hlt_v2_codec as codec

from app.foundation_runtime import (STRICT_ROOT as ROOT, STRICT_MODE as ACCOUNTING_MODE,
    BudgetError, legacy_accounting_guard, sync_strict_runtime as sync_runtime,
    mark_strict_failure)
PROMPT_CHARS = 30000
OLD_RULE = "For textual fields use printable single-line text <=300 characters, no surrounding whitespace. "
NEW_RULE = ("For textual fields use printable single-line text, no surrounding whitespace. "
            "Preserve reasoning, caveats and evidence; do not shorten merely to meet an arbitrary field length. "
            "The assembled decision payload must fit 32768 canonical UTF-8 bytes. "
            "If the required judgment cannot fit, do not silently truncate or repair it. ")


def need(ok, code):
    if not ok:
        raise BudgetError(code)


def _hex(v, n=64):
    return type(v) is str and re.fullmatch("[0-9a-f]{%d}" % n, v) is not None


def _int(v, low=0):
    return type(v) is int and low <= v < 2**63


def prepare_prompt(request, template, *, typed_analysis=False):
    old.validate_tick(dict(state="NEED_DECISION", request=request,
                           completed_cycles=request["cycle"]-1))
    original = old.acceptance_prompt(request, template, typed_analysis=typed_analysis)
    instructions, context = original.rsplit("\n", 1)
    need(instructions.count(OLD_RULE) == 1, "PROMPT_RULE_CHANGED")
    projected = codec.canonical(json.loads(context)).decode("utf-8")
    prompt = instructions.replace(OLD_RULE, NEW_RULE, 1) + "\n" + projected
    need(len(prompt) <= PROMPT_CHARS, "PROMPT_CAPACITY")
    return prompt


def parse_model_output(raw):
    """Provider text is not a signed canonical frame; do not require key order.
    Reject invalid JSON without silently repairing it or dropping fields.
    """
    need(type(raw) is str, "MODEL_OUTPUT_TYPE")
    try:
        data=raw.encode("utf-8")
    except UnicodeError:
        raise BudgetError("MODEL_OUTPUT_UTF8") from None
    need(0<len(data)<=codec.FRAME_BYTES, "MODEL_OUTPUT_CAPACITY")
    codec._depth_scan(data)
    def pairs(items):
        out={}
        for key,value in items:
            need(key not in out,"MODEL_DUPLICATE_KEY")
            out[key]=value
        return out
    def invalid(_):
        raise BudgetError("MODEL_NUMBER")
    try:
        value=json.loads(raw,object_pairs_hook=pairs,parse_float=invalid,
                         parse_constant=invalid)
    except (ValueError,UnicodeError,RecursionError) as exc:
        if isinstance(exc,BudgetError):raise
        raise BudgetError("MODEL_JSON") from None
    need(type(value) is dict,"MODEL_SCHEMA")
    codec.canonical(value)  # int64, depth, valid Unicode and supported types
    return value


def assemble_payload(model_value, template, request, *, typed_analysis=False,
                     receipt_verifier=None):
    # Only a trusted local receipt-verifier adapter can authorize removal of
    # typed claim fields from the wire payload. No model-supplied verification.
    need(type(typed_analysis) is bool and type(model_value) is dict, "MODEL_SCHEMA")
    codec.canonical(model_value)
    value = dict(model_value)
    if typed_analysis:
        need(request["stage"]=="ANALYSIS" and "numeric_claims" in value
             and callable(receipt_verifier), "TYPED_CLAIMS_NOT_CHECKED")
        checked=receipt_verifier(request,value["numeric_claims"])
        need(type(checked) is dict and checked.get("status")=="ALL_TYPED_VALUES_MATCH",
             "TYPED_CLAIMS_MISMATCH")
        del value["numeric_claims"]
    else:
        need("numeric_claims" not in value,"TYPED_CLAIMS_UNEXPECTED")
    assembled = old.assemble_provider_payload(value, template, request)
    old.validate_provider_payload(assembled, template)
    old.validate_acceptance_payload(assembled, template, request,
                                    communication_profile=codec.PROFILE_SHA256)
    return assembled


def installed_provider_bound(provider, model, request_body):
    """No installed adapter has proved BOTH full input and enforced output bounds.
    A byte count, estimated tokenizer or requested cap is not evidence.
    This fail-closed capability is intentional; no network call here.
    """
    raise BudgetError("UNSUPPORTED_CAPABILITY:PROVIDER_HARD_TOKEN_BOUND")


def _usage(row):
    need(type(row) is dict and all(_int(row.get(k)) for k in
         ("requests","input_tokens","output_tokens","usage_missing")), "ACCOUNTING_CORRUPT")
    return row["input_tokens"] + row["output_tokens"]


def _initial():
    return dict(requests=0,input_tokens=0,output_tokens=0,usage_missing=0)


class Reservations:
    """Candidate accounting path for a single exclusive G3/G4 runtime.

    Trusted host supplies a proved bound adapter, exact provider request bytes,
    stable decision identity and current authorization. No AI/wire-supplied
    capability or quota. Existing Store serializes same-vault transactions.
    Not enabled alongside legacy before_request/on_response until G4.
    """
    def __init__(self, store, *, bound_adapter=installed_provider_bound):
        self.store=store
        self._bound=bound_adapter

    def reserve(self, *, run_id, provider, model, decision_sha256, request_body,
                day, authorized):
        need(_hex(run_id,32) and _hex(decision_sha256) and type(provider) is str
             and type(model) is str and bool(provider) and bool(model)
             and type(request_body) is bytes and bool(request_body), "RESERVATION_IDENTITY")
        need(type(day) is str and date.fromisoformat(day).isoformat()==day, "ACCOUNTING_DAY")
        need(authorized() is True, "UNAUTHORIZED")
        # The bound must describe the exact bytes actually sent, including
        # provider overhead/reasoning where applicable; test adapter only today.
        bound=self._bound(provider,model,request_body)
        req_sha=hashlib.sha256(request_body).hexdigest()
        need(type(bound) is dict and set(bound)=={"input_bound","output_bound","request_sha256","evidence"}
             and bound["request_sha256"]==req_sha and _int(bound["input_bound"],1)
             and _int(bound["output_bound"],1) and type(bound["evidence"]) is str
             and bool(bound["evidence"]), "UNSUPPORTED_CAPABILITY:UNPROVEN_BOUND")
        reserved=bound["input_bound"]+bound["output_bound"]
        rid=hashlib.sha256((run_id+":"+decision_sha256).encode("ascii")).hexdigest()
        def tx(s):
            need(authorized() is True,"UNAUTHORIZED")
            runs=s.get("runs",{})
            run=runs.get(run_id)
            need(type(run) is dict and run.get("id")==run_id and
                 run.get("phase")=="checkpoint" and run.get("state") in ("queued","running"),
                 "RUN_NOT_CHECKPOINT")
            project=run["project"]
            rows=s.setdefault(ROOT,{})
            need(rid not in rows,"RESERVATION_REPLAY")
            need(not any(r["state"] in ("PENDING","UNKNOWN","BOUND_VIOLATION") for r in rows.values()),
                 "ACCOUNTING_UNCERTAIN_OR_BUSY")
            # A legacy request already in flight cannot be bounded here.
            need(not any(r.get("phase")=="request_in_flight" for r in runs.values()),
                 "LEGACY_IN_FLIGHT")
            need(_usage(run)>=0 and run["usage_missing"]==0,"USAGE_UNKNOWN")
            budget=run["budget"];limits=s.get("usage_limits",{})
            pk=day+" / "+project
            daily=s.setdefault("usage_daily",{}).setdefault(day,_initial())
            per=s.setdefault("usage_project_daily",{}).setdefault(pk,_initial())
            for row,tc,rc in ((run,budget["tokens"],budget["requests"]),
                (daily,limits.get("daily_tokens",0),limits.get("daily_requests",0)),
                (per,limits.get("project_tokens",0),limits.get("project_requests",0))):
                used=_usage(row)
                need(row["usage_missing"]==0,"USAGE_UNKNOWN")
                need(_int(tc) and _int(rc),"ACCOUNTING_CAP")
                need((not tc or used+reserved<=tc) and (not rc or row["requests"]<rc),
                     "INSUFFICIENT_BUDGET")
            row=dict(run_id=run_id,project=project,day=day,provider=provider,model=model,
                     decision_sha256=decision_sha256,request_sha256=req_sha,
                     input_bound=bound["input_bound"],output_bound=bound["output_bound"],
                     evidence=bound["evidence"],state="PENDING")
            rows[rid]=row
            for target in (run,daily,per):target["requests"]+=1
            run["phase"]="request_in_flight";run["request_day"]=day
            run["provider_accounting"]=ACCOUNTING_MODE
            run["strict_reservation_id"]=rid
            return rid
        return self.store.change(tx)

    def settle(self,rid,usage):
        need(_hex(rid),"RESERVATION_IDENTITY")
        def tx(s):
            row=s.get(ROOT,{}).get(rid)
            need(type(row) is dict and row["state"]=="PENDING","NO_PENDING_RESERVATION")
            run=s["runs"][row["run_id"]]
            day=row["day"];pk=day+" / "+row["project"]
            need(run["phase"]=="request_in_flight" and run["request_day"]==day
                 and run.get("provider_accounting")==ACCOUNTING_MODE
                 and run.get("strict_reservation_id")==rid,
                 "ACCOUNTING_UNCERTAIN")
            targets=(run,s["usage_daily"][day],s["usage_project_daily"][pk])
            if not isinstance(usage,dict) or any(not _int(usage.get(k)) for k in
                                              ("input_tokens","output_tokens")):
                row["state"]="UNKNOWN"
                for target in targets:target["usage_missing"]+=1
                return "UNKNOWN"
            i,o=usage["input_tokens"],usage["output_tokens"]
            row.update(actual_input=i,actual_output=o)
            for target in targets:
                target["input_tokens"]+=i;target["output_tokens"]+=o
            if i>row["input_bound"] or o>row["output_bound"]:
                row["state"]="BOUND_VIOLATION"
                return "BOUND_VIOLATION"
            row["state"]="SETTLED";run["phase"]="response_received"
            return "SETTLED"
        return self.store.change(tx)


def execute_bounded_request(runtime,ledger,ledger_lock,*,provider,model,
                            decision_sha256,request_body,authorized,send,
                            bound_adapter=installed_provider_bound,day=None):
    """Candidate Runtime + existing Ledger integration. No provider is enabled
    by this helper. A trusted installed adapter must send exactly these bytes
    once, prove total input/output limits, and return provider usage.
    Caller must hold the application's exclusive host/egress control.
    """
    from datetime import datetime,timezone
    runtime.check()
    day=day or datetime.now(timezone.utc).astimezone().date().isoformat()
    reservations=Reservations(runtime.store,bound_adapter=bound_adapter)
    rid=None;lid=None
    def current():
        return not runtime.control.stop.is_set() and authorized() is True
    try:
        with runtime.store.lock:
            rid=reservations.reserve(run_id=runtime.id,provider=provider,model=model,
                decision_sha256=decision_sha256,request_body=request_body,day=day,authorized=current)
            sync_runtime(runtime)
        # Separate encrypted ledger: not cross-vault atomic. A failure
        # preserves the reserved intent; no automatic resend or refund.
        with ledger_lock:
            lid=ledger.begin(provider,model)
        def link(state):
            row=state[ROOT][rid];run=state["runs"][runtime.id]
            need(row["state"]=="PENDING" and run["strict_reservation_id"]==rid,
                 "STRICT_RUNTIME_BINDING")
            need("ledger_id" not in row,"STRICT_LEDGER_REPLAY")
            row["ledger_id"]=lid
            run.setdefault("hlt_provider_attempts",[]).append(dict(
                ledger_id=lid,provider=provider,model=model,
                reservation_id=rid,request_sha256=row["request_sha256"],
                response_validation="PENDING"))
        with runtime.store.lock:
            runtime.store.change(link)
            sync_runtime(runtime)
        need(current(),"UNAUTHORIZED")
        response=send(request_body)
        usage=response.get("usage") if type(response) is dict else None
        with runtime.store.lock:
            outcome=reservations.settle(rid,usage)
            sync_runtime(runtime)
        with ledger_lock:
            ledger.record(lid,response if type(response) is dict else {})
        need(outcome=="SETTLED",outcome)
        need(current(),"UNAUTHORIZED_AFTER_RESPONSE")
        return response
    except Exception:
        if rid is not None:
            mark_strict_failure(runtime)
        raise
    finally:
        if lid is not None:
            with ledger_lock:ledger.finish_unknown(lid)


class DecisionJournal(old.DecisionJournal):
    """Reuse claim/clock/replay logic with a separate v2 storage namespace."""
    namespace="hlt_v2_decisions"
    def answer_digest(self,answer):
        return codec.journal_result_digest(answer)
    def record_bytes(self,row):
        return codec.canonical(row)
    def validate_saved_answer(self,answer):
        old.decision(answer)
        need(len(codec.canonical(answer["payload"]))<=codec.PAYLOAD_BYTES,"DECISION_CAPACITY")
        return answer
    def validate_answer(self,answer):
        return self.validate_saved_answer(answer)


def unsupported_execution_capability():
    # The installed provider route is not proven. Never treat a fixture
    # adapter or successful control exchange as an execution capability.
    return False


def submit_execution(link,runtime,decisions,scheduler,*,allowed,decide,
                     capability_ready=unsupported_execution_capability):
    """Connect an already authorized ExecutionLink to the existing scheduler.
    No grant is created here. Trusted host must provide current consent,
    provider identity, exclusive application egress and a proven capability.
    The default installed path refuses. A decision adapter must use strict
    reservations; normal Runtime accounting is not sufficient.
    """
    from app.foundation_projects import validate_root,project_lock
    need(capability_ready() is True,"UNSUPPORTED_CAPABILITY:PROVIDER_HARD_TOKEN_BOUND")
    need(decisions.j is link.journal and decisions.rt is runtime
         and runtime.store is link.store and runtime.project==link.project,
         "EXECUTION_RUNTIME_BINDING")
    journal=link.journal
    d=decisions.snapshot();r=journal.snapshot();b=runtime.budget
    need(b.requests==d["max_decisions"]+1 and b.tools==b.turns==r["max_ticks"]
         and b.seconds<=1800 and b.tokens<=30000 and not b.early_done
         and not b.end_text and not b.objective_path,"EXECUTION_RUNTIME_LIMIT")
    root=str(validate_root(link.root))
    def guard():
        runtime.check()
        need(allowed() is True and link.current() and capability_ready() is True
             and not journal.snapshot()["stop_latched"],"EXECUTION_AUTHORITY")
        decisions.clock(link.now())
    def last():
        ticks=journal.snapshot()["ticks"]
        return ticks[-1]["result"] if ticks else None
    def bounded_decide(q,rt):
        guard()
        before=rt.data["requests"]
        payload=decide(q,rt)
        need(rt.data["requests"]==before+1
             and rt.data.get("provider_accounting")==ACCOUNTING_MODE,
             "STRICT_PROVIDER_ACCOUNTING")
        state=rt.store.read()
        rid=rt.data.get("strict_reservation_id")
        row=state.get(ROOT,{}).get(rid)
        need(type(row) is dict and row.get("state")=="SETTLED"
             and row.get("run_id")==rt.id and row.get("decision_sha256")==q["request_sha256"],
             "STRICT_PROVIDER_RECEIPT")
        guard()
        return payload
    def work():
        out=[None]
        try:
            with project_lock(root):
                guard()
                ticks=journal.snapshot()["ticks"]
                need(runtime.data["phase"]=="checkpoint"
                     and runtime.data["turns"]==runtime.data["tools"]==len(ticks)
                     and journal.pending() is None,"EXECUTION_CHECKPOINT")
                end=last()
                if end and end["state"] not in ("NEED_DECISION","SAVED"):
                    need(False,"EXECUTION_ALREADY_TERMINAL")
                def execute(_prompt,rt):
                    guard()
                    prev=last();answer=None
                    if prev and prev["state"]=="NEED_DECISION":
                        answer=decisions.resolve(prev["request"],
                            allowed=lambda _:allowed() is True and link.current(),
                            now=link.now,decide=bounded_decide)
                    guard()
                    rt.on_tool()
                    out[0]=link.tick(answer)
                    return out[0]["state"]
                def commit(_prompt,_answer):
                    runtime.data["hlt_session_id"]=journal.sid
                    runtime.data["hlt_last_state"]=out[0]["state"]
                runtime.run("HLT v2 fixed artificial control",execute,commit,
                    objective=lambda:out[0] is not None and out[0]["state"]=="COMPLETE",
                    checkpoint_stop=lambda:out[0] is not None and out[0]["state"] not in ("NEED_DECISION","SAVED"))
                if out[0] is not None and out[0]["state"] not in ("NEED_DECISION","SAVED"):
                    runtime.data["hlt_terminal"]={k:out[0].get(k) for k in ("state","reason","completed_cycles")}
                    runtime.save()
        except Exception:
            if runtime.data["state"]=="queued":runtime.state("needs_review")
            raise
        finally:
            link.close()
    with scheduler.lock:
        need(not scheduler.updating and not any(
            item[0].project==runtime.project for item in scheduler.jobs.values()),
            "EXECUTION_PROJECT_BUSY")
        guard()
        scheduler.submit(runtime,work,root)
    return runtime.id
