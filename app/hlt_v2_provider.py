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
from app.siwc_protocol import strict_provider_egress, accounted_provider_dispatch

from app.foundation_runtime import (STRICT_ROOT as ROOT, STRICT_MODE as ACCOUNTING_MODE,
    BudgetError, legacy_accounting_guard, sync_strict_runtime as sync_runtime,
    mark_strict_failure)
STRICT_POLICY = "STRICT_PRE_SEND_TOTAL"
REPORTED_POLICY = "REPORTED_USAGE_STOP"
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
    policy=STRICT_POLICY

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
        req_sha=hashlib.sha256(request_body).hexdigest()
        if self.policy==STRICT_POLICY:
            bound=self._bound(provider,model,request_body)
            need(type(bound) is dict and set(bound)=={"input_bound","output_bound","request_sha256","evidence"}
                 and bound["request_sha256"]==req_sha and _int(bound["input_bound"],1)
                 and _int(bound["output_bound"],1) and type(bound["evidence"]) is str
                 and bool(bound["evidence"]), "UNSUPPORTED_CAPABILITY:UNPROVEN_BOUND")
            reserved=bound["input_bound"]+bound["output_bound"]
        else:
            need(self.policy==REPORTED_POLICY,"EXECUTION_BUDGET_POLICY")
            bound=dict(input_bound=None,output_bound=None,evidence="REPORTED_USAGE_NOT_HARD_CAP")
            reserved=None
        rid=hashlib.sha256((run_id+":"+decision_sha256).encode("ascii")).hexdigest()
        def tx(s):
            need(authorized() is True,"UNAUTHORIZED")
            runs=s.get("runs",{})
            run=runs.get(run_id)
            need(type(run) is dict and run.get("id")==run_id and
                 run.get("phase")=="checkpoint" and run.get("state") in ("queued","running"),
                 "RUN_NOT_CHECKPOINT")
            if "provider_budget_policy" in run or run.get("provider_accounting")==ACCOUNTING_MODE:
                need(run.get("provider_budget_policy",STRICT_POLICY)==self.policy,
                     "EXECUTION_BUDGET_POLICY_CHANGED")
            elif self.policy==REPORTED_POLICY:
                need(run["requests"]==0,"EXECUTION_BUDGET_POLICY_CHANGED")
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
                token_ok=(not tc or (used+reserved<=tc if reserved is not None else used<tc))
                need(token_ok and (not rc or row["requests"]<rc),"INSUFFICIENT_BUDGET")
            row=dict(run_id=run_id,project=project,day=day,provider=provider,model=model,
                     decision_sha256=decision_sha256,request_sha256=req_sha,
                     input_bound=bound["input_bound"],output_bound=bound["output_bound"],
                     evidence=bound["evidence"],state="PENDING",
                     recovery=dict(schema=1,phase="PREPARED"))
            if self.policy==REPORTED_POLICY:row["budget_policy"]=self.policy
            rows[rid]=row
            for target in (run,daily,per):target["requests"]+=1
            run["phase"]="request_in_flight";run["request_day"]=day
            run["provider_accounting"]=ACCOUNTING_MODE
            if self.policy==REPORTED_POLICY:run["provider_budget_policy"]=self.policy
            run["strict_reservation_id"]=rid
            return rid
        return self.store.change(tx)

    def settle(self,rid,usage):
        need(_hex(rid),"RESERVATION_IDENTITY")
        def tx(s):
            row=s.get(ROOT,{}).get(rid)
            need(type(row) is dict and row["state"]=="PENDING","NO_PENDING_RESERVATION")
            run=s["runs"][row["run_id"]]
            need(row.get("budget_policy",STRICT_POLICY)==self.policy
                 and run.get("provider_budget_policy",STRICT_POLICY)==self.policy,
                 "EXECUTION_BUDGET_POLICY_CHANGED")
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
            if self.policy==STRICT_POLICY and (i>row["input_bound"] or o>row["output_bound"]):
                row["state"]="BOUND_VIOLATION"
                return "BOUND_VIOLATION"
            if self.policy==REPORTED_POLICY:
                # Actual totals, not an estimate. Crossing the threshold is
                # recorded as such, not as a proved-bound violation.
                limits=s.get("usage_limits",{})
                caps=(run["budget"]["tokens"],limits.get("daily_tokens",0),limits.get("project_tokens",0))
                row["threshold_reached"]=any(cap and _usage(t)>=cap for t,cap in zip(targets,caps))
            row["state"]="SETTLED";run["phase"]="response_received"
            return "SETTLED"
        return self.store.change(tx)


class ReportedReservations(Reservations):
    """Explicit alternative candidate: stop before the next send at threshold.
    No guarantee of a pre-send total, actual charge or Work usage. Same durable
    reservation, exactly-once accounting and uncertainty rules as strict mode.
    Not selectable by the installed host or a strict ExecutionConsent.
    """
    policy=REPORTED_POLICY

    def __init__(self,store,*,approved_policy):
        need(approved_policy==REPORTED_POLICY,"EXECUTION_BUDGET_POLICY")
        super().__init__(store)


def execute_bounded_request(runtime,ledger,ledger_lock,*,provider,model,
                            decision_sha256,request_body,authorized,send,
                            bound_adapter=installed_provider_bound,day=None):
    return _execute_accounted_request(runtime,ledger,ledger_lock,provider=provider,model=model,
        decision_sha256=decision_sha256,request_body=request_body,authorized=authorized,
        send=send,reservations=Reservations(runtime.store,bound_adapter=bound_adapter),day=day)


def execute_reported_request(runtime,ledger,ledger_lock,*,provider,model,
                            decision_sha256,request_body,authorized,send,approved_policy,
                            capability_ready=lambda:False,day=None):
    """Unactivated candidate. Explicit policy and trusted capability required.
    Neither existing strict consent nor an ordinary continue instruction is
    a production grant for this path.
    """
    need(approved_policy==REPORTED_POLICY,"EXECUTION_BUDGET_POLICY")
    need(capability_ready() is True,"UNSUPPORTED_CAPABILITY:REPORTED_PROVIDER_ROUTE")
    return _execute_accounted_request(runtime,ledger,ledger_lock,provider=provider,model=model,
        decision_sha256=decision_sha256,request_body=request_body,
        authorized=lambda:capability_ready() is True and authorized() is True,
        send=send,reservations=ReportedReservations(runtime.store,approved_policy=approved_policy),day=day)


# RCV-01: durable boundary evidence only. No replay or new authority.
def recovery_boundary(runtime,rid,previous,phase,**facts):
    with runtime.store.lock:
        def tx(state):
            run=state["runs"][runtime.id];row=state[ROOT][rid]
            need(row["run_id"]==runtime.id and run.get("strict_reservation_id")==rid,
                 "RECOVERY_BINDING")
            marker=row.get("recovery")
            need(type(marker) is dict and marker.get("schema")==1
                 and marker.get("phase")==previous,"RECOVERY_PHASE")
            marker.update(phase=phase,**facts)
        runtime.store.change(tx)
        sync_runtime(runtime)


def recovery_response(response):
    # Local encrypted Store only; never record headers, credentials, or raw
    # exception strings. Bounded normalized response, not a wire receipt.
    if type(response) is not dict:return dict(capture="UNAVAILABLE")
    try:
        value={k:response[k] for k in ("status","output","usage") if k in response}
        data=json.dumps(value,ensure_ascii=False,sort_keys=True,
                        separators=(",",":"),allow_nan=False).encode("utf-8")
    except (ValueError,TypeError,UnicodeError,RecursionError):
        return dict(capture="UNAVAILABLE")
    out=dict(capture="DIGEST_ONLY",response_sha256=hashlib.sha256(data).hexdigest(),
             response_bytes=len(data))
    if len(data)<=128*1024:
        out.update(capture="RETAINED",response=json.loads(data))
    return out


def recovery_assessment(state,run,ledger_rows,decisions=()):
    """Read-only diagnosis, never an execution/retry grant.
    The caller must validate the historical journal binding separately.
    Missing markers on old trials are not proof of no dispatch.
    """
    need(state.get("runs",{}).get(run.get("id"))==run,"RECOVERY_BINDING")
    rows=state.get(ROOT,{})
    need(type(rows) is dict and type(ledger_rows) is dict,"RECOVERY_ROWS")
    attempts=run.get("hlt_provider_attempts",[])
    need(type(attempts) is list and all(type(a) is dict for a in attempts),"RECOVERY_ATTEMPTS")
    items=[];linked=set();seen=set()
    for rid,row in rows.items():
        if type(row) is not dict or row.get("run_id")!=run.get("id"):continue
        decision=row.get("decision_sha256")
        need(_hex(run.get("id"),32) and _hex(decision)
             and rid==hashlib.sha256((run["id"]+":"+decision).encode("ascii")).hexdigest()
             and _hex(row.get("request_sha256")) and row.get("project")==run.get("project")
             and row.get("state") in ("PENDING","SETTLED","UNKNOWN","BOUND_VIOLATION"),
             "RECOVERY_RESERVATION")
        need(decision not in seen,"RECOVERY_DUPLICATE");seen.add(decision)
        a=[x for x in attempts if x.get("reservation_id")==rid]
        lid=row.get("ledger_id")
        if lid is None:
            need(not a,"RECOVERY_LEDGER_BINDING")
            ledger={}
        else:
            need(_hex(lid,32) and lid not in linked and len(a)==1
                 and all(a[0].get(k)==row.get(k) for k in
                         ("ledger_id","provider","model","request_sha256")),
                 "RECOVERY_LEDGER_BINDING")
            linked.add(lid)
            ledger=ledger_rows.get(lid,{})
            need(type(ledger) is dict,"RECOVERY_LEDGER_BINDING")
            if ledger:
                need(all(ledger.get(k)==row.get(k) for k in ("provider","model")),
                     "RECOVERY_LEDGER_BINDING")
        matches=[d for d in decisions if d.get("request_sha256")==decision]
        need(len(matches)<=1,"RECOVERY_DECISION_BINDING")
        committed=bool(matches and matches[0].get("answer") is not None)
        marker=row.get("recovery")
        phase="LEGACY_UNKNOWN";capture="UNAVAILABLE";validation=None
        if marker is not None:
            need(type(marker) is dict and marker.get("schema")==1
                 and marker.get("phase") in ("PREPARED","DISPATCH_INTENT","RESPONSE_CAPTURED",
                      "ACCOUNTING_RECORDED","LEDGER_RECORDED"),"RECOVERY_PHASE")
            phase=marker["phase"];capture=marker.get("capture","UNAVAILABLE")
            validation=marker.get("validation")
            need(capture in ("UNAVAILABLE","DIGEST_ONLY","RETAINED")
                 and validation in (None,"VALIDATED","REJECTED"),"RECOVERY_CAPTURE")
            if phase in ("PREPARED","DISPATCH_INTENT"):
                need(set(marker)=={"schema","phase"} and not committed
                     and row["state"] in ("PENDING","UNKNOWN"),"RECOVERY_PHASE")
            else:
                if capture=="RETAINED":
                    check=recovery_response(marker.get("response"))
                    need(check.get("capture")=="RETAINED" and
                         all(check.get(k)==marker.get(k) for k in
                             ("response","response_sha256","response_bytes")),"RECOVERY_RESPONSE_CHANGED")
                elif capture=="DIGEST_ONLY":
                    need(_hex(marker.get("response_sha256")) and
                         _int(marker.get("response_bytes"),128*1024+1)
                         and "response" not in marker,"RECOVERY_CAPTURE")
                else:need("response" not in marker,"RECOVERY_CAPTURE")
                if phase in ("ACCOUNTING_RECORDED","LEDGER_RECORDED"):
                    need(marker.get("settlement")==row["state"],"RECOVERY_SETTLEMENT")
                if validation is not None:
                    need(phase=="LEDGER_RECORDED" and len(a)==1 and
                         a[0].get("response_validation")==validation and
                         row["state"]=="SETTLED","RECOVERY_VALIDATION")
                if committed:
                    need(phase=="LEDGER_RECORDED" and validation=="VALIDATED",
                         "RECOVERY_DECISION_BINDING")
        usage=ledger.get("usage")
        accounted=(row["state"]=="SETTLED" and ledger.get("state")=="reported"
            and type(usage) is dict and _int(row.get("actual_input"))
            and _int(row.get("actual_output"))
            and usage.get("input_tokens")==row["actual_input"]
            and usage.get("output_tokens")==row["actual_output"])
        if committed and accounted:
            action="REUSE_COMMITTED_DECISION_CANDIDATE"
        elif committed:
            action="HOLD_ACCOUNTING_REVIEW"
        elif phase=="PREPARED":
            action="REVIEW_PROVEN_PRE_DISPATCH"
        elif phase=="DISPATCH_INTENT" or phase=="LEGACY_UNKNOWN":
            action="HOLD_DELIVERY_UNKNOWN"
        elif validation=="REJECTED":
            action="HOLD_REJECTED_RESPONSE"
        elif capture=="RETAINED":
            action="REVIEW_SAVED_RESPONSE" if accounted else "REVIEW_SAVED_RESPONSE_AND_ACCOUNTING"
        else:
            action="HOLD_RESPONSE_UNAVAILABLE"
        items.append(dict(reservation_id=rid,decision_sha256=decision,phase=phase,
            capture=capture,validation=validation,accounting=row["state"],
            ledger_state=ledger.get("state","UNAVAILABLE"),usage_reconciled=accounted,
            decision_committed=committed,diagnosis=action))
    # Include unlinked attempts and claims, rather than silently omitting them.
    need(all(x.get("ledger_id") in linked for x in attempts),"RECOVERY_ATTEMPT_UNLINKED")
    return dict(classification="LOCAL_ONLY_DIAGNOSTIC",authority="NOT_ESTABLISHED",
        automatic_retry=False,attempt_count_matches=run.get("requests")==len(items),
        unbound_decisions=sum(d.get("request_sha256") not in seen for d in decisions),
        reservations=items)


def reconcile_saved_ledger(store,ledger,ledger_lock,*,run_id,reservation_id,quiescent):
    """Isolated RCV-01 candidate for the local accounting/ledger gap.

    Only a retained, digest-checked response with already-settled usage may
    repair its existing linked ledger row. No new request, quota adjustment,
    consent, journal mutation, provider call, or runtime restart. The caller
    must hold the exclusive project/scheduler maintenance gate throughout.
    No installed call site: historical stopped trials are not migrated.
    """
    from app.deepseek_provider import usage_summary,estimate_usd
    need(callable(quiescent) and quiescent() is True,"RECOVERY_BUSY")
    with store.lock:
        with ledger_lock:
            need(quiescent() is True,"RECOVERY_BUSY")
            state=store.read()
            run=state.get("runs",{}).get(run_id)
            need(type(run) is dict and run.get("state") in
                 ("needs_review","interrupted","stopped","budget_reached","completed"),
                 "RECOVERY_NOT_QUIESCENT")
            ledger_state,ledger_rows=ledger._rows()
            assessment=recovery_assessment(state,run,ledger_rows)
            need(assessment["attempt_count_matches"],"RECOVERY_ATTEMPT_COUNT")
            item=next((x for x in assessment["reservations"]
                       if x["reservation_id"]==reservation_id),None)
            need(item is not None,"RECOVERY_RESERVATION")
            row=state[ROOT][reservation_id];marker=row.get("recovery",{})
            need(row["state"]=="SETTLED" and item["capture"]=="RETAINED"
                 and item["phase"] in ("RESPONSE_CAPTURED","ACCOUNTING_RECORDED","LEDGER_RECORDED"),
                 "RECOVERY_SETTLEMENT_REQUIRED")
            response=marker["response"]
            usage=usage_summary(response)
            need(type(usage) is dict and usage["input_tokens"]==row.get("actual_input")
                 and usage["output_tokens"]==row.get("actual_output"),
                 "RECOVERY_USAGE_MISMATCH")
            lid=row.get("ledger_id")
            entry=ledger_rows.get(lid)
            need(type(entry) is dict and all(entry.get(k)==row.get(k)
                 for k in ("provider","model")),"RECOVERY_LEDGER_BINDING")
            cost=estimate_usd(row["model"],usage) if row["provider"]=="DeepSeek" else None
            cost=[str(x) for x in cost] if cost is not None else None
            if entry.get("state")=="reported":
                need(entry.get("usage")==usage and entry.get("cost_usd")==cost,
                     "RECOVERY_LEDGER_CONFLICT")
                return "ALREADY_RECONCILED"
            need(entry.get("state") in ("pending","unknown") and entry.get("usage") is None
                 and entry.get("cost_usd") is None and "recovery" not in entry,
                 "RECOVERY_LEDGER_CONFLICT")
            need(quiescent() is True,"RECOVERY_BUSY")
            previous=entry["state"]
            # Preserve existing request identity and date. One vault commit
            # with provenance, no cross-vault write and no double debit.
            entry.update(state="reported",usage=usage,cost_usd=cost,
                recovery=dict(schema=1,previous_state=previous,
                    reservation_id=reservation_id,response_sha256=marker["response_sha256"]))
            ledger.vault.save(ledger_state)
            _,readback=ledger._rows()
            need(readback.get(lid)==entry,"RECOVERY_LEDGER_READBACK")
            return "RECONCILED"


@strict_provider_egress()
def _execute_accounted_request(runtime,ledger,ledger_lock,*,provider,model,
                            decision_sha256,request_body,authorized,send,
                            reservations,day=None):
    """Shared durable reservation/dispatch/settlement lifecycle.
    Internal accounting marker means this lifecycle, not a hard-cap claim;
    explicit persisted policy distinguishes reported and strict requests.
    Explicit accounted transport entry points are one-shot; the installed
    host still has no proven capability or execution route.
    """
    from datetime import datetime,timezone
    runtime.check()
    day=day or datetime.now(timezone.utc).astimezone().date().isoformat()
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
        # Persist BEFORE invoking send. Crash between marker and actual
        # dispatch is intentionally ambiguous; absence of response isn't proof.
        recovery_boundary(runtime,rid,"PREPARED","DISPATCH_INTENT")
        need(current(),"UNAUTHORIZED")
        if provider in ("GPT","DeepSeek"):
            with accounted_provider_dispatch(provider,request_body,current):
                response=send(request_body)
        else:response=send(request_body)
        recovery_boundary(runtime,rid,"DISPATCH_INTENT","RESPONSE_CAPTURED",
                          **recovery_response(response))
        usage=response.get("usage") if type(response) is dict else None
        with runtime.store.lock:
            outcome=reservations.settle(rid,usage)
            sync_runtime(runtime)
        recovery_boundary(runtime,rid,"RESPONSE_CAPTURED","ACCOUNTING_RECORDED",
                          settlement=outcome)
        with ledger_lock:
            ledger.record(lid,response if type(response) is dict else {})
        recovery_boundary(runtime,rid,"ACCOUNTING_RECORDED","LEDGER_RECORDED")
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


def installed_execution_readiness(state,project):
    """Closed, read-only product status. No model calls or automatic consent.
    Do not imply a live connection from a saved control contract.
    """
    from app import hlt_v2_contract as contract
    row=state.get("projects",{}).get(project)
    root=row.get("root") if type(row) is dict else None
    confirmed=0;review=0
    if type(root) is str and root:
        for sid,intent in state.get(contract.CONTROL_INTENTS,{}).items():
            if type(intent) is not dict or intent.get("project")!=project:continue
            pin=state.get(contract.PIN_KEY,{}).get(sid)
            try:
                body=pin["body"]
                t=contract.transcript(body["hub"],body["lab"],
                    pairing_id=intent["pairing_id"],session_id=sid)
                sha=contract.digest(t)
                good=(intent.get("state")=="CONFIRMED" and intent.get("session_id")==sid
                      and intent.get("profile_sha256")==codec.PROFILE_SHA256
                      and intent.get("project_root_sha256")==contract.digest(root)
                      and body.get("role")=="HUB" and pin["sha256"]==contract.digest(body)
                      and body.get("contract")==dict(transcript=t,contract_sha256=sha,
                          state="CONFIRMED",authority="NOT_ESTABLISHED",production_execution=False)
                      and intent.get("contract_sha256")==sha
                      and sid not in state.get("hlt_project_bindings",{})
                      and sid not in state.get("hlt_sessions",{}))
            except (KeyError,TypeError,ValueError,AttributeError):
                good=False
            if good:confirmed+=1
            else:review+=1
    uncertain=any(type(r) is not dict or r.get("state")!="SETTLED"
                  for r in state.get(ROOT,{}).values())
    blockers=["PROVIDER_HARD_TOKEN_BOUND_UNPROVEN","INSTALLED_EXECUTION_GRANT_UNAVAILABLE"]
    if not confirmed:blockers.append("NO_CONFIRMED_LOCAL_CONTRACT")
    if review:blockers.append("CONTROL_STATE_NEEDS_REVIEW")
    if uncertain:blockers.append("STRICT_ACCOUNTING_NEEDS_REVIEW")
    return dict(state="BLOCKED",local_confirmed_contracts=confirmed,
                local_review_contracts=review,live_peer="NOT_CHECKED",
                budget_policy="STRICT_PRE_SEND_TOTAL",blockers=blockers,
                authority="NOT_ESTABLISHED",production_execution=False,
                external_egress="NOT_AUTHORIZED")


def unsupported_execution_capability():
    # The installed provider route is not proven. Never treat a fixture
    # adapter or successful control exchange as an execution capability.
    return False


def submit_execution(link,runtime,decisions,scheduler,*,allowed,decide,
                     capability_ready=unsupported_execution_capability,consent=None):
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
    policy=STRICT_POLICY
    if consent is not None:
        need(type(consent) is ExecutionConsent and consent.store is runtime.store
             and consent.pairing==link.pairing and consent.project==runtime.project
             and consent.active(link.now()),"EXECUTION_CONSENT_BINDING")
        cfg=consent.snapshot()
        policy=cfg["policy"]
        claim=runtime.store.read().get(EXECUTION_LAUNCHES,{}).get(journal.sid)
        need(claim==dict(consent_sha256=consent.identity,state="BOUND",run_id=runtime.id)
             and b.tokens==cfg["tokens"] and b.seconds==cfg["deadline"]-cfg["issued"]
             and b.tools==cfg["max_ticks"] and d["deadline"]==cfg["deadline"]
             and d["max_decisions"]==cfg["max_decisions"],"EXECUTION_CONSENT_LIMITS")
    need(runtime.data.get("provider_budget_policy",STRICT_POLICY)==policy,
         "EXECUTION_BUDGET_POLICY_CHANGED")
    root=str(validate_root(link.root))
    from app import hlt_v2_contract as contract
    def bind_memory():
        journal.check_pin()
        state=runtime.store.read()
        pin=contract.read_pin(runtime.store,link.pairing.key,"HUB",
                              link.pairing.pairing_id,journal.sid)
        binding=dict(journal=dict(journal.binding),pin_sha256=pin["sha256"],
                     project_root_sha256=contract.digest(state["projects"][runtime.project]["root"]))
        need(runtime.data.get("hlt_v2_memory_binding",binding)==binding,
             "MEMORY_V2_BINDING")
        runtime.data["hlt_v2_memory_binding"]=binding
        runtime.save()
    def guard(*,settled_response=False):
        # A settled response may reach the token threshold exactly. Preserve
        # its validated decision locally before checking for any next action.
        # Never relax cancellation, time, contract or consent checks.
        if settled_response:runtime.check_authority()
        else:runtime.check()
        need(allowed() is True and link.current() and capability_ready() is True
             and not journal.snapshot()["stop_latched"]
             and (consent is None or consent.active(link.now())),"EXECUTION_AUTHORITY")
        decisions.clock(link.now())
    def last():
        ticks=journal.snapshot()["ticks"]
        return ticks[-1]["result"] if ticks else None
    def bounded_decide(q,rt):
        guard()
        before=rt.data["requests"]
        payload=decide(q,rt)
        need(rt.data["requests"]==before+1
             and rt.data.get("provider_accounting")==ACCOUNTING_MODE
             and rt.data.get("provider_budget_policy",STRICT_POLICY)==policy,
             "STRICT_PROVIDER_ACCOUNTING")
        state=rt.store.read()
        rid=rt.data.get("strict_reservation_id")
        row=state.get(ROOT,{}).get(rid)
        need(type(row) is dict and row.get("state")=="SETTLED"
             and row.get("run_id")==rt.id and row.get("decision_sha256")==q["request_sha256"]
             and row.get("budget_policy",STRICT_POLICY)==policy,
             "STRICT_PROVIDER_RECEIPT")
        if consent is not None:
            need(consent.egress(row["provider"],row["model"],q,link.now()),
                 "EXECUTION_PROVIDER_ROLE")
            attempts=state["runs"][rt.id].get("hlt_provider_attempts",[])
            need(bool(attempts) and attempts[-1].get("reservation_id")==rid
                 and attempts[-1].get("response_validation")=="VALIDATED",
                 "EXECUTION_PROVIDER_VALIDATION")
        guard(settled_response=True)
        return payload
    def work():
        out=[None]
        try:
            with project_lock(root):
                guard()
                bind_memory()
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
                        if policy==REPORTED_POLICY:
                            settled=rt.store.read()[ROOT][rt.data["strict_reservation_id"]]
                            need(settled.get("threshold_reached") is False,
                                 "REPORTED_USAGE_THRESHOLD_REACHED")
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
                    try:
                        runtime.data["hlt_memory_capture"]=capture_terminal_memory(runtime.store,runtime.project,runtime.id)
                    except Exception:
                        runtime.data["hlt_memory_capture"]=dict(status="NEEDS_REVIEW",count=0,external_egress="NOT_AUTHORIZED")
                    runtime.save()
        except Exception:
            if runtime.data["state"]=="queued":runtime.state("needs_review")
            raise
        finally:
            try:
                if consent is not None:
                    # Separate stop authority; local consent is revoked before
                    # reconnecting solely to send the authenticated stop.
                    stop_consented_peer(consent,control_transport=link.control.transport,
                        data_transport=link.data_transport,now=link.now)
            finally:link.close()
    with scheduler.lock:
        need(not scheduler.updating and (consent is None or not scheduler.jobs) and not any(
            item[0].project==runtime.project for item in scheduler.jobs.values()),
            "EXECUTION_PROJECT_BUSY")
        guard()
        scheduler.submit(runtime,work,root)
    return runtime.id


def _saved_journals(state,run):
    """Historical evidence only. Validate saved bindings and content digests.
    The encrypted Store is trusted local storage; this does not establish
    a fresh peer proof or independently authenticate an old network packet.
    No pairing key duplication, network, or execution authority.
    """
    from types import SimpleNamespace
    from app import hlt_v2_client as client, hlt_v2_contract as contract
    rid=run["id"];project=run["project"];cid=run["conversation"]
    need(type(cid) is str and cid.startswith("hlt-v2:"),"MEMORY_V2_SCOPE")
    sid=cid[7:]
    binding=run.get("hlt_v2_memory_binding")
    need(type(binding) is dict and set(binding)=={"journal","pin_sha256","project_root_sha256"},
         "MEMORY_V2_BINDING")
    jb=binding["journal"]
    need(type(jb) is dict and jb.get("session_id")==sid and jb.get("project")==project
         and jb.get("profile_sha256")==codec.PROFILE_SHA256
         and state.get("runs",{}).get(rid)==run,"MEMORY_V2_BINDING")
    pin=state.get(contract.PIN_KEY,{}).get(sid)
    intent=state.get(contract.CONTROL_INTENTS,{}).get(sid)
    need(type(pin) is dict and type(pin.get("body")) is dict
         and pin.get("sha256")==binding["pin_sha256"]==contract.digest(pin["body"]),
         "MEMORY_V2_PIN")
    t=contract.transcript(pin["body"]["hub"],pin["body"]["lab"],
                          pairing_id=jb["pairing_id"],session_id=sid)
    need(pin["body"].get("role")=="HUB"
         and pin["body"].get("contract")==dict(transcript=t,contract_sha256=contract.digest(t),
                  state="CONFIRMED",authority="NOT_ESTABLISHED",production_execution=False)
         and jb["contract_sha256"]==contract.digest(t)
         and type(intent) is dict and intent.get("state")=="CONFIRMED"
         and intent.get("contract_sha256")==jb["contract_sha256"]
         and intent.get("pairing_id")==jb["pairing_id"] and intent.get("session_id")==sid
         and intent.get("project")==project and intent.get("profile_sha256")==codec.PROFILE_SHA256
         and intent.get("project_root_sha256")==binding["project_root_sha256"]
         and contract.digest(state["projects"][project]["root"])==binding["project_root_sha256"],
         "MEMORY_V2_CONTRACT")
    snapshot=SimpleNamespace(read=lambda:state)
    # Invoke only existing read-only persisted-row validators; never create
    # a live Journal or install a fake current connection proof.
    j=object.__new__(client.Journal)
    j.store=snapshot;j.sid=sid;j.binding=jb
    d=object.__new__(DecisionJournal)
    d.j=j;d.rt=SimpleNamespace(store=snapshot,project=project,id=rid)
    d.binding=dict(jb,run_id=rid)
    ticks=j._row(state)["ticks"];decisions=d._row(state)["decisions"]
    return ticks,decisions


def common_prefix_proof(*,pairing_id,session_id,contract_sha256,entries):
    """RCV-01 shared digest, identical to the independent Lab proposal.
    Not a signature, current authorization, or continuation manifest.
    """
    need(_hex(pairing_id,32) and _hex(session_id,32) and _hex(contract_sha256),
         "RCV_COMMON_IDENTITY")
    need(type(entries) is list and len(entries)<=40,"RCV_COMMON_ENTRIES")
    for i,row in enumerate(entries,1):
        need(type(row) is dict and set(row)=={"seq","request_sha256","result_sha256"}
             and type(row["seq"]) is int and row["seq"]==i
             and _hex(row["request_sha256"]) and _hex(row["result_sha256"]),
             "RCV_COMMON_ENTRY")
    payload=dict(schema=1,profile_sha256=codec.PROFILE_SHA256,pairing_id=pairing_id,
        session_id=session_id,contract_sha256=contract_sha256,entries=entries)
    digest=hashlib.sha256(b"RCV01-COMMITTED-PREFIX-V1\x00"+codec.canonical(payload)).hexdigest()
    return dict(schema=1,committed=len(entries),common_prefix_sha256=digest)


def saved_common_prefix(state,run):
    """Independent Hub proof from fully checked historical journal, no I/O."""
    ticks,_=_saved_journals(state,run)
    need(all(t["result"] is not None for t in ticks),"RCV_PENDING_MUTATION")
    jb=run["hlt_v2_memory_binding"]["journal"]
    return common_prefix_proof(pairing_id=jb["pairing_id"],session_id=jb["session_id"],
        contract_sha256=jb["contract_sha256"],entries=[
            {k:t[k] for k in ("seq","request_sha256","result_sha256")} for t in ticks])


def compare_common_prefix(local,peer):
    """Exact complete-prefix match only. Caller must independently authenticate
    peer evidence and verify identity/closure; equality alone grants nothing.
    """
    for proof in (local,peer):
        need(type(proof) is dict and set(proof)=={"schema","committed","common_prefix_sha256"}
             and type(proof["schema"]) is int and proof["schema"]==1
             and type(proof["committed"]) is int and 0<=proof["committed"]<=40
             and _hex(proof["common_prefix_sha256"]),"RCV_COMMON_PROOF")
    return dict(state="MATCH" if local==peer else "HOLD_REVIEW",
        authority="NOT_ESTABLISHED",automatic_retry=False)


def memory_projection(state,run):
    ticks,decisions=_saved_journals(state,run)
    return old.project_saved_hlt(ticks,decisions,communication_profile=codec.PROFILE_SHA256)


def verify_analysis(state,run_id,request,claims):
    run=state.get("runs",{}).get(run_id)
    need(type(run) is dict and run.get("id")==run_id and request["stage"]=="ANALYSIS",
         "MEMORY_V2_SCOPE")
    return old.compare_hlt_analysis_claims(run,request,claims,memory_projection(state,run))


def reconstruct_saved_decision(state,run,ledger_rows,decision_sha256):
    """Local-only candidate reconstruction from verified historical evidence.

    Does not commit a decision, change accounting, restart a run, renew
    consent, or send a request. The caller must independently verify peer
    closure and obtain new authority before using this in a child session.
    """
    from app.siwc_protocol import text_request
    from app.siwc_transport import answer_text as gpt_text
    from app.deepseek_provider import request_body,answer_text as ds_text,usage_summary
    ticks,decisions=_saved_journals(state,run)
    need(_hex(decision_sha256),"RCV_DECISION_IDENTITY")
    need(all(t["result"] is not None for t in ticks),"RCV_PENDING_MUTATION")
    assessment=recovery_assessment(state,run,ledger_rows,decisions)
    need(assessment["attempt_count_matches"] and assessment["unbound_decisions"]==0,
         "RCV_ACCOUNTING_LINEAGE")
    matches=[x for x in assessment["reservations"] if x["decision_sha256"]==decision_sha256]
    need(len(matches)==1,"RCV_DECISION_IDENTITY")
    item=matches[0]
    need(item["capture"]=="RETAINED" and item["usage_reconciled"]
         and item["validation"]!="REJECTED","RCV_RESPONSE_NOT_REUSABLE")
    row=state[ROOT][item["reservation_id"]]
    marker=row["recovery"]
    response=marker["response"]
    need(usage_summary(response)==ledger_rows[row["ledger_id"]]["usage"],
         "RCV_USAGE_MISMATCH")
    requests=[t["result"]["request"] for t in ticks if t["result"]["state"]=="NEED_DECISION"
              and t["result"]["request"]["request_sha256"]==decision_sha256]
    claims=[d for d in decisions if d["request_sha256"]==decision_sha256]
    need(len(requests)==len(claims)==1,"RCV_DECISION_CONTEXT")
    q=requests[0];claim=claims[0]
    identity={k:q[k] for k in ("cycle","stage","request_sha256")}
    need(all(claim[k]==v for k,v in identity.items()),"RCV_DECISION_CONTEXT")
    # Reconstruct the exact original request bytes using the reviewed
    # builders. Historical catalog stub validates only the saved model,
    # never proves its current availability or grants dispatch authority.
    jb=run["hlt_v2_memory_binding"]["journal"];sid=jb["session_id"]
    consent=state.get(EXECUTION_CONSENTS,{}).get(sid)
    launch=state.get(EXECUTION_LAUNCHES,{}).get(sid)
    need(type(consent) is dict and consent.get("policy")==REPORTED_POLICY
         and type(launch) is dict and launch.get("run_id")==run["id"]
         and launch.get("consent_sha256")==ExecutionConsent._static(consent),
         "RCV_CONSENT_LINEAGE")
    role=consent.get("roles",{}).get(q["stage"])
    need(role==dict(provider=row["provider"],model=row["model"]),"RCV_PROVIDER_ROLE")
    template=old.trading_lab_template(q);typed=q["stage"]=="ANALYSIS"
    prompt=prepare_prompt(q,template,typed_analysis=typed)
    if row["provider"]=="GPT":
        body=text_request(row["model"],[dict(role="user",content=prompt)],
                          [dict(slug=row["model"])])
        extract=gpt_text
    elif row["provider"]=="DeepSeek":
        body=request_body([],prompt,row["model"],effort="none",max_output=4096,stream=True)
        extract=ds_text
    else:raise BudgetError("RCV_PROVIDER_ROLE")
    need(hashlib.sha256(json.dumps(body,ensure_ascii=False).encode("utf-8")).hexdigest()
         ==row["request_sha256"],"RCV_REQUEST_BYTES_CHANGED")
    need(response.get("status")=="completed" and type(response.get("output")) is list
         and all(type(x) is dict and x.get("type") in ("message","reasoning")
                 for x in response["output"]),"RCV_RESPONSE_INCOMPLETE")
    raw=extract(response)
    parsed=parse_model_output(raw)
    review=verify_analysis(state,run["id"],q,parsed.get("numeric_claims")) if typed else None
    payload=assemble_payload(parsed,template,q,typed_analysis=typed,
                             receipt_verifier=lambda *_:review)
    answer=dict(identity,payload=payload)
    old.decision(answer)
    need(len(codec.canonical(payload))<=codec.PAYLOAD_BYTES,"DECISION_CAPACITY")
    digest=codec.journal_result_digest(answer)
    if claim["answer"] is not None:
        need(claim["answer"]==answer and claim["answer_sha256"]==digest,
             "RCV_SAVED_DECISION_CHANGED")
    return dict(classification="LOCAL_ONLY_RECONSTRUCTED_CANDIDATE",
        authority="NOT_ESTABLISHED",automatic_retry=False,
        reservation_id=item["reservation_id"],response_sha256=marker["response_sha256"],
        answer=answer,answer_sha256=digest,already_committed=claim["answer"] is not None)



def saved_provider_checkpoint(state,run,ledger_rows):
    """Conservative local evidence only; never a child grant or wire schema.

    Require every historical provider attempt to have an independently
    reconstructed decision and exact settled accounting. A pending decision
    can be examined separately; this aggregate refuses unresolved effects.
    """
    ticks,decisions=_saved_journals(state,run)
    need(all(t["result"] is not None for t in ticks),"RCV_PENDING_MUTATION")
    assessment=recovery_assessment(state,run,ledger_rows,decisions)
    items=assessment["reservations"]
    need(assessment["attempt_count_matches"] and assessment["unbound_decisions"]==0
         and len(items)==len(decisions),"RCV_ACCOUNTING_LINEAGE")
    need(all(x["usage_reconciled"] and x["decision_committed"]
             and x["validation"]=="VALIDATED" for x in items),
         "RCV_PROVIDER_CHECKPOINT_HOLD")
    by_decision={x["decision_sha256"]:x for x in items}
    ordered=[];total_input=0;total_output=0
    for claim in decisions:
        candidate=reconstruct_saved_decision(state,run,ledger_rows,claim["request_sha256"])
        item=by_decision[claim["request_sha256"]]
        row=state[ROOT][item["reservation_id"]]
        total_input+=row["actual_input"];total_output+=row["actual_output"]
        ordered.append(dict(reservation_id=item["reservation_id"],
            decision_sha256=claim["request_sha256"],
            answer_sha256=candidate["answer_sha256"],
            provider_request_sha256=row["request_sha256"],
            response_sha256=candidate["response_sha256"],
            ledger_id=row["ledger_id"],input_tokens=row["actual_input"],
            output_tokens=row["actual_output"]))
    need(_int(run.get("requests")) and run["requests"]==len(ordered)
         and _int(run.get("input_tokens")) and run["input_tokens"]==total_input
         and _int(run.get("output_tokens")) and run["output_tokens"]==total_output
         and _int(run.get("usage_missing")) and run["usage_missing"]==0,
         "RCV_PROVIDER_TOTAL_MISMATCH")
    evidence=dict(run_id=run["id"],prefix=saved_common_prefix(state,run),
        attempts=ordered,input_tokens=total_input,output_tokens=total_output)
    return dict(classification="LOCAL_ONLY_PROVIDER_CHECKPOINT",
        authority="NOT_ESTABLISHED",automatic_retry=False,requests=len(ordered),
        input_tokens=total_input,output_tokens=total_output,
        evidence_sha256=hashlib.sha256(b"RCV01-LOCAL-PROVIDER-EVIDENCE-V1\x00"+
            codec.canonical(evidence)).hexdigest())


def validate_decision_response(request,runtime,response):
    """Persist the outcome of every settled response validation, including
    malformed or oversized text. No repair, truncation, retry or Lab egress.
    Raw text is retained only when it fits the existing UTF-8 evidence bound.
    """
    raw=response.get("text") if type(response) is dict else None
    raw_bytes=None
    if type(raw) is str:
        try:raw_bytes=raw.encode("utf-8")
        except UnicodeError:pass
    retained=raw_bytes is not None and len(raw_bytes)<=codec.FRAME_BYTES
    typed=request["stage"]=="ANALYSIS"
    review=None;valid=False;failure="MODEL_FORMAT"
    def record(state):
        run=state["runs"][runtime.id]
        attempts=run.get("hlt_provider_attempts",[])
        rid=run.get("strict_reservation_id")
        need(bool(attempts) and attempts[-1].get("reservation_id")==rid
             and attempts[-1].get("request_sha256")==state[ROOT][rid]["request_sha256"]
             and state[ROOT][rid]["state"]=="SETTLED"
             and state[ROOT][rid]["decision_sha256"]==request["request_sha256"]
             and attempts[-1]["response_validation"]=="PENDING","DECISION_ATTEMPT_BINDING")
        marker=state[ROOT][rid].get("recovery")
        if marker is not None:
            need(marker.get("phase")=="LEDGER_RECORDED","RECOVERY_PHASE")
            marker["validation"]="VALIDATED" if valid else "REJECTED"
        attempts[-1].update(cycle=request["cycle"],stage=request["stage"],
            decision_request_sha256=request["request_sha256"],
            provider_response=raw if retained else None,
            provider_response_sha256=hashlib.sha256(raw_bytes).hexdigest() if raw_bytes is not None else None,
            provider_response_bytes=len(raw_bytes) if raw_bytes is not None else None,
            response_text_retained=retained,numeric_review=review,
            validation_error=None if valid else failure,
            response_validation="VALIDATED" if valid else "REJECTED")
    try:
        parsed=parse_model_output(raw)
        if typed:
            failure="TYPED_EVIDENCE"
            need("numeric_claims" in parsed,"TYPED_CLAIMS_NOT_CHECKED")
            review=verify_analysis(runtime.store.read(),runtime.id,request,parsed["numeric_claims"])
        failure="PAYLOAD_VALIDATION"
        template=old.trading_lab_template(request)
        payload=assemble_payload(parsed,template,request,typed_analysis=typed,
                                 receipt_verifier=lambda *_:review)
        valid=True
        return payload
    finally:
        with runtime.store.lock:
            runtime.store.change(record)
            sync_runtime(runtime)


class ReportedProviderDecision:
    """Fixed HLT text-only adapter. Host still must establish capability and
    explicit finite consent; construction alone does not enable execution.
    The legacy provider adapter and strict default remain unchanged.
    """
    def __init__(self,consent,ledger,ledger_lock,*,catalog,session_for,deepseek_client,now):
        self.consent=consent;self.ledger=ledger;self.lock=ledger_lock
        self.catalog=list(catalog);self.session_for=session_for
        self.deepseek_client=deepseek_client;self.now=now

    def __call__(self,request,runtime):
        from app.siwc_protocol import text_request
        from app.siwc_desktop_core import account_key
        from app.siwc_transport import infer_accounted_once,answer_text as gpt_text
        from app.deepseek_provider import request_body,answer_text as ds_text
        c=self.consent
        need(type(c) is ExecutionConsent and c.policy==REPORTED_POLICY
             and c.active(self.now()) and c.store is runtime.store
             and c.project==runtime.project
             and runtime.data.get("provider_budget_policy")==REPORTED_POLICY,
             "EXECUTION_AUTHORITY")
        cfg=c.snapshot()
        claim=runtime.store.read().get(EXECUTION_LAUNCHES,{}).get(c.pairing.session_id)
        need(claim==dict(consent_sha256=c.identity,state="BOUND",run_id=runtime.id),
             "EXECUTION_CONSENT_BINDING")
        old.validate_tick(dict(state="NEED_DECISION",request=request,
                               completed_cycles=request["cycle"]-1))
        role=cfg["roles"][request["stage"]];name=role["provider"];model=role["model"]
        def authorized():
            return not runtime.control.stop.is_set() and c.egress(name,model,request,self.now())
        runtime.check()
        need(authorized(),"EXECUTION_AUTHORITY")
        template=old.trading_lab_template(request)
        typed=request["stage"]=="ANALYSIS"
        if typed:
            expected=[dict(field=k,value=v,unit=old.HLT_MEASUREMENT_UNITS[k])
                      for k,v in template["observed"].items()]
            check=verify_analysis(runtime.store.read(),runtime.id,request,expected)
            need(check["status"]=="ALL_TYPED_VALUES_MATCH","TYPED_EVIDENCE")
        prompt=prepare_prompt(request,template,typed_analysis=typed)
        if name=="GPT":
            session=self.session_for()
            need(account_key(session)==cfg["provider_identity"][name],"EXECUTION_PROVIDER_IDENTITY")
            body=text_request(model,[dict(role="user",content=prompt)],self.catalog)
            send=lambda raw:infer_accounted_once(session,raw,stopped=lambda:not authorized())
            extract=gpt_text
        else:
            ds=self.deepseek_client
            need(ds is not None and ds.account_identity()==cfg["provider_identity"][name],
                 "EXECUTION_PROVIDER_IDENTITY")
            body=request_body([],prompt,model,effort="none",max_output=4096,stream=True)
            send=lambda raw:ds.accounted_response(raw,stopped=lambda:not authorized())
            extract=ds_text
        response=execute_reported_request(runtime,self.ledger,self.lock,
            provider=name,model=model,decision_sha256=request["request_sha256"],
            request_body=json.dumps(body,ensure_ascii=False).encode("utf-8"),
            authorized=authorized,send=send,approved_policy=REPORTED_POLICY,
            capability_ready=c.capability_ready)
        raw=None
        try:
            if (response.get("status")=="completed" and type(response.get("output")) is list
                    and all(type(x) is dict and x.get("type") in ("message","reasoning")
                            for x in response["output"])):
                raw=extract(response)
        except Exception:
            # Usage is already settled; persist invalid text without retry.
            raw=None
        return validate_decision_response(request,runtime,{"text":raw})


def knowledge_facts(state,project,run_id):
    run=state.get("runs",{}).get(run_id)
    need(type(run) is dict and run.get("project")==project,"MEMORY_V2_SCOPE")
    view=memory_projection(state,run)
    facts={}
    for receipt in view["measurements"]["results"]:
        need(set(receipt["observed"])==set(old.HLT_MEASUREMENT_UNITS),"MEMORY_V2_FIELDS")
        for field,value in receipt["observed"].items():
            fact=dict(source="HLT_FIXED_SYNTHETIC_RECEIPT",run_id=run_id,
                result_sha256=receipt["result_sha256"],field=field,value=value,
                unit=old.HLT_MEASUREMENT_UNITS[field])
            facts[(receipt["result_sha256"],field)]=fact
    return list(facts.values())


def capture_terminal_memory(store,project,run_id):
    """One atomic local capture with both typed reviews and exact answers."""
    from app.foundation_store import LocalKnowledge
    def source(state,p):
        run=state["runs"][run_id];terminal=run.get("hlt_terminal",{})
        need(run["project"]==p and run["state"] in ("stopped","completed")
             and run["phase"]=="checkpoint" and terminal.get("state") in ("STOPPED","COMPLETE")
             and terminal.get("completed_cycles")==2
             and terminal.get("reason") in ("EVALUATOR_STOP","FINITE_CYCLE_BUDGET"),
             "MEMORY_V2_NOT_TERMINAL")
        ticks,decisions=_saved_journals(state,run)
        need(bool(ticks) and type(ticks[-1]["result"]) is dict
             and all(ticks[-1]["result"].get(k)==v for k,v in terminal.items()),
             "MEMORY_V2_TERMINAL_RECEIPT")
        attempts=[a for a in run.get("hlt_provider_attempts",[]) if a.get("stage")=="ANALYSIS"]
        need(len(attempts)==2,"MEMORY_V2_ANALYSIS_ATTEMPTS")
        for a,cycle in zip(attempts,(1,2)):
            matches=[t["result"]["request"] for t in ticks
                     if (t["result"] or {}).get("request",{}).get("request_sha256")==a["decision_request_sha256"]
                     and t["result"]["request"]["stage"]=="ANALYSIS"
                     and t["result"]["request"]["cycle"]==cycle]
            need(len(matches)==1 and a["cycle"]==cycle and a["response_validation"]=="VALIDATED",
                 "MEMORY_V2_ANALYSIS_CONTEXT")
            q=matches[0];raw=a["provider_response"]
            need(hashlib.sha256(raw.encode("utf-8")).hexdigest()==a["provider_response_sha256"],
                 "MEMORY_V2_RESPONSE")
            model=parse_model_output(raw)
            checked=verify_analysis(state,run_id,q,model["numeric_claims"])
            need(checked==a["numeric_review"] and checked["status"]=="ALL_TYPED_VALUES_MATCH",
                 "MEMORY_V2_REVIEW")
            payload=assemble_payload(model,old.trading_lab_template(q),q,typed_analysis=True,
                                      receipt_verifier=lambda *_:checked)
            saved=[d["answer"] for d in decisions if d["cycle"]==cycle and d["stage"]=="ANALYSIS"
                   and d["request_sha256"]==q["request_sha256"]]
            reservation=state[ROOT][a["reservation_id"]]
            need(len(saved)==1 and saved[0] is not None and saved[0]["payload"]==payload
                 and reservation["state"]=="SETTLED" and reservation["run_id"]==run_id
                 and reservation["decision_sha256"]==q["request_sha256"]
                 and reservation["request_sha256"]==a["request_sha256"]
                 and reservation["ledger_id"]==a["ledger_id"],"MEMORY_V2_SAVED_DECISION")
        facts=knowledge_facts(state,p,run_id)
        need(len(facts)==7,"MEMORY_V2_FACTS")
        return facts
    ids=LocalKnowledge(store,project).capture(source)
    return dict(status="CAPTURED",count=len(ids),knowledge_ids=ids,
                external_egress="NOT_AUTHORIZED",authority="NOT_ESTABLISHED")


# Separate durable consent for the new communication profile. Existing v1
# grants and control-only intents are never treated as execution consent.
EXECUTION_CONSENTS="hlt_v2_execution_consents"


class ExecutionConsent:
    """Finite local authorization candidate, independent of peer authority.
    A trusted installed host must establish provider capability first.
    No automatic renewal, fallback, peer grant, Runtime or API call.
    The pairing key remains in its protected pairing record.
    """
    def __init__(self,store,pairing,project,*,current_identity,capability_ready=unsupported_execution_capability,
                 policy=STRICT_POLICY,reported_capability_ready=unsupported_execution_capability):
        need(policy in (STRICT_POLICY,REPORTED_POLICY),"EXECUTION_BUDGET_POLICY")
        self.store=store;self.pairing=pairing;self.project=project
        self.policy=policy
        self.current_identity=current_identity
        self.capability_ready=capability_ready if policy==STRICT_POLICY else reported_capability_ready
        self.identity=self._static(self.snapshot())

    @staticmethod
    def _static(row):
        from app import hlt_v2_contract as contract
        return contract.digest({k:v for k,v in row.items() if k!="revoked"})

    @staticmethod
    def _roles(roles,identity,catalog=None):
        from app.deepseek_provider import MODELS
        need(old.keys(roles,old.STAGES),"EXECUTION_ROLES")
        for role in roles.values():
            need(old.keys(role,("provider","model")) and role["provider"] in ("GPT","DeepSeek")
                 and type(role["model"]) is str and 0<len(role["model"])<=128
                 and (role["provider"]!="DeepSeek" or role["model"] in MODELS),"EXECUTION_ROLES")
        need(type(identity) is dict and set(identity)=={v["provider"] for v in roles.values()}
             and all(_hex(v) for v in identity.values()),"EXECUTION_PROVIDER_IDENTITY")
        if catalog is not None:
            need(type(catalog) is list and all(type(x) is dict for x in catalog)
                 and all(any(x.get("slug")==v["model"] for x in catalog)
                         for v in roles.values() if v["provider"]=="GPT"),"EXECUTION_CATALOG")

    @staticmethod
    def _binding(state,pairing,project):
        from app import hlt_v2_contract as contract
        from types import SimpleNamespace
        sid=pairing.session_id
        root=state.get("projects",{}).get(project,{}).get("root")
        intent=state.get(contract.CONTROL_INTENTS,{}).get(sid)
        need(type(root) is str and bool(root) and type(intent) is dict
             and intent.get("state")=="CONFIRMED" and intent.get("project")==project
             and intent.get("project_root_sha256")==contract.digest(root)
             and intent.get("pairing_id")==pairing.pairing_id and intent.get("session_id")==sid
             and intent.get("profile_sha256")==codec.PROFILE_SHA256
             and sid not in state.get("hlt_project_bindings",{})
             and sid not in state.get("hlt_sessions",{}),"EXECUTION_CONTRACT")
        pin=contract.read_pin(SimpleNamespace(read=lambda:state),pairing.key,"HUB",pairing.pairing_id,sid)
        sha=pin["body"]["contract"]["contract_sha256"]
        need(sha==intent.get("contract_sha256"),"EXECUTION_CONTRACT")
        return dict(project=project,project_root_sha256=contract.digest(root),
                    profile_sha256=codec.PROFILE_SHA256,contract_sha256=sha,
                    pairing_id=pairing.pairing_id,session_id=sid,port=pairing.port,app=pairing.app)

    @classmethod
    def provision(cls,store,pairing,project,*,issued,deadline,roles,provider_identity,catalog,
                  current_identity,approved,policy=STRICT_POLICY,max_ticks=40,max_decisions=10,
                  tokens=30000,capability_ready=unsupported_execution_capability,
                  reported_capability_ready=unsupported_execution_capability):
        from copy import deepcopy
        need(approved is True,"EXECUTION_CONSENT")
        need(policy in (STRICT_POLICY,REPORTED_POLICY),"EXECUTION_BUDGET_POLICY")
        ready=capability_ready if policy==STRICT_POLICY else reported_capability_ready
        need(ready() is True,"UNSUPPORTED_CAPABILITY:PROVIDER_ROUTE")
        need(old.integer(issued,1,2**63-1) and old.integer(deadline,issued+1,issued+1800)
             and old.integer(max_ticks,1,40) and old.integer(max_decisions,1,10)
             and old.integer(tokens,1,30000),"EXECUTION_LIMITS")
        cls._roles(roles,provider_identity,catalog)
        need(current_identity()==provider_identity,"EXECUTION_PROVIDER_IDENTITY")
        def tx(state):
            need(ready() is True and current_identity()==provider_identity,
                 "EXECUTION_SETUP_CHANGED")
            binding=cls._binding(state,pairing,project)
            sid=pairing.session_id
            rows=state.setdefault(EXECUTION_CONSENTS,{})
            need(sid not in rows and sid not in state.get("hlt_v2_sessions",{})
                 and len(rows)<16,"EXECUTION_CONSENT_EXISTS")
            need(not any(x["project"]==project and not x["revoked"] and issued<x["deadline"]
                         for x in rows.values()),"EXECUTION_PROJECT_BUSY")
            rows[sid]=dict(schema=1,**binding,policy=policy,issued=issued,deadline=deadline,
                max_ticks=max_ticks,max_decisions=max_decisions,tokens=tokens,
                roles=deepcopy(roles),provider_identity=dict(provider_identity),revoked=False)
        store.change(tx)
        return cls(store,pairing,project,current_identity=current_identity,capability_ready=capability_ready,
                   policy=policy,reported_capability_ready=reported_capability_ready)

    def snapshot(self):
        state=self.store.read()
        row=state.get(EXECUTION_CONSENTS,{}).get(self.pairing.session_id)
        binding=self._binding(state,self.pairing,self.project)
        need(old.keys(row,tuple(binding)+("schema","policy","issued","deadline","max_ticks",
                    "max_decisions","tokens","roles","provider_identity","revoked"))
             and type(row["schema"]) is int and row["schema"]==1
             and all(row[k]==v for k,v in binding.items()) and row["policy"]==self.policy
             and old.integer(row["issued"],1,2**63-1)
             and old.integer(row["deadline"],row["issued"]+1,row["issued"]+1800)
             and old.integer(row["max_ticks"],1,40) and old.integer(row["max_decisions"],1,10)
             and old.integer(row["tokens"],1,30000) and type(row["revoked"]) is bool,
             "EXECUTION_CONSENT_CHANGED")
        self._roles(row["roles"],row["provider_identity"])
        need(not hasattr(self,"identity") or self._static(row)==self.identity,"EXECUTION_CONSENT_CHANGED")
        return row

    def active(self,now):
        try:
            row=self.snapshot()
            return (type(now) is int and row["issued"]<=now<row["deadline"] and not row["revoked"]
                    and self.capability_ready() is True and self.current_identity()==row["provider_identity"])
        except Exception:return False

    def egress(self,provider,model,request,now):
        if not self.active(now):return False
        role=self.snapshot()["roles"].get(request.get("stage"))
        if role!={"provider":provider,"model":model}:return False
        old.trading_lab_template(request)
        return True

    def revoke(self):
        # Local stop is possible even after the project or pin changes.
        def tx(state):
            row=state[EXECUTION_CONSENTS][self.pairing.session_id]
            need(row["project"]==self.project and self._static(row)==self.identity,
                 "EXECUTION_CONSENT_CHANGED")
            row["revoked"]=True
        self.store.change(tx)


EXECUTION_LAUNCHES="hlt_v2_execution_launches"


def prepare_consented_execution(consent,scheduler,control,*,allowed,
                                control_transport=None,data_transport=None,now=None,notify=lambda *_:None):
    """Trusted host startup/reopen adapter. Claim before creating any Runtime.
    A partial initial launch is review-only; no reset/replacement/retry.
    The installed host still has no proven provider capability.
    """
    import time
    from app import hlt_v2_client as client
    from app.foundation_runtime import Runtime,Budget
    now=now or (lambda:int(time.time()))
    need(type(consent) is ExecutionConsent and consent.active(now()) and allowed() is True,
         "EXECUTION_AUTHORITY")
    cfg=consent.snapshot()
    store=consent.store;sid=consent.pairing.session_id
    def current():
        return allowed() is True and not control.stop.is_set() and consent.active(now())
    with scheduler.lock:
        need(not scheduler.updating and not scheduler.jobs,"EXECUTION_HOST_BUSY")
        def claim(state):
            need(current(),"EXECUTION_AUTHORITY")
            rows=state.setdefault(EXECUTION_LAUNCHES,{})
            row=rows.get(sid)
            if row is not None:
                need(old.keys(row,("consent_sha256","state","run_id"))
                     and row["consent_sha256"]==consent.identity and row["state"]=="BOUND"
                     and _hex(row["run_id"],32),"EXECUTION_LAUNCH_NEEDS_REVIEW")
                saved=state.get("runs",{}).get(row["run_id"])
                need(type(saved) is dict and saved.get("conversation")=="hlt-v2:"+sid
                     and saved.get("project")==consent.project and saved.get("state") in
                     ("stopped","paused","interrupted") and saved.get("phase")=="checkpoint"
                     and not saved.get("hlt_terminal"),"EXECUTION_CHECKPOINT")
                return row["run_id"]
            need(sid not in state.get(client.NAMESPACE,{})
                 and sid not in state.get(DecisionJournal.namespace,{})
                 and not any(r.get("conversation")=="hlt-v2:"+sid
                             for r in state.get("runs",{}).values()),"EXECUTION_LAUNCH_NEEDS_REVIEW")
            rows[sid]=dict(consent_sha256=consent.identity,state="PENDING",run_id=None)
            return None
        rid=store.change(claim)
    link=None
    try:
        link=client.ExecutionLink(store,consent.pairing,consent.project,
            approved=True,authorized=current,max_ticks=cfg["max_ticks"],
            control_transport=control_transport or client.control_post,
            data_transport=data_transport or client.loopback_post,now=now)
        need(current() and cfg["deadline"]<=link.peer_expires,"EXECUTION_PEER_DEADLINE")
        budget=Budget(turns=cfg["max_ticks"],tools=cfg["max_ticks"],requests=cfg["max_decisions"]+1,
                      tokens=cfg["tokens"],seconds=cfg["deadline"]-cfg["issued"],interval=0,early_done=False)
        rt=Runtime(store,"hlt-v2:"+sid,consent.project,budget,control,notify,run_id=rid)
        if rid is None and cfg["policy"]==REPORTED_POLICY:
            rt.data["provider_budget_policy"]=REPORTED_POLICY
            rt.save()
        need(rt.data.get("provider_budget_policy",STRICT_POLICY)==cfg["policy"],
             "EXECUTION_BUDGET_POLICY_CHANGED")
        dj=DecisionJournal(link.journal,rt,create=True,max_decisions=cfg["max_decisions"],
                           deadline=cfg["deadline"]) if rid is None else DecisionJournal(link.journal,rt)
        need(rt.budget==budget and dj.snapshot()["deadline"]==cfg["deadline"]
             and dj.snapshot()["max_decisions"]==cfg["max_decisions"]
             and current(),"EXECUTION_LIMITS_CHANGED")
        if rid is None:
            def bind(state):
                need(current(),"EXECUTION_AUTHORITY")
                row=state[EXECUTION_LAUNCHES][sid]
                need(row==dict(consent_sha256=consent.identity,state="PENDING",run_id=None),
                     "EXECUTION_LAUNCH_NEEDS_REVIEW")
                row.update(state="BOUND",run_id=rt.id)
            store.change(bind)
        return link,rt,dj
    except BaseException:
        if link is not None:link.close()
        consent.revoke()
        raise


def start_reported_host(store,pairing,project,scheduler,control,ledger,ledger_lock,*,
                        approved,allowed,roles,provider_identity,current_identity,catalog,
                        session_for,deepseek_client,capability_ready,now,
                        control_transport=None,data_transport=None,notify=lambda *_:None):
    """Explicit single fresh finite run. No startup automation or grant renewal.
    The caller owns the desktop setup/cancellation gate and the peer must
    independently authorize its fixed synthetic endpoint.
    """
    need(approved is True and allowed() is True,"EXECUTION_CONSENT")
    need(capability_ready() is True,"UNSUPPORTED_CAPABILITY:REPORTED_PROVIDER_ROUTE")
    from app import hlt_v2_client as client
    with scheduler.lock:
        need(not scheduler.updating and not scheduler.jobs and allowed() is True,
             "EXECUTION_HOST_BUSY")
    peer_expires=client.fresh_execution_deadline(store,pairing,project,allowed=allowed,now=now,
        control_transport=control_transport or client.control_post,
        data_transport=data_transport or client.loopback_post)
    issued=now()
    deadline=min(issued+1800,peer_expires)
    need(issued<deadline,"EXECUTION_PEER_DEADLINE")
    with scheduler.lock:
        need(not scheduler.updating and not scheduler.jobs and allowed() is True,
             "EXECUTION_HOST_BUSY")
        consent=ExecutionConsent.provision(store,pairing,project,issued=issued,
            deadline=deadline,roles=roles,provider_identity=provider_identity,
            current_identity=current_identity,catalog=catalog,approved=True,
            policy=REPORTED_POLICY,reported_capability_ready=capability_ready)
    link=None
    try:
        link,rt,dj=prepare_consented_execution(consent,scheduler,control,allowed=allowed,
            control_transport=control_transport,data_transport=data_transport,now=now,notify=notify)
        decide=ReportedProviderDecision(consent,ledger,ledger_lock,catalog=catalog,
            session_for=session_for,deepseek_client=deepseek_client,now=now)
        return submit_execution(link,rt,dj,scheduler,allowed=allowed,decide=decide,
            capability_ready=capability_ready,consent=consent)
    except BaseException:
        try:
            if link is not None:
                stop_consented_peer(consent,control_transport=link.control.transport,
                    data_transport=link.data_transport,now=now)
            else:consent.revoke()
        finally:
            if link is not None:link.close()
        raise


EXECUTION_STOPS="hlt_v2_stop_observations"


def stop_consented_peer(consent,*,control_transport=None,data_transport=None,now=None):
    """Separate stop-only authority for the exact previously bound peer.
    Persist local revocation/latch and one stop intent before network.
    A lost reply or process interruption is UNKNOWN, never automatic resend.
    No saved key duplication, provider call, new execution grant or v1 fallback.
    """
    import time
    from app import hlt_v2_client as client, hlt_v2_contract as contract
    now=now or (lambda:int(time.time()))
    need(type(consent) is ExecutionConsent,"EXECUTION_CONSENT_BINDING")
    p=consent.pairing;store=consent.store;sid=p.session_id
    consent.revoke()
    def local(state):
        row=state.get(EXECUTION_CONSENTS,{}).get(sid)
        launch=state.get(EXECUTION_LAUNCHES,{}).get(sid)
        need(type(row) is dict and consent._static(row)==consent.identity
             and row.get("revoked") is True and row.get("pairing_id")==p.pairing_id
             and row.get("port")==p.port and row.get("app")==p.app
             and row.get("session_id")==sid
             and type(launch) is dict and launch.get("consent_sha256")==consent.identity
             and launch.get("state")=="BOUND","STOP_BINDING")
        j=state.get(client.NAMESPACE,{}).get(sid)
        need(type(j) is dict and j.get("schema")==2 and j.get("binding")=={
             k:row[k] for k in ("profile_sha256","contract_sha256","pairing_id","session_id","project","app","port")},
             "STOP_BINDING")
        return row,j
    def claim(state):
        row,j=local(state);j["stop_latched"]=True
        stops=state.setdefault(EXECUTION_STOPS,{})
        prior=stops.get(sid)
        if prior is not None:
            need(prior.get("consent_sha256")==consent.identity,"STOP_BINDING")
            return False
        stops[sid]=dict(consent_sha256=consent.identity,state="PENDING",reason="STOP_UNCONFIRMED")
        return True
    if not store.change(claim):
        saved=store.read()[EXECUTION_STOPS][sid]
        return "STOPPED" if saved.get("state")=="STOPPED" else "UNKNOWN"
    def permitted():
        state=store.read();row,j=local(state)
        stop=state[EXECUTION_STOPS][sid]
        return (j["stop_latched"] is True and stop==dict(consent_sha256=consent.identity,
                    state="PENDING",reason="STOP_UNCONFIRMED"))
    result="UNKNOWN";reason="STOP_UNCONFIRMED";cc=None
    try:
        cc=contract.ControlClient(store,p,transport=control_transport or client.control_post,
                                  allowed=permitted,now=now)
        pin=cc.reconnect()
        row,_=local(store.read())
        need(pin["contract_sha256"]==row["contract_sha256"],"STOP_BINDING")
        journal=client.Journal(store,p,consent.project,contract_sha256=pin["contract_sha256"],
                               pin_reader=cc.connection.read)
        c=client.Client(journal,allowed=lambda op:op=="stop" and permitted(),
                        transport=data_transport or client.loopback_post,now=now)
        reply=c.call("stop")
        if reply==dict(state="STOPPED",reason="REVOKED"):
            result="STOPPED";reason="REVOKED"
    except Exception:
        pass
    finally:
        if cc is not None:cc.connection.invalidate()
    def finish(state):
        local(state)
        stop=state[EXECUTION_STOPS][sid]
        need(stop==dict(consent_sha256=consent.identity,state="PENDING",reason="STOP_UNCONFIRMED"),
             "STOP_BINDING")
        stop.update(state=result,reason=reason)
    store.change(finish)
    return result
