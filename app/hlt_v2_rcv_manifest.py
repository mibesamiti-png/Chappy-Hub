"""RCV01 offline proposed manifest comparison, not a grant or import."""
import hashlib
from app import hlt_v2_codec as codec
from app.hlt_v2_provider import need, _hex

IDENTITY=("profile_sha256","pairing_id","session_id","contract_sha256")
COUNTS=("mutations","judgments","tokens")
LIMITS=(40,10,30000)

def digest(domain, body):
    return hashlib.sha256(domain.encode("ascii")+b"\x00"+codec.canonical(body)).hexdigest()

def exact(obj, fields):
    return type(obj) is dict and set(obj)==set(fields)

def number(v,lo,hi):
    return type(v) is int and lo<=v<=hi

def identity(obj):
    need(exact(obj,IDENTITY) and obj["profile_sha256"]==codec.PROFILE_SHA256
        and _hex(obj["pairing_id"],32) and _hex(obj["session_id"],32)
        and _hex(obj["contract_sha256"]),"RCV_MANIFEST_IDENTITY")
    return {k:obj[k] for k in IDENTITY}

def remaining(b,*,schema=1):
    need(type(schema) is int and schema in (1,2),"RCV_MANIFEST_SCHEMA")
    names=COUNTS+("reservations",) if schema==2 else COUNTS
    keys=("policy","issued","expires","unknown_liability")+tuple(
        k+s for k in names for s in ("_limit","_used"))
    need(exact(b,keys) and b["policy"] in ("STRICT_PRE_SEND_TOTAL","REPORTED_USAGE_STOP")
        and number(b["issued"],1,2**63-1)
        and number(b["expires"],b["issued"]+1,min(b["issued"]+1800,2**63-1))
        and type(b["unknown_liability"]) is bool,"RCV_MANIFEST_QUOTA")
    need(not b["unknown_liability"],"RCV_MANIFEST_UNKNOWN_LIABILITY")
    out={}
    for k,cap in zip(COUNTS,LIMITS):
        limit=b[k+"_limit"]; used=b[k+"_used"]
        need(number(limit,1,cap) and number(used,0,2**63-1 if k=="tokens" else limit),
             "RCV_MANIFEST_QUOTA")
        out[k]=max(0,limit-used)
    need(b["policy"]!="STRICT_PRE_SEND_TOTAL" or b["tokens_used"]<=b["tokens_limit"],
         "RCV_MANIFEST_STRICT_OVERSHOOT")
    if schema==2:
        limit=b["reservations_limit"]; used=b["reservations_used"]
        need(number(limit,2,11) and limit==b["judgments_limit"]+1
             and number(used,0,limit) and used==b["judgments_used"],
             "RCV_MANIFEST_RESERVATION_LINEAGE")
        out["reservations"]=limit-used
    return out

def checkpoint_evidence(cp,*,common,provider_lineage_sha256,kernel_sha256,storage_binding_sha256,budget,schema=1):
    # The complete descriptor must be independently verified by callers.
    need(type(cp) is dict and type(cp.get("schema")) is int and cp["schema"]==1
         and cp.get("kind")=="LOCAL_CHECKPOINT_CANDIDATE"
         and cp.get("authority")=="NOT_ESTABLISHED"
         and all(k in cp for k in IDENTITY),"RCV_MANIFEST_CHECKPOINT")
    parent=identity({k:cp[k] for k in IDENTITY})
    need(exact(common,("schema","committed","common_prefix_sha256"))
         and type(common["schema"]) is int and common["schema"]==1
         and number(common["committed"],1,40)
         and _hex(common["common_prefix_sha256"])
         and number(cp.get("committed"),1,40)
         and cp.get("committed")==common["committed"]
         and cp.get("common_prefix_sha256")==common["common_prefix_sha256"],"RCV_MANIFEST_PREFIX")
    need(_hex(provider_lineage_sha256) and _hex(kernel_sha256)
         and (storage_binding_sha256 is None or _hex(storage_binding_sha256)),"RCV_MANIFEST_EVIDENCE")
    rem=remaining(budget,schema=schema)
    need(number(cp.get("saved_decisions"),0,10)
         and number(cp.get("original_mutation_limit"),1,40)
         and budget["mutations_used"]==common["committed"]
         and budget["mutations_limit"]==cp.get("original_mutation_limit")
         and budget["judgments_used"]>=cp["saved_decisions"],"RCV_MANIFEST_CUMULATIVE")
    if schema==2:
        need(budget["judgments_used"]==cp["saved_decisions"],"RCV_MANIFEST_RESERVATION_LINEAGE")
    return dict(schema=schema,purpose="RCV01_FIXED_SYNTHETIC_CHECKPOINT",
        parent=parent,parent_use_sha256=digest("RCV01-PARENT-CONSUMPTION-V1",parent),
        checkpoint_sha256=digest("RCV01-LOCAL-CHECKPOINT-V1",cp),
        common=dict(common),kernel_sha256=kernel_sha256,storage_binding_sha256=storage_binding_sha256,
        provider_lineage_sha256=provider_lineage_sha256,budget=dict(budget),remaining=rem)

def child_authorization(e,child,*,consent_sha256,issued,expires,allowances,now,consumed_parent_ids):
    # Local candidate only. No signature, registry write, or authority.
    need(exact(e,("schema","purpose","parent","parent_use_sha256","checkpoint_sha256","common",
        "kernel_sha256","storage_binding_sha256","provider_lineage_sha256","budget","remaining"))
        and type(e["schema"]) is int and e["schema"] in (1,2)
        and e["purpose"]=="RCV01_FIXED_SYNTHETIC_CHECKPOINT","RCV_MANIFEST_EVIDENCE_SHAPE")
    p=identity(e["parent"]); c=identity(child)
    need(all(c[k]!=p[k] for k in IDENTITY[1:]),"RCV_MANIFEST_FRESH_CHILD")
    parent_use=digest("RCV01-PARENT-CONSUMPTION-V1",p)
    need(e["parent_use_sha256"]==parent_use,"RCV_MANIFEST_PARENT_USE")
    need(type(consumed_parent_ids) is frozenset and all(_hex(x) for x in consumed_parent_ids),
         "RCV_MANIFEST_CLAIMS")
    need(parent_use not in consumed_parent_ids,"RCV_MANIFEST_PARENT_CONSUMED")
    schema=e["schema"]; b=e["budget"]; rem=remaining(b,schema=schema)
    names=tuple(rem)
    need(exact(e["remaining"],names) and all(type(e["remaining"][k]) is int and
        e["remaining"][k]==rem[k] for k in names),"RCV_MANIFEST_REMAINING")
    common=e["common"]
    need(exact(common,("schema","committed","common_prefix_sha256"))
        and type(common["schema"]) is int and common["schema"]==1
        and number(common["committed"],1,40)
        and common["committed"]==b["mutations_used"]
        and _hex(common["common_prefix_sha256"])
        and all(_hex(e[k]) for k in ("checkpoint_sha256","kernel_sha256","provider_lineage_sha256"))
        and (e["storage_binding_sha256"] is None or _hex(e["storage_binding_sha256"])),
        "RCV_MANIFEST_EVIDENCE_VALUES")
    need(_hex(consent_sha256) and number(now,1,2**63-1)
        and number(issued,b["issued"],now) and number(expires,now+1,b["expires"]),
        "RCV_MANIFEST_EXPIRED_OR_CONSENT")
    need(exact(allowances,names) and all(number(allowances[k],1,rem[k]) for k in names),
        "RCV_MANIFEST_EXHAUSTED_OR_EXPANDED")
    if schema==2:
        need(allowances["reservations"]<=allowances["judgments"],"RCV_MANIFEST_RESERVATION_ALLOWANCE")
    return dict(schema=schema,purpose="RCV01_CHILD_AUTHORIZATION_CANDIDATE",parent_use_sha256=parent_use,
        checkpoint_evidence_sha256=digest("RCV01-CHECKPOINT-EVIDENCE-V%d"%schema,e),child=c,
        consent_sha256=consent_sha256,issued=issued,expires=expires,
        allowances=dict(allowances),authority="NOT_ESTABLISHED")

# Isolated fixture registry only. Store serializes threads in one process;
# a production cross-process/peer claim and authenticated storage binding
# must be established separately. No runtime calls this function.
FIXTURE_CLAIMS="rcv01_fixture_parent_claims_v1"

def fixture_claim(store,evidence,child,**kwargs):
    """Persist a non-authorizing HOLD record before any simulated effect.
    Never clear/retry it automatically, including after an ambiguous save.
    Only disposable offline fixture stores are supported by this candidate.
    """
    def tx(state):
        rows=state.setdefault(FIXTURE_CLAIMS,{})
        need(type(rows) is dict,"RCV_FIXTURE_CLAIMS")
        for key,row in rows.items():
            need(_hex(key) and exact(row,("schema","state","parent_use_sha256",
                "child_candidate_sha256","record_sha256"))
                and type(row["schema"]) is int and row["schema"]==1
                and row["state"]=="HOLD_REVIEW" and row["parent_use_sha256"]==key
                and _hex(row["child_candidate_sha256"])
                and row["record_sha256"]==digest("RCV01-FIXTURE-CLAIM-V1",
                    {k:v for k,v in row.items() if k!="record_sha256"}),
                "RCV_FIXTURE_CLAIMS")
        candidate=child_authorization(evidence,child,consumed_parent_ids=frozenset(rows),**kwargs)
        key=candidate["parent_use_sha256"]
        row=dict(schema=1,state="HOLD_REVIEW",parent_use_sha256=key,
            child_candidate_sha256=digest("RCV01-CHILD-AUTHORIZATION-V%d"%candidate["schema"],candidate))
        row["record_sha256"]=digest("RCV01-FIXTURE-CLAIM-V1",row)
        rows[key]=row
        return dict(row,authority="NOT_ESTABLISHED")
    return store.change(tx)

def local_budget_checkpoint(state,run,ledger_rows):
    """Project original finite limits and actual consumed resources.

    Historical, committed-only, local evidence; terminal parents may be
    audited but not resumed. No renewal or grant.
    """
    from app import hlt_v2_provider as provider
    proof=provider.saved_provider_checkpoint(state,run,ledger_rows)
    jb=run["hlt_v2_memory_binding"]["journal"]
    sid=jb["session_id"]
    row=state.get(provider.EXECUTION_CONSENTS,{}).get(sid)
    launch=state.get(provider.EXECUTION_LAUNCHES,{}).get(sid)
    need(type(row) is dict and type(row.get("schema")) is int and row["schema"]==1
         and row.get("policy")==provider.REPORTED_POLICY
         and row.get("revoked") is True
         and all(row.get(k)==jb[k] for k in IDENTITY)
         and row.get("project")==run["project"]
         and row.get("project_root_sha256")==run["hlt_v2_memory_binding"]["project_root_sha256"]
         and launch==dict(state="BOUND",run_id=run["id"],
                          consent_sha256=provider.ExecutionConsent._static(row)),
         "RCV_LOCAL_CONSENT_LINEAGE")
    budget=run.get("budget")
    need(type(budget) is dict and number(row.get("max_ticks"),1,40)
         and number(row.get("max_decisions"),1,10)
         and number(row.get("tokens"),1,30000)
         and number(row.get("issued"),1,2**63-1)
         and number(row.get("deadline"),row["issued"]+1,min(row["issued"]+1800,2**63-1))
         and all(type(budget.get(k)) is int and budget[k]==v for k,v in
                 (("turns",row["max_ticks"]),("tools",row["max_ticks"]),
                  ("requests",row["max_decisions"]+1),("tokens",row["tokens"]),
                  ("seconds",row["deadline"]-row["issued"]))),
         "RCV_LOCAL_ORIGINAL_LIMITS")
    prefix=provider.saved_common_prefix(state,run)
    count=prefix["committed"]
    need(number(count,0,row["max_ticks"]) and all(type(run.get(k)) is int and
         run[k]==count for k in ("turns","tools"))
         and number(proof["requests"],0,row["max_decisions"]),
         "RCV_LOCAL_CUMULATIVE_COUNTS")
    b=dict(policy=row["policy"],issued=row["issued"],expires=row["deadline"],
        mutations_limit=row["max_ticks"],judgments_limit=row["max_decisions"],
        tokens_limit=row["tokens"],mutations_used=count,judgments_used=proof["requests"],
        tokens_used=proof["input_tokens"]+proof["output_tokens"],unknown_liability=False)
    rem=remaining(b)
    return dict(classification="LOCAL_ONLY_BUDGET_CHECKPOINT",authority="NOT_ESTABLISHED",
        provider_lineage_sha256=proof["evidence_sha256"],budget=b,remaining=rem,
        reservations_limit=budget["requests"],reservations_used=proof["requests"],
        reservations_remaining=budget["requests"]-proof["requests"])

# Offline fresh-child proof proposal, not a wire message or execution grant.
# The caller must separately authenticate the fresh protected pairing,
# reproduce local evidence, establish challenge freshness and parent closure.
def _fixture_proof_body(evidence,candidate,*,role,challenge,now,consumed_parent_ids):
    need(role in ("HUB","LAB") and _hex(challenge,32) and challenge!="0"*32,
         "RCV_PROOF_CHALLENGE")
    need(type(evidence) is dict and evidence.get("schema")==2
         and type(candidate) is dict and candidate.get("schema")==2,
         "RCV_PROOF_SCHEMA")
    fields=("schema","purpose","parent_use_sha256","checkpoint_evidence_sha256",
            "child","consent_sha256","issued","expires","allowances","authority")
    need(exact(candidate,fields),"RCV_PROOF_CANDIDATE")
    expected=child_authorization(evidence,candidate["child"],
        consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
        expires=candidate["expires"],allowances=candidate["allowances"],
        now=now,consumed_parent_ids=consumed_parent_ids)
    need(codec.canonical(expected)==codec.canonical(candidate),"RCV_PROOF_CANDIDATE")
    return dict(schema=1,purpose="RCV01_FRESH_CHILD_PROOF_FIXTURE",
        role=role,challenge=challenge,child=expected["child"],
        parent_use_sha256=expected["parent_use_sha256"],
        evidence_sha256=expected["checkpoint_evidence_sha256"],
        candidate_sha256=digest("RCV01-CHILD-AUTHORIZATION-V2",expected))

def fixture_child_proof(evidence,candidate,*,key,role,challenge,now,consumed_parent_ids):
    """Pure offline proof using the existing canonical HMAC primitive."""
    need(type(key) is bytes and len(key)==32,"RCV_PROOF_KEY")
    body=_fixture_proof_body(evidence,candidate,role=role,challenge=challenge,
        now=now,consumed_parent_ids=consumed_parent_ids)
    domain=("RCV01-FRESH-CHILD-PROOF-"+role+"-V1").encode("ascii")
    return dict(body=body,mac=codec._mac(domain,key,body))

def verify_fixture_child_proof(proof,evidence,candidate,*,key,role,challenge,now,consumed_parent_ids):
    """Match locally reconstructed bytes and role-specific MAC. No authority.

    Challenge consumption, key provenance and durable claim are external
    prerequisites; a successful fixture comparison cannot authorize effects.
    """
    import hmac
    expected=fixture_child_proof(evidence,candidate,key=key,role=role,
        challenge=challenge,now=now,consumed_parent_ids=consumed_parent_ids)
    need(exact(proof,("body","mac")) and _hex(proof["mac"])
         and codec.canonical(proof["body"])==codec.canonical(expected["body"])
         and hmac.compare_digest(proof["mac"],expected["mac"]),"RCV_PROOF_MISMATCH")
    return dict(state="PROOF_MATCH_FIXTURE_ONLY",authority="NOT_ESTABLISHED",
                automatic_retry=False)

# Disposable transaction fixture only. The released Store lock is process
# local; never use these rows as production claims or as a live grant.
FIXTURE_CHALLENGES="rcv01_fixture_challenges_v1"

def _challenge_rows(state):
    rows=state.setdefault(FIXTURE_CHALLENGES,{})
    need(type(rows) is dict and len(rows)<=40,"RCV_CHALLENGE_REGISTRY")
    for parent,row in rows.items():
        need(_hex(parent) and exact(row,("schema","parent_use_sha256","candidate_sha256",
            "hub_challenge","lab_challenge","issued","expires","state","record_sha256"))
            and type(row["schema"]) is int and row["schema"]==1
            and row["parent_use_sha256"]==parent and _hex(row["candidate_sha256"])
            and all(_hex(row[k],32) and row[k]!="0"*32 for k in ("hub_challenge","lab_challenge"))
            and row["hub_challenge"]!=row["lab_challenge"]
            and number(row["issued"],1,2**63-1)
            and number(row["expires"],row["issued"]+1,min(row["issued"]+60,2**63-1))
            and row["state"] in ("ISSUED","CONSUMED")
            and row["record_sha256"]==digest("RCV01-FIXTURE-CHALLENGE-V1",
                {k:v for k,v in row.items() if k!="record_sha256"}),
            "RCV_CHALLENGE_REGISTRY")
    return rows

def fixture_issue_challenges(store,evidence,candidate,*,now):
    """Issue one finite pair of distinct challenges, without renewal or effects."""
    import secrets
    hub_challenge=secrets.token_hex(16);lab_challenge=secrets.token_hex(16)
    def tx(state):
        rows=_challenge_rows(state)
        claims=state.get(FIXTURE_CLAIMS,{})
        need(type(claims) is dict,"RCV_FIXTURE_CLAIMS")
        body=_fixture_proof_body(evidence,candidate,role="HUB",challenge=hub_challenge,
            now=now,consumed_parent_ids=frozenset(claims))
        parent=body["parent_use_sha256"]
        need(parent not in rows and len(rows)<40,"RCV_CHALLENGE_ALREADY_ISSUED")
        need(hub_challenge!=lab_challenge and _hex(lab_challenge,32)
            and lab_challenge!="0"*32,"RCV_PROOF_CHALLENGE")
        row=dict(schema=1,parent_use_sha256=parent,candidate_sha256=body["candidate_sha256"],
            hub_challenge=hub_challenge,lab_challenge=lab_challenge,issued=now,
            expires=min(candidate["expires"],now+60),state="ISSUED")
        row["record_sha256"]=digest("RCV01-FIXTURE-CHALLENGE-V1",row)
        rows[parent]=row
        return dict(row,authority="NOT_ESTABLISHED")
    return store.change(tx)

def fixture_verify_and_hold(store,evidence,candidate,*,key,hub_proof,lab_proof,now):
    """Atomically consume challenges and create HOLD, not execution authority.

    The existing single-use fixture claim validator is reused inside the
    same transaction. No nested durable save, no network, no import.
    """
    class TransactionView:
        def __init__(self,state):self.state=state
        def change(self,action):return action(self.state)
    def tx(state):
        rows=_challenge_rows(state)
        claims=state.get(FIXTURE_CLAIMS,{})
        need(type(claims) is dict,"RCV_FIXTURE_CLAIMS")
        parent=evidence.get("parent_use_sha256")
        need(_hex(parent) and parent in rows,"RCV_CHALLENGE_MISSING")
        row=rows[parent]
        need(row["state"]=="ISSUED" and number(now,row["issued"],row["expires"]-1),
            "RCV_CHALLENGE_UNAVAILABLE")
        need(row["candidate_sha256"]==digest("RCV01-CHILD-AUTHORIZATION-V2",candidate),
            "RCV_CHALLENGE_CANDIDATE")
        for role,proof,k in (("HUB",hub_proof,"hub_challenge"),("LAB",lab_proof,"lab_challenge")):
            verify_fixture_child_proof(proof,evidence,candidate,key=key,role=role,
                challenge=row[k],now=now,consumed_parent_ids=frozenset(claims))
        hold=fixture_claim(TransactionView(state),evidence,candidate["child"],
            consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
            expires=candidate["expires"],allowances=candidate["allowances"],now=now)
        row["state"]="CONSUMED"
        row["record_sha256"]=digest("RCV01-FIXTURE-CHALLENGE-V1",
            {k:v for k,v in row.items() if k!="record_sha256"})
        return hold
    return store.change(tx)

def child_budget_gate(evidence,candidate,*,parent_proof,state,run,committed_judgments,
                      now,requested_token_bound=None):
    """Candidate pre-send accounting check, not authorization or dispatch.

    Caller must hold the existing Store transaction lock and independently
    reverify durable activation, protected peer binding and parent proof.
    Use actual persisted child reservations, never reset the parent counters.
    This deliberately does not attach to the installed execution route.
    """
    from app import hlt_v2_provider as provider
    need(type(evidence) is dict and evidence.get("schema")==2
         and type(candidate) is dict and candidate.get("schema")==2,
         "RCV_CHILD_BUDGET_SCHEMA")
    expected=child_authorization(evidence,candidate["child"],
        consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
        expires=candidate["expires"],allowances=candidate["allowances"],now=now,
        consumed_parent_ids=frozenset())
    need(codec.canonical(expected)==codec.canonical(candidate),"RCV_CHILD_BUDGET_CANDIDATE")
    b=evidence["budget"];a=candidate["allowances"]
    need(type(parent_proof) is dict
         and parent_proof.get("provider_lineage_sha256")==evidence["provider_lineage_sha256"]
         and codec.canonical(dict(parent_proof.get("budget",{}),
             reservations_limit=parent_proof.get("reservations_limit"),
             reservations_used=parent_proof.get("reservations_used")))==codec.canonical(b),
         "RCV_CHILD_PARENT_ACCOUNTING")
    need(type(run) is dict and _hex(run.get("id"),32)
         and state.get("runs",{}).get(run["id"])==run
         and type(run.get("hlt_v2_memory_binding")) is dict
         and type(run["hlt_v2_memory_binding"].get("journal")) is dict
         and all(run["hlt_v2_memory_binding"]["journal"].get(k)==candidate["child"][k] for k in IDENTITY)
         and run.get("provider_budget_policy",b["policy"])==b["policy"],
         "RCV_CHILD_RUN_BINDING")
    rows=state.get(provider.ROOT,{})
    need(type(rows) is dict and all(type(r) is dict for r in rows.values()),
         "RCV_CHILD_RESERVATIONS")
    need(not any(r.get("state") in ("PENDING","UNKNOWN","BOUND_VIOLATION")
                 for r in rows.values()),"RCV_CHILD_UNKNOWN_OR_BUSY")
    own=[r for r in rows.values() if r.get("run_id")==run["id"]]
    need(all(r.get("state")=="SETTLED" and r.get("budget_policy",provider.STRICT_POLICY)==b["policy"]
         and _hex(r.get("decision_sha256")) and _hex(r.get("request_sha256"))
         and number(r.get("actual_input"),0,2**63-1)
         and number(r.get("actual_output"),0,2**63-1) for r in own),
         "RCV_CHILD_SETTLEMENT")
    n=len(own);i=sum(r["actual_input"] for r in own);o=sum(r["actual_output"] for r in own)
    need(len({r["decision_sha256"] for r in own})==n
         and number(committed_judgments,0,a["judgments"]) and committed_judgments==n
         and all(type(run.get(k)) is int and run[k]==v for k,v in
            (("requests",n),("input_tokens",i),("output_tokens",o),("usage_missing",0))),
         "RCV_CHILD_ACCOUNTING_MISMATCH")
    need(n<a["reservations"] and n<a["judgments"]
         and b["reservations_used"]+n<b["reservations_limit"]
         and b["judgments_used"]+n<b["judgments_limit"],"RCV_CHILD_REQUEST_CAP")
    used=i+o
    if b["policy"]=="STRICT_PRE_SEND_TOTAL":
        need(number(requested_token_bound,1,2**63-1)
             and used+requested_token_bound<=a["tokens"]
             and b["tokens_used"]+used+requested_token_bound<=b["tokens_limit"],
             "RCV_CHILD_TOKEN_CAP")
    else:
        need(requested_token_bound is None and used<a["tokens"]
             and b["tokens_used"]+used<b["tokens_limit"],"RCV_CHILD_TOKEN_CAP")
    return dict(state="LOCAL_BUDGET_CHECK_ONLY",authority="NOT_ESTABLISHED",
        cumulative_reservations=b["reservations_used"]+n,
        cumulative_judgments=b["judgments_used"]+n,
        cumulative_tokens=b["tokens_used"]+used,
        remaining_reservations=min(a["reservations"]-n,b["reservations_limit"]-b["reservations_used"]-n),
        remaining_judgments=min(a["judgments"]-n,b["judgments_limit"]-b["judgments_used"]-n),
        remaining_tokens=min(a["tokens"]-used,b["tokens_limit"]-b["tokens_used"]-used))

def compare_activation_intent_fixture(record,evidence,candidate,stage,hold,*,now):
    """Independent comparison of the Lab's durable HOLD record.

    Historical fixture evidence only. Does not establish owner consent,
    protected registry provenance, remote authentication or permission.
    """
    expected=child_authorization(evidence,candidate["child"],
        consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
        expires=candidate["expires"],allowances=candidate["allowances"],now=now,
        consumed_parent_ids=frozenset())
    need(evidence["schema"]==2 and evidence["storage_binding_sha256"] is None
         and codec.canonical(expected)==codec.canonical(candidate),"RCV_ACTIVATION_CANDIDATE")
    cid=digest("RCV01-CHILD-AUTHORIZATION-V2",candidate)
    parent=evidence["parent_use_sha256"]
    need(exact(hold,("schema","state","parent_use_sha256","child_candidate_sha256","record_sha256"))
         and type(hold["schema"]) is int and hold["schema"]==1
         and hold["state"]=="HOLD_REVIEW" and hold["parent_use_sha256"]==parent
         and hold["child_candidate_sha256"]==cid
         and hold["record_sha256"]==digest("RCV01-FIXTURE-CLAIM-V1",
             {k:v for k,v in hold.items() if k!="record_sha256"}),"RCV_ACTIVATION_HOLD")
    need(exact(stage,("schema","purpose","authority","parent_use_sha256","candidate_sha256",
                     "hold_sha256","records","baseline_sha256"))
         and type(stage["schema"]) is int and stage["schema"]==1
         and stage["purpose"]=="RCV01_DISPOSABLE_STAGE_FIXTURE"
         and stage["authority"]=="NOT_ESTABLISHED"
         and stage["parent_use_sha256"]==parent and stage["candidate_sha256"]==cid
         and stage["hold_sha256"]==hold["record_sha256"] and _hex(stage["baseline_sha256"])
         and type(stage["records"]) is dict and all(_hex(v) for v in stage["records"].values()),
         "RCV_ACTIVATION_STAGE")
    need(type(record) is dict and number(record.get("issued"),candidate["issued"],now),
         "RCV_ACTIVATION_TIME")
    row=dict(schema=1,purpose="RCV01_ACTIVATION_INTENT_FIXTURE",state="HOLD_REVIEW",
        authority="NOT_ESTABLISHED",parent_use_sha256=parent,child=dict(candidate["child"]),
        candidate_sha256=cid,hold_sha256=hold["record_sha256"],
        stage_sha256=digest("RCV01-ACTIVATION-STAGE-FIXTURE-V1",stage),
        consent_sha256=candidate["consent_sha256"],baseline_sha256=stage["baseline_sha256"],
        issued=record["issued"],expires=candidate["expires"],allowances=dict(candidate["allowances"]))
    row["record_sha256"]=digest("RCV01-ACTIVATION-INTENT-FIXTURE-V1",row)
    need(codec.canonical(record)==codec.canonical(row),"RCV_ACTIVATION_RECORD_MISMATCH")
    return dict(state="MATCH_HOLD_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False)

# Read-only reconciliation: outstanding queries are local fixture state.
# They cannot authorize activation, renewal, or an automatic repeat.
FIXTURE_STATUS_QUERIES="rcv01_fixture_status_queries_v1"

def fixture_status_query(store,record,*,now):
    import secrets
    need(type(record) is dict and record.get("state")=="HOLD_REVIEW"
         and record.get("authority")=="NOT_ESTABLISHED"
         and all(_hex(record.get(k)) for k in ("parent_use_sha256","candidate_sha256","record_sha256"))
         and number(now,1,2**63-61),"RCV_STATUS_INTENT")
    challenge=secrets.token_hex(16)
    def tx(state):
        rows=state.setdefault(FIXTURE_STATUS_QUERIES,{})
        need(type(rows) is dict and len(rows)<40 and challenge not in rows
             and _hex(challenge,32) and challenge!="0"*32,"RCV_STATUS_QUERY")
        req=dict(parent_use_sha256=record["parent_use_sha256"],
            candidate_sha256=record["candidate_sha256"],challenge=challenge,issued=now)
        rows[challenge]=dict(request=req,child=identity(record["child"]),
            intent_sha256=record["record_sha256"],state="OUTSTANDING")
        return req
    return store.change(tx)

def fixture_accept_status(store,response,record,*,key,challenge,now):
    """Verify and consume a locally outstanding query once; never grant work."""
    import hmac
    need(type(key) is bytes and len(key)==32 and _hex(challenge,32)
         and number(now,1,2**63-1),"RCV_STATUS_QUERY")
    def tx(state):
        rows=state.get(FIXTURE_STATUS_QUERIES,{})
        row=rows.get(challenge)
        need(exact(row,("request","child","intent_sha256","state"))
             and row["state"]=="OUTSTANDING","RCV_STATUS_NOT_OUTSTANDING")
        req=row["request"]
        need(exact(req,("parent_use_sha256","candidate_sha256","challenge","issued"))
             and req["challenge"]==challenge and number(req["issued"],1,now)
             and now-req["issued"]<=60,"RCV_STATUS_EXPIRED")
        need(type(record) is dict and record.get("state")=="HOLD_REVIEW"
             and record.get("authority")=="NOT_ESTABLISHED"
             and record.get("record_sha256")==row["intent_sha256"]
             and record.get("parent_use_sha256")==req["parent_use_sha256"]
             and record.get("candidate_sha256")==req["candidate_sha256"]
             and record.get("child")==row["child"],"RCV_STATUS_INTENT")
        body=dict(schema=1,purpose="RCV01_ACTIVATION_STATUS_FIXTURE",authority="NOT_ESTABLISHED",
            parent_use_sha256=req["parent_use_sha256"],candidate_sha256=req["candidate_sha256"],
            child=row["child"],challenge=challenge,request_issued=req["issued"],
            intent_sha256=row["intent_sha256"],state="HOLD_REVIEW",automatic_retry=False)
        tag=hmac.new(key,b"RCV01-ACTIVATION-STATUS-FIXTURE-V1\x00"+codec.canonical(body),
            hashlib.sha256).hexdigest()
        need(exact(response,("body","mac")) and _hex(response["mac"])
             and codec.canonical(response["body"])==codec.canonical(body)
             and hmac.compare_digest(response["mac"],tag),"RCV_STATUS_MISMATCH")
        row["state"]="CONSUMED"
        return dict(state="MATCH_HOLD_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False)
    return store.change(tx)

def reserve_first_child_fixture(store,evidence,candidate,*,parent_run_id,parent_ledger_rows,
        child_run_id,pairing,project,now,provider_name,model,decision_sha256,request_body,day,
        fixture_approved=False,authorized=lambda:True,child_ledger_rows=None):
    """Reuse existing reservation transaction with a verified cumulative gate.

    Disposable first-reservation candidate only. Does not dispatch or grant;
    the caller supplies an isolated fixture Store and historical ledger
    snapshot. Subsequent reservations require committed child decision and
    ledger reconciliation, not an externally asserted count.
    """
    from app import hlt_v2_provider as provider,hlt_v2_contract as contract
    from types import SimpleNamespace
    from dataclasses import asdict
    from app.foundation_runtime import Budget
    need(fixture_approved is True,"RCV_CHILD_FIXTURE_APPROVAL")
    need(evidence["budget"]["policy"]==provider.REPORTED_POLICY
         and evidence["storage_binding_sha256"] is None,"RCV_CHILD_FIXTURE_SCOPE")
    class CheckedStore:
        def change(self,action):
            def checked(state):
                runs=state.get("runs",{})
                parent=runs.get(parent_run_id);run=runs.get(child_run_id)
                need(type(parent) is dict and type(run) is dict
                     and parent_run_id!=child_run_id
                     and parent.get("project")==run.get("project")==project,
                     "RCV_CHILD_RUN_BINDING")
                proof=local_budget_checkpoint(state,parent,parent_ledger_rows)
                pb=parent["hlt_v2_memory_binding"]["journal"]
                need(all(pb.get(k)==evidence["parent"][k] for k in IDENTITY),
                     "RCV_CHILD_PARENT_ACCOUNTING")
                binding=provider.ExecutionConsent._binding(state,pairing,project)
                need(all(binding[k]==candidate["child"][k] for k in IDENTITY)
                     and run.get("conversation")=="hlt-v2:"+pairing.session_id,
                     "RCV_CHILD_RUN_BINDING")
                pin=contract.read_pin(SimpleNamespace(read=lambda:state),pairing.key,
                    "HUB",pairing.pairing_id,pairing.session_id)
                expected=dict(journal={k:binding[k] for k in IDENTITY+("project","app","port")},
                    pin_sha256=pin["sha256"],project_root_sha256=binding["project_root_sha256"])
                need(run.get("hlt_v2_memory_binding")==expected,"RCV_CHILD_RUN_BINDING")
                if child_ledger_rows is None:
                    need(run.get("requests")==0 and not any(
                        r.get("run_id")==child_run_id for r in state.get(provider.ROOT,{}).values()),
                        "RCV_CHILD_PRIOR_ATTEMPT_REVIEW")
                    committed=0
                else:
                    lineage=child_accounting_fixture(state,parent,run,evidence,candidate,
                        parent_ledger_rows,child_ledger_rows,pairing,now=now)
                    need(lineage["pending_request"] is not None
                        and lineage["pending_request"]["request_sha256"]==decision_sha256,
                        "RCV_CHILD_PENDING_CONTEXT")
                    name,expected_model,body=fixture_provider_body(state,parent,lineage["pending_request"])
                    need((provider_name,model,request_body)==(name,expected_model,body),
                        "RCV_CHILD_PROVIDER_REQUEST")
                    committed=lineage["committed_judgments"]
                a=candidate["allowances"]
                need(run.get("budget")==asdict(Budget(turns=a["mutations"],tools=a["mutations"],
                    requests=a["reservations"],tokens=a["tokens"],
                    seconds=candidate["expires"]-candidate["issued"])),
                    "RCV_CHILD_RUNTIME_CAP")
                child_budget_gate(evidence,candidate,parent_proof=proof,state=state,
                    run=run,committed_judgments=committed,now=now)
                return action(state)
            return store.change(checked)
    return provider.ReportedReservations(CheckedStore(),approved_policy=provider.REPORTED_POLICY).reserve(
        run_id=child_run_id,provider=provider_name,model=model,decision_sha256=decision_sha256,
        request_body=request_body,day=day,authorized=lambda:fixture_approved is True and authorized() is True)

def compare_install_fixture(report,intent):
    """Compare Lab's append-only attempt/READY records, not a grant."""
    need(type(intent) is dict and intent.get("state")=="HOLD_REVIEW"
         and intent.get("authority")=="NOT_ESTABLISHED"
         and intent.get("record_sha256")==digest("RCV01-ACTIVATION-INTENT-FIXTURE-V1",
             {k:v for k,v in intent.items() if k!="record_sha256"}),"RCV_INSTALL_INTENT")
    need(exact(report,("state","authority","automatic_retry","records"))
         and report["authority"]=="NOT_ESTABLISHED" and report["automatic_retry"] is False
         and type(report["records"]) is dict,"RCV_INSTALL_REPORT")
    def expected(phase,attempt=None):
        row=dict(schema=1,purpose="RCV01_ACTIVATION_INSTALL_FIXTURE",
            authority="NOT_ESTABLISHED",state=phase,parent_use_sha256=intent["parent_use_sha256"],
            intent_sha256=intent["record_sha256"],child=identity(intent["child"]),
            baseline_sha256=intent["baseline_sha256"],ceiling=intent["allowances"]["mutations"],
            attempt_sha256=None if attempt is None else attempt["record_sha256"])
        row["record_sha256"]=digest("RCV01-ACTIVATION-INSTALL-FIXTURE-V1",row)
        return row
    records=report["records"]
    attempt=expected("INSTALL_ATTEMPT")
    if report["state"]=="READY":
        expected_rows={"INSTALL_ATTEMPT":attempt,"READY":expected("READY",attempt)}
    else:
        need(report["state"]=="HOLD_REVIEW","RCV_INSTALL_REPORT")
        expected_rows={"INSTALL_ATTEMPT":attempt} if records else {}
    need(codec.canonical(records)==codec.canonical(expected_rows),"RCV_INSTALL_RECORD_MISMATCH")
    return dict(state="MATCH_READY_ONLY" if report["state"]=="READY" else "MATCH_HOLD_ONLY",
        authority="NOT_ESTABLISHED",automatic_retry=False)

def compare_ready_consent_fixture(report,intent,*,child_session,setup_consent,now):
    """Independently bind the exact READY-consent record, never grant work."""
    import json
    base=compare_install_fixture(dict(report,records={k:v for k,v in report["records"].items()
        if k!="READY_CONSENT"}),intent)
    need(base["state"]=="MATCH_READY_ONLY","RCV_READY_CONSENT_READY")
    records=report["records"]
    saved=records.get("READY_CONSENT")
    need(type(saved) is dict and number(now,intent["issued"],intent["expires"]-1)
         and number(saved.get("issued"),intent["issued"],now),
         "RCV_READY_CONSENT_TIME")
    # Existing Lab private-record digest uses ASCII-escaped canonical JSON,
    # not the shared manifest's domain-separated UTF-8 digest.
    def private_digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,
            allow_nan=False,separators=(",",":")).encode()).hexdigest()
    need(type(child_session) is dict and child_session.get("session_id")==intent["child"]["session_id"]
         and child_session.get("expires")==intent["expires"]
         and type(setup_consent) is dict
         and all(setup_consent.get(k)==intent["child"][k] for k in
                 ("profile_sha256","pairing_id","session_id")),
         "RCV_READY_CONSENT_BINDING")
    expected=dict(schema=1,purpose="RCV01_READY_CONSENT_FIXTURE",state="READY_CONSENT",
        authority="NOT_ESTABLISHED",parent_use_sha256=intent["parent_use_sha256"],
        intent_sha256=intent["record_sha256"],ready_sha256=records["READY"]["record_sha256"],
        candidate_sha256=intent["candidate_sha256"],consent_sha256=intent["consent_sha256"],
        child=identity(intent["child"]),baseline_sha256=intent["baseline_sha256"],
        session_sha256=private_digest(child_session),setup_consent_sha256=private_digest(setup_consent),
        issued=saved["issued"],expires=intent["expires"],allowances=dict(intent["allowances"]))
    expected["record_sha256"]=digest("RCV01-READY-CONSENT-FIXTURE-V1",expected)
    need(codec.canonical(saved)==codec.canonical(expected),"RCV_READY_CONSENT_MISMATCH")
    return dict(state="MATCH_READY_CONSENT_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False)

def inherited_first_analysis_fixture(state,parent_run,ledger_rows,evidence,candidate,
                                      preview,child_receipt,claims,*,now):
    """Review the first inherited ANALYSIS context using the original verified
    Hub computation receipt and an independently verified child tick receipt.

    Caller supplies the read-back child result of the actual installed
    disposable journal. No fabricated fixed computation in the child,
    no provider dispatch, no production authority or memory mutation.
    """
    from app import hlt_v2_provider as provider,hlt_local as old
    proof=local_budget_checkpoint(state,parent_run,ledger_rows)
    parent_budget=dict(proof["budget"],reservations_limit=proof["reservations_limit"],
        reservations_used=proof["reservations_used"])
    need(codec.canonical(parent_budget)==codec.canonical(evidence["budget"])
        and proof["provider_lineage_sha256"]==evidence["provider_lineage_sha256"],
        "RCV_INHERITED_ACCOUNTING")
    jb=parent_run["hlt_v2_memory_binding"]["journal"]
    need(all(jb.get(k)==evidence["parent"][k] for k in IDENTITY)
        and codec.canonical(provider.saved_common_prefix(state,parent_run))==codec.canonical(evidence["common"]),
        "RCV_INHERITED_PARENT")
    expected=child_authorization(evidence,candidate["child"],
        consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
        expires=candidate["expires"],allowances=candidate["allowances"],now=now,
        consumed_parent_ids=frozenset())
    need(evidence["schema"]==2 and evidence["storage_binding_sha256"] is None
        and codec.canonical(expected)==codec.canonical(candidate),"RCV_INHERITED_CANDIDATE")
    need(type(child_receipt) is dict and child_receipt.get("state")=="NEED_DECISION"
        and type(child_receipt.get("request")) is dict,"RCV_INHERITED_CONTEXT")
    q=child_receipt["request"]
    need(q.get("stage")=="ANALYSIS" and preview.get("fixed_result_reused") is True
        and preview.get("next_step")==dict(kind="NEED_DECISION",cycle=q["cycle"],
            stage=q["stage"],context_sha256=q["request_sha256"]),
        "RCV_INHERITED_CONTEXT")
    old.validate_tick(child_receipt)
    ticks,decisions=provider._saved_journals(state,parent_run)
    need(all(t["result"] is not None for t in ticks) and
        sum(t["result"].get("stage")=="FIXED_COMPUTATION" and
            t["result"].get("state")=="SAVED" for t in ticks)==1,
        "RCV_INHERITED_COMPUTATION")
    # First inherited question after fixed compute: use original immutable
    # prefix plus the verified new context solely for the existing projection.
    # Its synthetic seq below is a display/projection index, never a journal
    # entry, request counter, or replacement receipt.
    projection=old.project_saved_hlt(ticks+[dict(seq=len(ticks)+1,result=child_receipt)],
        decisions,communication_profile=codec.PROFILE_SHA256)
    review=old.compare_hlt_analysis_claims(parent_run,q,claims,projection)
    return dict(classification="INHERITED_FIRST_ANALYSIS_FIXTURE",
        authority="NOT_ESTABLISHED",review=review,
        parent_common_prefix_sha256=evidence["common"]["common_prefix_sha256"])

def compare_ready_host_fixture(report,intent,*,child_session,setup_consent,now):
    """Verify permanent finite host attempt, never infer product authority."""
    need(type(report) is dict and type(report.get("records")) is dict,"RCV_HOST_REPORT")
    rows=report["records"]
    base=compare_ready_consent_fixture(dict(report,records={k:v for k,v in rows.items()
        if k!="READY_HOST_ATTEMPT"}),intent,child_session=child_session,
        setup_consent=setup_consent,now=now)
    need(base["state"]=="MATCH_READY_CONSENT_ONLY","RCV_HOST_CONSENT")
    bound=rows["READY_CONSENT"];actual=rows.get("READY_HOST_ATTEMPT")
    need(type(actual) is dict and number(actual.get("issued"),bound["issued"],now)
        and now<bound["expires"],"RCV_HOST_TIME")
    expected=dict(schema=1,purpose="RCV01_READY_HOST_ATTEMPT_FIXTURE",
        state="READY_HOST_ATTEMPT",authority="NOT_ESTABLISHED",
        parent_use_sha256=intent["parent_use_sha256"],child=identity(intent["child"]),
        intent_sha256=intent["record_sha256"],ready_consent_sha256=bound["record_sha256"],
        baseline_sha256=intent["baseline_sha256"],issued=actual["issued"],
        expires=intent["expires"],allowances=dict(intent["allowances"]))
    expected["record_sha256"]=digest("RCV01-READY-HOST-ATTEMPT-FIXTURE-V1",expected)
    need(codec.canonical(actual)==codec.canonical(expected),"RCV_HOST_RECORD_MISMATCH")
    return dict(state="MATCH_HOST_ATTEMPT_ONLY",authority="NOT_ESTABLISHED",automatic_retry=False)

def execute_first_child_fixture(runtime,ledger,ledger_lock,evidence,candidate,*,
        parent_run_id,parent_ledger_rows,pairing,now,provider_name,model,
        decision_sha256,request_body,fixture_send,day,fixture_approved=False,verify_history=False,
        current_proof=lambda:False):
    """Accounted child request using the existing durable lifecycle.

    Disposable caller-owned fixture only; fixture_send is an artificial
    response adapter, never an installed provider route. Preserve parent
    accounting and stop on ambiguity. No product grant; subsequent requests
    require authenticated receipt and provider ledger reconciliation.
    """
    from app import hlt_v2_provider as provider
    need(fixture_approved is True,"RCV_CHILD_FIXTURE_APPROVAL")
    need(callable(current_proof) and current_proof() is True,"RCV_CHILD_FRESH_PROOF")
    class CheckedReservations:
        def reserve(self,*,run_id,provider,model,decision_sha256,request_body,day,authorized):
            need(run_id==runtime.id,"RCV_CHILD_RUN_BINDING")
            return reserve_first_child_fixture(runtime.store,evidence,candidate,
                parent_run_id=parent_run_id,parent_ledger_rows=parent_ledger_rows,
                child_run_id=run_id,pairing=pairing,project=runtime.project,now=now(),
                provider_name=provider,model=model,decision_sha256=decision_sha256,
                request_body=request_body,day=day,fixture_approved=True,authorized=authorized,
                child_ledger_rows=ledger._rows()[1] if verify_history else None)
        def settle(self,rid,usage):
            return provider.ReportedReservations(runtime.store,
                approved_policy=provider.REPORTED_POLICY).settle(rid,usage)
    return provider._execute_accounted_request(runtime,ledger,ledger_lock,
        provider=provider_name,model=model,decision_sha256=decision_sha256,
        request_body=request_body,authorized=lambda:fixture_approved is True
            and candidate["issued"]<=now()<candidate["expires"] and current_proof() is True,
        send=fixture_send,reservations=CheckedReservations(),day=day)

def fixture_provider_body(state,parent,q):
    """Reuse the exact ordinary request builders and original role assignment."""
    import json
    from app import hlt_v2_provider as provider,hlt_local as old
    from app.siwc_protocol import text_request
    from app.deepseek_provider import request_body
    sid=parent["hlt_v2_memory_binding"]["journal"]["session_id"]
    role=state[provider.EXECUTION_CONSENTS][sid]["roles"][q["stage"]]
    name,model=role["provider"],role["model"]
    prompt=provider.prepare_prompt(q,old.trading_lab_template(q),typed_analysis=q["stage"]=="ANALYSIS")
    if name=="GPT":
        body=text_request(model,[dict(role="user",content=prompt)],[dict(slug=model)])
    else:
        need(name=="DeepSeek","RCV_CHILD_PROVIDER_ROLE")
        body=request_body([],prompt,model,effort="none",max_output=4096,stream=True)
    return name,model,json.dumps(body,ensure_ascii=False).encode("utf-8")

def child_accounting_fixture(state,parent,run,evidence,candidate,parent_ledger_rows,
                             child_ledger_rows,pairing,*,now):
    """Read-only reconciliation of authenticated child receipts and retained
    provider responses. Only the fixed-result first-generation fixture.
    A caller must separately establish a live grant in any future product.
    """
    from app import hlt_v2_provider as provider,hlt_v2_client as client,hlt_local as old
    from app.siwc_transport import answer_text as gpt_text
    from app.deepseek_provider import answer_text as ds_text,usage_summary
    proof=local_budget_checkpoint(state,parent,parent_ledger_rows)
    b=evidence["budget"];a=candidate["allowances"]
    need(proof["provider_lineage_sha256"]==evidence["provider_lineage_sha256"]
        and codec.canonical(dict(proof["budget"],reservations_limit=proof["reservations_limit"],
            reservations_used=proof["reservations_used"]))==codec.canonical(b),
        "RCV_CHILD_PARENT_ACCOUNTING")
    need(state["runs"].get(run["id"])==run and pairing.session_id==candidate["child"]["session_id"]
        and pairing.pairing_id==candidate["child"]["pairing_id"],"RCV_CHILD_RUN_BINDING")
    history=run.get("rcv_fixture_receipts",[])
    need(type(history) is list and len(history)<=a["mutations"],"RCV_CHILD_HISTORY")
    ticks,decisions=provider._saved_journals(state,parent)
    projected=list(ticks);questions={};answers={};pending=None
    for seq,item in enumerate(history,1):
        need(exact(item,("request","response_hex","receipt_request","receipt_hex")),"RCV_CHILD_HISTORY")
        req=item["request"];rr=item["receipt_request"]
        for x in (req,rr):
            need(x["pairing_id"]==pairing.pairing_id and x["session_id"]==pairing.session_id,
                "RCV_CHILD_HISTORY_BINDING")
        need(req["op"]=="tick" and req["seq"]==seq and rr["op"]=="receipt"
            and rr["body"]==dict(seq=seq,request_sha256=codec.request_digest(req)),
            "RCV_CHILD_HISTORY_BINDING")
        result=client.validate_response(bytes.fromhex(item["response_hex"]),pairing.key,req)
        receipt=client.validate_response(bytes.fromhex(item["receipt_hex"]),pairing.key,rr)
        need(receipt["state"]=="FOUND" and receipt["result"]==result,"RCV_CHILD_RECEIPT")
        answer=req["body"]["response"]
        if answer is not None:
            need(pending is not None and all(answer[k]==pending[k] for k in
                ("cycle","stage","request_sha256")) and result["state"]=="SAVED"
                and result["stage"]==pending["stage"],"RCV_CHILD_DECISION_RECEIPT")
            old.decision(answer)
            answers[pending["request_sha256"]]=answer
            pending=None
        else:need(pending is None,"RCV_CHILD_UNRESOLVED_QUESTION")
        if result["state"]=="NEED_DECISION":
            q=result["request"];key=q["request_sha256"]
            need(pending is None and key not in questions,"RCV_CHILD_QUESTION")
            questions[key]=q;pending=q
        projected.append(dict(seq=len(projected)+1,result=result))
    view=old.project_saved_hlt(projected,decisions,communication_profile=codec.PROFILE_SHA256)
    assessment=provider.recovery_assessment(state,run,child_ledger_rows)
    rows=assessment["reservations"]
    need(assessment["attempt_count_matches"] and len(rows)==len(answers)
        and {x["decision_sha256"] for x in rows}==set(answers),"RCV_CHILD_UNCOMMITTED_ACCOUNTING")
    total_i=total_o=0
    for item in rows:
        need(item["phase"]=="LEDGER_RECORDED" and item["capture"]=="RETAINED"
            and item["usage_reconciled"],"RCV_CHILD_UNCOMMITTED_ACCOUNTING")
        row=state[provider.ROOT][item["reservation_id"]]
        q=questions[item["decision_sha256"]]
        name,model,body=fixture_provider_body(state,parent,q)
        need((row["provider"],row["model"],row["request_sha256"])==
            (name,model,hashlib.sha256(body).hexdigest()),"RCV_CHILD_PROVIDER_REQUEST")
        response=row["recovery"]["response"]
        need(usage_summary(response)==child_ledger_rows[row["ledger_id"]]["usage"]
            and response.get("status")=="completed","RCV_CHILD_USAGE")
        parsed=provider.parse_model_output((gpt_text if name=="GPT" else ds_text)(response))
        template=old.trading_lab_template(q)
        payload=provider.assemble_payload(parsed,template,q,typed_analysis=q["stage"]=="ANALYSIS",
            receipt_verifier=lambda qr,claims:old.compare_hlt_analysis_claims(parent,qr,claims,view))
        need(codec.canonical(payload)==codec.canonical(answers[item["decision_sha256"]]["payload"]),
            "RCV_CHILD_ANSWER_CHANGED")
        total_i+=row["actual_input"];total_o+=row["actual_output"]
    need((run["requests"],run["input_tokens"],run["output_tokens"],run["usage_missing"])==
        (len(answers),total_i,total_o,0),"RCV_CHILD_TOTALS")
    need(len(answers)<=min(a["judgments"],a["reservations"])
        and b["judgments_used"]+len(answers)<=b["judgments_limit"]
        and b["reservations_used"]+len(answers)<=b["reservations_limit"],"RCV_CHILD_REQUEST_CAP")
    return dict(committed_judgments=len(answers),pending_request=pending,
        cumulative_tokens=b["tokens_used"]+total_i+total_o,authority="NOT_ESTABLISHED")

def rebuild_recovery_context_review(store,ledger,ledger_lock,*,parent_run_id,
        prior_parent,child_pairing,kernel_sha256,issued,expires,allowances,now):
    """Read-only reconstruction from protected local history and a trusted
    caller's independently audited Lab checkpoint. Synthetic scope only.
    No peer authentication is inferred from the descriptor, no approval or
    dispatch. The existing fresh proof and owner gates still apply.
    """
    from app import hlt_v2_provider as provider,hlt_v2_client as client
    from copy import deepcopy
    with ledger_lock:
        state=store.read()
        ledger_rows=ledger._rows()[1]
        parent=state["runs"][parent_run_id]
        jb=parent["hlt_v2_memory_binding"]["journal"]
        sid=jb["session_id"]
        consent=state[provider.EXECUTION_CONSENTS][sid]
        stop=state.get(provider.EXECUTION_STOPS,{}).get(sid)
        need(stop==dict(consent_sha256=provider.ExecutionConsent._static(consent),
            state="STOPPED",reason="REVOKED"),"RCV_CONTEXT_PARENT_STOP")
        need(prior_parent.get("state")=="CLOSED_PARENT_LOCAL_ONLY"
            and prior_parent.get("authority")=="NOT_ESTABLISHED"
            and prior_parent.get("storage_live_verification")=="NOT_BOUND"
            and prior_parent.get("storage_binding_sha256") is None,
            "RCV_CONTEXT_PEER_CHECKPOINT")
        cp=prior_parent["checkpoint"]
        need(all(cp.get(k)==jb.get(k) for k in IDENTITY),"RCV_CONTEXT_PARENT_IDENTITY")
        quota=local_budget_checkpoint(state,parent,ledger_rows)
        budget=dict(quota["budget"],reservations_limit=quota["reservations_limit"],
            reservations_used=quota["reservations_used"])
        need(prior_parent["lab_expires"]==budget["expires"],"RCV_CONTEXT_PARENT_EXPIRY")
        evidence=checkpoint_evidence(cp,common=provider.saved_common_prefix(state,parent),
            provider_lineage_sha256=quota["provider_lineage_sha256"],
            kernel_sha256=kernel_sha256,storage_binding_sha256=None,budget=budget,schema=2)
        b=provider.ExecutionConsent._binding(state,child_pairing,parent["project"])
        child=identity({k:b[k] for k in IDENTITY})
        csid=child["session_id"]
        need(all(csid not in state.get(k,{}) for k in (
            provider.EXECUTION_CONSENTS,provider.EXECUTION_LAUNCHES,provider.EXECUTION_STOPS,
            client.NAMESPACE)),"RCV_CONTEXT_CHILD_NOT_FRESH")
        # Validate the requested finite bounds without constructing an owner
        # consent. The zero digest is only a temporary validation input.
        child_authorization(evidence,child,consent_sha256="0"*64,
            issued=issued,expires=expires,allowances=allowances,now=now,
            consumed_parent_ids=frozenset(state.get(FIXTURE_CLAIMS,{})))
        need(store.read()==state and ledger._rows()[1]==ledger_rows,"RCV_CONTEXT_STALE")
        return deepcopy(dict(parent_run_id=parent_run_id,evidence=evidence,child=child,
            parent_consent_sha256=provider.ExecutionConsent._static(consent),
            prior_parent_sha256=digest("RCV01-PRIOR-PARENT-REVIEW",prior_parent),
            issued=issued,expires=expires,allowances=allowances,
            authority="NOT_ESTABLISHED",automatic_retry=False))


def recovery_consent_fixture(state,parent,evidence,child,*,issued,expires,allowances,approved=False):
    """Exact finite consent proposal bound to the original provider identity.
    Stored in the existing local Store by the controller. Test approval is
    not a real owner authorization or an installed protected vault proof.
    """
    from app import hlt_v2_provider as provider
    need(approved is True,"RCV_OWNER_CONSENT_APPROVAL")
    sid=parent["hlt_v2_memory_binding"]["journal"]["session_id"]
    original=state[provider.EXECUTION_CONSENTS][sid]
    need(original["revoked"] is True and original["policy"]==evidence["budget"]["policy"]
        and original["deadline"]==evidence["budget"]["expires"],"RCV_OWNER_CONSENT_PARENT")
    body=dict(schema=1,purpose="RCV01_FINITE_OWNER_CONSENT_FIXTURE",
        authority="NOT_ESTABLISHED",parent_use_sha256=evidence["parent_use_sha256"],
        checkpoint_evidence_sha256=digest("RCV01-CHECKPOINT-EVIDENCE-V2",evidence),
        child=identity(child),parent_consent_sha256=provider.ExecutionConsent._static(original),
        roles=original["roles"],provider_identity=original["provider_identity"],
        policy=original["policy"],issued=issued,expires=expires,allowances=allowances)
    sha=digest("RCV01-FINITE-OWNER-CONSENT-FIXTURE-V1",body)
    # The same existing finite authorization validator checks all ceilings.
    child_authorization(evidence,child,consent_sha256=sha,issued=issued,expires=expires,
        allowances=allowances,now=issued,consumed_parent_ids=frozenset())
    return dict(body=body,sha256=sha)

CONTROLLER_CLAIMS_FIXTURE="rcv01_controller_claims_fixture_v1"

class RecoveryControllerFixture:
    """Consolidated bounded data path; disposable candidate, not a grant.
    A durable intent precedes every mutation. Only authenticated readback
    clears it. Ambiguous delivery blocks repeat even after reopening.
    """
    def __init__(self,runtime,pairing,evidence,candidate,*,parent_run_id,
                 parent_ledger_rows,ledger,transport,current_proof,now,
                 fixture_approved=False,owner_consent=None,current_identity=None):
        from threading import Lock
        need(fixture_approved is True and callable(current_proof)
            and callable(transport),"RCV_CONTROLLER_APPROVAL")
        self.rt=runtime;self.pairing=pairing;self.evidence=evidence;self.candidate=candidate
        self.parent_run_id=parent_run_id;self.parent_ledger_rows=parent_ledger_rows
        self.ledger=ledger;self.transport=transport;self.proof=current_proof
        self.now=now;self.lock=Lock();self.parent_use=evidence["parent_use_sha256"]
        from copy import deepcopy
        self.owner_consent=deepcopy(owner_consent);self.current_identity=current_identity
        expected=child_authorization(evidence,candidate["child"],
            consent_sha256=candidate["consent_sha256"],issued=candidate["issued"],
            expires=candidate["expires"],allowances=candidate["allowances"],now=now(),
            consumed_parent_ids=frozenset())
        need(codec.canonical(expected)==codec.canonical(candidate),"RCV_CONTROLLER_CANDIDATE")
        need(pairing.session_id==candidate["child"]["session_id"]
            and pairing.pairing_id==candidate["child"]["pairing_id"],"RCV_CONTROLLER_BINDING")
        self.binding=digest("RCV01-CONTROLLER-FIXTURE-V1",dict(
            child=candidate["child"],parent_use_sha256=evidence["parent_use_sha256"],
            candidate_sha256=digest("RCV01-CHILD-AUTHORIZATION-V2",candidate),
            run_id=runtime.id))
        def init(state):
            run=state["runs"][runtime.id]
            need("rcv_controller_fixture" not in run and not run.get("rcv_fixture_receipts")
                and run["requests"]==0,"RCV_CONTROLLER_ALREADY_STARTED")
            expected_consent=recovery_consent_fixture(state,state["runs"][parent_run_id],evidence,
                candidate["child"],issued=candidate["issued"],expires=candidate["expires"],
                allowances=candidate["allowances"],approved=True)
            need(self.owner_consent==expected_consent and expected_consent["sha256"]==candidate["consent_sha256"],
                "RCV_OWNER_CONSENT_BINDING")
            claims=state.setdefault(CONTROLLER_CLAIMS_FIXTURE,{})
            need(type(claims) is dict and self.parent_use not in claims and len(claims)<40
                and all(type(v) is dict and v.get("child_session_id")!=pairing.session_id
                    for v in claims.values()),"RCV_CONTROLLER_PARENT_ALREADY_CLAIMED")
            claims[self.parent_use]=dict(binding=self.binding,run_id=runtime.id,
                child_session_id=pairing.session_id)
            run["rcv_controller_fixture"]=dict(binding=self.binding,pending=None,answer=None,
                consent=self.owner_consent,state="ACTIVE")
        self._current()
        runtime.store.change(init)
        runtime.data=runtime.store.read()["runs"][runtime.id]

    def _current(self):
        need(type(self.owner_consent) is dict and callable(self.current_identity)
            and self.current_identity()==self.owner_consent.get("body",{}).get("provider_identity"),
            "RCV_OWNER_CONSENT_IDENTITY")
        need(self.proof() is True and not self.rt.control.stop.is_set()
            and self.candidate["issued"]<=self.now()<self.candidate["expires"],
            "RCV_CONTROLLER_AUTHORITY")

    def _row(self,run,state=None):
        if state is not None:
            need(state.get(CONTROLLER_CLAIMS_FIXTURE,{}).get(self.parent_use)==dict(
                binding=self.binding,run_id=self.rt.id,child_session_id=self.pairing.session_id),
                "RCV_CONTROLLER_CLAIM_CHANGED")
        row=run.get("rcv_controller_fixture")
        need(exact(row,("binding","pending","answer","consent","state")) and row["binding"]==self.binding
            and row["consent"]==self.owner_consent
            and row["state"]=="ACTIVE","RCV_CONTROLLER_HOLD")
        return row

    def tick(self,request):
        from app import hlt_v2_client as client
        import secrets
        from copy import deepcopy
        need(self.lock.acquire(blocking=False),"RCV_CONTROLLER_BUSY")
        try:
            self._current()
            p=self.pairing;seq=request["seq"]
            raw=codec.sign_request(request,p.key,pairing_id=p.pairing_id,
                session_id=p.session_id,now=self.now())
            need(request["op"]=="tick","RCV_CONTROLLER_OP")
            def claim(state):
                self._current()
                run=state["runs"][self.rt.id];row=self._row(run,state)
                need(row["pending"] is None and seq==len(run.get("rcv_fixture_receipts",[]))+1
                    and seq<=self.candidate["allowances"]["mutations"],
                    "RCV_CONTROLLER_PENDING_OR_LIMIT")
                need(request["body"]["response"]==row["answer"],"RCV_CONTROLLER_ANSWER_BINDING")
                # A pending AI question must have a validated, accounted answer.
                history=run.get("rcv_fixture_receipts",[])
                if history:
                    last=history[-1]
                    prior=client.validate_response(bytes.fromhex(last["response_hex"]),p.key,last["request"])
                    need((prior["state"]=="NEED_DECISION")== (row["answer"] is not None),
                        "RCV_CONTROLLER_ANSWER_REQUIRED")
                row["pending"]=dict(seq=seq,request_sha256=codec.request_digest(request),
                    request=deepcopy(request))
                run["phase"]="tool_in_flight"
            self.rt.store.change(claim)
            self._current()
            response=self.transport(raw)
            actual=client.validate_response(response,p.key,request)
            rr=dict(v=2,kind="request",profile_sha256=codec.PROFILE_SHA256,
                pairing_id=p.pairing_id,session_id=p.session_id,
                request_id=secrets.token_hex(16),issued=self.now(),op="receipt",seq=None,
                body=dict(seq=seq,request_sha256=codec.request_digest(request)))
            self._current()
            receipt_raw=self.transport(codec.sign_request(rr,p.key,
                pairing_id=p.pairing_id,session_id=p.session_id,now=self.now()))
            receipt=client.validate_response(receipt_raw,p.key,rr)
            need(receipt["state"]=="FOUND" and receipt["result"]==actual,"RCV_CONTROLLER_RECEIPT")
            def commit(state):
                self._current()
                run=state["runs"][self.rt.id];row=self._row(run,state)
                need(row["pending"]==dict(seq=seq,request_sha256=codec.request_digest(request),
                    request=request),"RCV_CONTROLLER_INTENT_CHANGED")
                history=run.setdefault("rcv_fixture_receipts",[])
                need(len(history)==seq-1,"RCV_CONTROLLER_HISTORY_CHANGED")
                history.append(dict(request=deepcopy(request),response_hex=response.hex(),
                    receipt_request=rr,receipt_hex=receipt_raw.hex()))
                row["pending"]=None
                row["answer"]=None
                run["phase"]="checkpoint"
                run["turns"]=run["tools"]=seq
            self.rt.store.change(commit)
            self.rt.data=self.rt.store.read()["runs"][self.rt.id]
            return actual
        finally:self.lock.release()

    def decide(self,q,*,fixture_send,ledger_lock,day):
        """One controlled accounted judgment; no independent dispatch path.
        Reuse original role/request construction, authenticated history,
        existing reservation/settlement and typed receipt validation.
        """
        from app import hlt_v2_provider as provider,hlt_v2_client as client,hlt_local as old
        from app.siwc_transport import answer_text as gpt_text
        from app.deepseek_provider import answer_text as ds_text
        need(self.lock.acquire(blocking=False),"RCV_CONTROLLER_BUSY")
        try:
            self._current()
            state=self.rt.store.read();run=state["runs"][self.rt.id];row=self._row(run,state)
            need(row["pending"] is None,"RCV_CONTROLLER_PENDING_OR_LIMIT")
            parent=state["runs"][self.parent_run_id]
            lineage=child_accounting_fixture(state,parent,run,self.evidence,self.candidate,
                self.parent_ledger_rows,self.ledger._rows()[1],self.pairing,now=self.now())
            need(lineage["pending_request"]==q,"RCV_CONTROLLER_DECISION_CONTEXT")
            name,model,body=fixture_provider_body(state,parent,q)
            response=execute_first_child_fixture(self.rt,self.ledger,ledger_lock,
                self.evidence,self.candidate,parent_run_id=self.parent_run_id,
                parent_ledger_rows=self.parent_ledger_rows,pairing=self.pairing,
                now=self.now,provider_name=name,model=model,decision_sha256=q["request_sha256"],
                request_body=body,fixture_send=fixture_send,day=day,fixture_approved=True,
                verify_history=True,current_proof=self.proof)
            parsed=provider.parse_model_output((gpt_text if name=="GPT" else ds_text)(response))
            pt,pd=provider._saved_journals(state,parent)
            child=[dict(seq=len(pt)+i,result=client.validate_response(
                bytes.fromhex(x["response_hex"]),self.pairing.key,x["request"]))
                for i,x in enumerate(run["rcv_fixture_receipts"],1)]
            view=old.project_saved_hlt(pt+child,pd,communication_profile=codec.PROFILE_SHA256)
            payload=provider.assemble_payload(parsed,old.trading_lab_template(q),q,
                typed_analysis=q["stage"]=="ANALYSIS",
                receipt_verifier=lambda qr,cs:old.compare_hlt_analysis_claims(parent,qr,cs,view))
            answer=dict(cycle=q["cycle"],stage=q["stage"],request_sha256=q["request_sha256"],payload=payload)
            def retain(dst):
                self._current()
                saved=dst["runs"][self.rt.id];record=self._row(saved,dst)
                need(record["pending"] is None and record["answer"] is None
                    and saved["requests"]==run["requests"]+1,"RCV_CONTROLLER_ANSWER_STATE")
                record["answer"]=answer
            self.rt.store.change(retain)
            self.rt.data=self.rt.store.read()["runs"][self.rt.id]
            return answer
        finally:self.lock.release()

    def run_bounded_fixture(self,*,fixture_send,ledger_lock,day,
                            before_tick=lambda *_:None,after_tick=lambda *_:None,
                            after_decision=lambda *_:None,before_stop=lambda *_:None):
        """One finite synthetic continuation on the existing scheduler worker.
        No real provider transport; caller supplies artificial responses.
        Pending/unsettled operations remain durable HOLD on failure.
        """
        import secrets
        need(callable(fixture_send),"RCV_SCHEDULE_FIXTURE_SEND")
        state=self.rt.store.read();run=state["runs"][self.rt.id]
        self._row(run,state)
        need(not run.get("rcv_fixture_receipts") and run["requests"]==0,
            "RCV_SCHEDULE_ALREADY_STARTED")
        p=self.pairing
        answer=None;last=None
        for seq in range(1,self.candidate["allowances"]["mutations"]+1):
            self._current()
            self.rt.check_authority()
            self._current()
            request=dict(v=2,kind="request",profile_sha256=codec.PROFILE_SHA256,
                pairing_id=p.pairing_id,session_id=p.session_id,request_id=secrets.token_hex(16),
                issued=self.now(),op="tick",seq=seq,body={"response":answer})
            before_tick(request)
            last=self.tick(request)
            after_tick(request,last)
            answer=None
            if last["state"]=="NEED_DECISION":
                need(seq<self.candidate["allowances"]["mutations"],"RCV_SCHEDULE_NO_ANSWER_SLOT")
                q=last["request"]
                self.rt.check_authority()
                answer=self.decide(q,fixture_send=lambda raw:fixture_send(q,raw),
                    ledger_lock=ledger_lock,day=day)
                after_decision(q,answer)
            elif last["state"] in ("COMPLETE","STOPPED"):
                break
        summary=self.finish()
        before_stop(summary,last,request)
        stopped=self.stop_peer()
        return dict(summary=summary,last=last,stop=stopped)

    def stop_peer(self):
        """One signed STOP after local accounting closure. No retry."""
        from app import hlt_v2_client as client
        import secrets
        from copy import deepcopy
        need(self.lock.acquire(blocking=False),"RCV_CONTROLLER_BUSY")
        try:
            self._current()
            p=self.pairing
            req=dict(v=2,kind="request",profile_sha256=codec.PROFILE_SHA256,
                pairing_id=p.pairing_id,session_id=p.session_id,request_id=secrets.token_hex(16),
                issued=self.now(),op="stop",seq=None,body={})
            def intent(state):
                run=state["runs"][self.rt.id]
                row=run.get("rcv_controller_fixture",{})
                need(row.get("binding")==self.binding and row.get("state")=="ACCOUNTING_CLOSED"
                    and row.get("pending") is None and row.get("answer") is None
                    and "rcv_stop_review" not in run,"RCV_STOP_ALREADY_ATTEMPTED")
                run["rcv_stop_review"]=dict(state="ATTEMPTED_HOLD",request=deepcopy(req))
            self.rt.store.change(intent)
            self._current()
            raw=self.transport(codec.sign_request(req,p.key,pairing_id=p.pairing_id,
                session_id=p.session_id,now=self.now()))
            result=client.validate_response(raw,p.key,req)
            need(result["state"]=="STOPPED","RCV_STOP_UNCONFIRMED")
            def commit(state):
                run=state["runs"][self.rt.id];record=run["rcv_stop_review"]
                need(record==dict(state="ATTEMPTED_HOLD",request=req),"RCV_STOP_CHANGED")
                run["rcv_stop_review"]=dict(record,state="SIGNED_STOP_OBSERVED",response_hex=raw.hex())
            self.rt.store.change(commit)
            self.rt.data=self.rt.store.read()["runs"][self.rt.id]
            return result
        finally:self.lock.release()

    def finish(self):
        self._current()
        with self.rt.store.lock:
            state=self.rt.store.read();run=state["runs"][self.rt.id];row=self._row(run,state)
            need(row["pending"] is None and row["answer"] is None,"RCV_CONTROLLER_PENDING_OR_LIMIT")
            summary=child_accounting_fixture(state,state["runs"][self.parent_run_id],run,
                self.evidence,self.candidate,self.parent_ledger_rows,self.ledger._rows()[1],
                self.pairing,now=self.now())
            need(summary["pending_request"] is None and run.get("rcv_fixture_receipts"),
                "RCV_CONTROLLER_UNRESOLVED")
            def close(dst):
                saved=dst["runs"][self.rt.id];record=self._row(saved,dst)
                need(saved==run,"RCV_CONTROLLER_HISTORY_CHANGED")
                record["state"]="ACCOUNTING_CLOSED"
                saved["state"]="stopped"
            self.rt.store.change(close)
            self.rt.data=self.rt.store.read()["runs"][self.rt.id]
            return summary

# Same-PC authenticated local activation review. The peer consumes a
# fixed immutable command only after its independent protected approval.
# Not the normal data/control wire, and not a grant or acceptance receipt.
ACTIVATION_COMMAND_REVIEW="rcv01-activation-command-review.json"
ACTIVATION_ACK_REVIEW="rcv01-activation-ack-review.json"
ACTIVATION_COMMAND_BYTES=8192
ACTIVATION_DISPATCH_REVIEW="rcv01_activation_dispatch_review_v1"
_COMMAND_DOMAIN=b"RCV01-ACTIVATION-START-REVIEW-V1"
_ACK_DOMAIN=b"RCV01-ACTIVATION-ACK-REVIEW-V1"

def activation_command_frame(args,*,pairing,request_id,now):
    need(exact(args,("prior_parent","evidence","candidate","child_session","challenge",
        "hub_proof","lab_proof")),"RCV_ACTIVATION_ARGS")
    e=args["evidence"];c=args["candidate"];parent=e["parent_use_sha256"]
    need(_hex(request_id,32) and request_id!="0"*32,"RCV_ACTIVATION_REQUEST_ID")
    ch=_challenge_rows({FIXTURE_CHALLENGES:{parent:args["challenge"]}})[parent]
    need(ch["state"]=="ISSUED" and ch["candidate_sha256"]==digest("RCV01-CHILD-AUTHORIZATION-V2",c)
        and number(now,ch["issued"],ch["expires"]-1) and now<c["expires"],"RCV_ACTIVATION_CHALLENGE")
    child=identity(c["child"])
    need(pairing.pairing_id==child["pairing_id"] and pairing.session_id==child["session_id"],
        "RCV_ACTIVATION_PAIRING")
    for role in ("HUB","LAB"):
        verify_fixture_child_proof(args[role.lower()+"_proof"],e,c,key=pairing.key,role=role,
            challenge=ch[role.lower()+"_challenge"],now=now,consumed_parent_ids=frozenset())
    body=dict(schema=1,purpose="RCV01_ACTIVATION_START_REVIEW",child=child,
        parent_use_sha256=parent,candidate_sha256=ch["candidate_sha256"],
        consent_sha256=c["consent_sha256"],challenge_sha256=ch["record_sha256"],
        hub_proof=args["hub_proof"],lab_proof=args["lab_proof"],request_id=request_id,
        issued=now,expires=min(c["expires"],ch["expires"],now+60))
    raw=codec.canonical(dict(body=body,mac=codec._mac(_COMMAND_DOMAIN,pairing.key,body)))
    need(0<len(raw)<=ACTIVATION_COMMAND_BYTES,"RCV_ACTIVATION_FRAME")
    return raw

def _publish_review_file(base,raw,*,name,ceiling):
    """One immutable local publication; no overwrite, no fallback.
    Base is a trusted caller-selected local directory, never a wire path.
    A failed/ambiguous publish is not repaired automatically.
    """
    import os,stat,secrets
    from pathlib import Path
    base=Path(base)
    need(base.is_absolute() and base.is_dir(),"RCV_ACTIVATION_BASE")
    for path in (base,*base.parents):
        info=path.lstat()
        need(stat.S_ISDIR(info.st_mode) and not path.is_symlink()
            and not getattr(info,"st_file_attributes",0)&0x400,"RCV_ACTIVATION_BASE")
    need(type(raw) is bytes and 0<len(raw)<=ceiling,"RCV_ACTIVATION_FRAME")
    final=base/name
    tmp=base/(".rcv01-command-"+secrets.token_hex(16)+".tmp")
    # Exclusive file creation followed by fsync and no-replace atomic link.
    # Remove only the temporary publication name, never the final command.
    fd=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.link(tmp,final)
    finally:
        tmp.unlink()
    need(final.read_bytes()==raw,"RCV_ACTIVATION_READBACK")
    return hashlib.sha256(raw).hexdigest()

def publish_activation_command_file(base,raw):
    return _publish_review_file(base,raw,name=ACTIVATION_COMMAND_REVIEW,ceiling=ACTIVATION_COMMAND_BYTES)

ACTIVATION_PROPOSAL_REVIEW="rcv01-activation-proposal-review.json"
ACTIVATION_PROPOSAL_BYTES=16384
PROPOSAL_DISPATCH_REVIEW="rcv01_proposal_dispatch_review_v1"
_LOCAL_APPROVAL_REVIEW="rcv01-local-owner-approval-review.dpapi"
_PROPOSAL_DOMAIN=b"RCV01-ACTIVATION-PROPOSAL-REVIEW-V1"

def publish_activation_proposal_file(base,raw):
    return _publish_review_file(base,raw,name=ACTIVATION_PROPOSAL_REVIEW,ceiling=ACTIVATION_PROPOSAL_BYTES)

def dispatch_proposal_review(store,base,args,*,owner_consent,pairing,now,approved=False,
                             publish=publish_activation_proposal_file):
    """Publish only a non-authorizing proposal. Never a remote owner event.
    Reuse the existing one-shot durable publication and frozen START/ACK.
    """
    from copy import deepcopy
    import secrets
    need(approved is True and callable(publish),"RCV_PROPOSAL_APPROVAL")
    args=deepcopy(args);e=args["evidence"];c=args["candidate"];ch=args["challenge"]
    moment=now()
    # Reuse exact candidate/challenge/proof validation without sending START.
    activation_command_frame(args,pairing=pairing,request_id=secrets.token_hex(16),now=moment)
    need(e["storage_binding_sha256"] is None and exact(owner_consent,("body","sha256"))
        and owner_consent["sha256"]==c["consent_sha256"]
        and digest("RCV01-FINITE-OWNER-CONSENT-FIXTURE-V1",owner_consent["body"])==owner_consent["sha256"]
        and owner_consent["body"]["child"]==c["child"]
        and owner_consent["body"]["parent_use_sha256"]==e["parent_use_sha256"]
        and owner_consent["body"]["checkpoint_evidence_sha256"]==c["checkpoint_evidence_sha256"]
        and owner_consent["body"]["issued"]==c["issued"] and owner_consent["body"]["expires"]==c["expires"]
        and owner_consent["body"]["allowances"]==c["allowances"],"RCV_PROPOSAL_CONSENT")
    body=dict(schema=1,purpose="RCV01_ACTIVATION_PROPOSAL_REVIEW",child=c["child"],
        issued=moment,expires=min(c["expires"],ch["expires"],moment+60),request_id=secrets.token_hex(16),
        evidence=e,candidate=c,child_session=args["child_session"],challenge=ch,hub_consent=owner_consent)
    raw=codec.canonical(dict(body=body,mac=codec._mac(_PROPOSAL_DOMAIN,pairing.key,body)))
    need(len(raw)<=ACTIVATION_PROPOSAL_BYTES,"RCV_PROPOSAL_FRAME")
    parent=e["parent_use_sha256"];sha=hashlib.sha256(raw).hexdigest()
    row=dict(schema=1,state="ATTEMPTED_HOLD",child=c["child"],issued=moment,
        expires=body["expires"],proposal_sha256=sha,candidate_sha256=ch["candidate_sha256"],
        consent_sha256=c["consent_sha256"],authority="NOT_ESTABLISHED",automatic_retry=False)
    def claim(state):
        rows=state.setdefault(PROPOSAL_DISPATCH_REVIEW,{})
        need(type(rows) is dict and len(rows)<40 and parent not in rows
            and all(type(r) is dict and r.get("child",{}).get("session_id")!=pairing.session_id
                for r in rows.values()),"RCV_PROPOSAL_ALREADY_ATTEMPTED")
        rows[parent]=row
    store.change(claim)
    need(moment<=now()<body["expires"],"RCV_PROPOSAL_EXPIRED")
    need(publish(base,raw)==sha,"RCV_PROPOSAL_READBACK")
    def published(state):
        rows=state[PROPOSAL_DISPATCH_REVIEW]
        need(rows[parent]==row,"RCV_PROPOSAL_CHANGED")
        rows[parent]=dict(row,state="PUBLISHED_REVIEW")
        return rows[parent]
    return store.change(published)

def proposal_approval_hint(store,base,args,*,now):
    """Existence only, not consent validation; Lab alone decrypts its record.
    START still needs independently verified ACK and fresh mutual proof.
    """
    import os,stat
    from pathlib import Path
    e=args["evidence"];c=args["candidate"]
    row=store.read().get(PROPOSAL_DISPATCH_REVIEW,{}).get(e["parent_use_sha256"])
    need(type(row) is dict and row.get("state")=="PUBLISHED_REVIEW"
        and row["child"]==c["child"] and row["candidate_sha256"]==digest("RCV01-CHILD-AUTHORIZATION-V2",c)
        and row["consent_sha256"]==c["consent_sha256"],"RCV_PROPOSAL_NOT_OUTSTANDING")
    need(number(now,row["issued"],row["expires"]-1),"RCV_PROPOSAL_EXPIRED")
    base=Path(base)
    need(base.is_absolute() and base.is_dir(),"RCV_ACTIVATION_BASE")
    for p in (base,*base.parents):
        info=p.lstat()
        need(stat.S_ISDIR(info.st_mode) and not p.is_symlink()
            and not getattr(info,"st_file_attributes",0)&0x400,"RCV_ACTIVATION_BASE")
    proposal=base/ACTIVATION_PROPOSAL_REVIEW
    info=proposal.lstat()
    need(stat.S_ISREG(info.st_mode) and not proposal.is_symlink()
        and not getattr(info,"st_file_attributes",0)&0x400
        and 0<info.st_size<=ACTIVATION_PROPOSAL_BYTES,"RCV_PROPOSAL_FILE")
    with proposal.open("rb") as stream:raw=stream.read(ACTIVATION_PROPOSAL_BYTES+1)
    need(hashlib.sha256(raw).hexdigest()==row["proposal_sha256"],"RCV_PROPOSAL_CHANGED")
    approval=base/_LOCAL_APPROVAL_REVIEW
    if not os.path.lexists(approval):return False
    info=approval.lstat()
    need(stat.S_ISREG(info.st_mode) and not approval.is_symlink()
        and not getattr(info,"st_file_attributes",0)&0x400 and 0<info.st_size<=16384,
        "RCV_PROPOSAL_APPROVAL_FILE")
    return True

def dispatch_activation_review(store,base,args,*,owner_consent,pairing,now,approved=False,
                               publish=publish_activation_command_file):
    """Durable single-use attempt before local IPC publication.
    PUBLISHED_REVIEW means bytes observed, not peer acceptance or authority.
    No retry, including lost publication acknowledgement.
    """
    import secrets
    from copy import deepcopy
    need(approved is True and callable(publish),"RCV_ACTIVATION_APPROVAL")
    args=deepcopy(args);e=args["evidence"];c=args["candidate"]
    need(exact(owner_consent,("body","sha256")) and
        owner_consent["sha256"]==c["consent_sha256"]
        and digest("RCV01-FINITE-OWNER-CONSENT-FIXTURE-V1",owner_consent["body"])==owner_consent["sha256"]
        and owner_consent["body"]["child"]==c["child"]
        and owner_consent["body"]["parent_use_sha256"]==e["parent_use_sha256"]
        and owner_consent["body"]["issued"]==c["issued"]
        and owner_consent["body"]["expires"]==c["expires"]
        and owner_consent["body"]["allowances"]==c["allowances"],"RCV_ACTIVATION_CONSENT")
    moment=now()
    need(proposal_approval_hint(store,base,args,now=moment),"RCV_PROPOSAL_APPROVAL_PENDING")
    raw=activation_command_frame(args,pairing=pairing,request_id=secrets.token_hex(16),now=moment)
    sha=hashlib.sha256(raw).hexdigest();parent=e["parent_use_sha256"]
    body=codec.decode(raw,ceiling=ACTIVATION_COMMAND_BYTES)["body"]
    row=dict(schema=1,state="ATTEMPTED_HOLD",child=c["child"],issued=moment,
        expires=body["expires"],request_sha256=digest(_COMMAND_DOMAIN.decode("ascii"),body),
        command_sha256=sha,authority="NOT_ESTABLISHED",automatic_retry=False)
    def claim(state):
        rows=state.setdefault(ACTIVATION_DISPATCH_REVIEW,{})
        need(type(rows) is dict and len(rows)<40 and parent not in rows
            and all(type(r) is dict and type(r.get("child")) is dict
                and r["child"].get("session_id")!=pairing.session_id for r in rows.values()),
            "RCV_ACTIVATION_ALREADY_ATTEMPTED")
        rows[parent]=row
    store.change(claim)
    need(moment<=now()<min(c["expires"],args["challenge"]["expires"],moment+60),
        "RCV_ACTIVATION_EXPIRED")
    need(publish(base,raw)==sha,"RCV_ACTIVATION_READBACK")
    def published(state):
        rows=state[ACTIVATION_DISPATCH_REVIEW]
        need(rows[parent]==row,"RCV_ACTIVATION_DISPATCH_CHANGED")
        rows[parent]=dict(row,state="PUBLISHED_REVIEW")
        return rows[parent]
    return store.change(published)

def read_activation_review_ack(store,base,parent,*,pairing,now):
    """One bounded read-only peer observation; no polling loop or resend.
    Missing file leaves PUBLISHED_REVIEW. Invalid/expired ACK fails closed.
    Only an exact authenticated queued receipt advances the local record.
    """
    import os,stat,hmac
    from pathlib import Path
    state=store.read()
    row=state.get(ACTIVATION_DISPATCH_REVIEW,{}).get(parent)
    need(type(row) is dict and row.get("state")=="PUBLISHED_REVIEW"
        and row.get("child",{}).get("pairing_id")==pairing.pairing_id
        and row.get("child",{}).get("session_id")==pairing.session_id,
        "RCV_ACTIVATION_ACK_NOT_OUTSTANDING")
    need(number(now,row["issued"],row["expires"]-1),"RCV_ACTIVATION_EXPIRED")
    base=Path(base)
    need(base.is_absolute() and base.is_dir(),"RCV_ACTIVATION_BASE")
    for p in (base,*base.parents):
        info=p.lstat()
        need(stat.S_ISDIR(info.st_mode) and not p.is_symlink()
            and not getattr(info,"st_file_attributes",0)&0x400,"RCV_ACTIVATION_BASE")
    def read_fixed(path):
        info=path.lstat()
        need(stat.S_ISREG(info.st_mode) and not path.is_symlink()
            and not getattr(info,"st_file_attributes",0)&0x400
            and 0<info.st_size<=ACTIVATION_COMMAND_BYTES,"RCV_ACTIVATION_ACK_FILE")
        with path.open("rb") as stream:raw=stream.read(ACTIVATION_COMMAND_BYTES+1)
        need(0<len(raw)<=ACTIVATION_COMMAND_BYTES,"RCV_ACTIVATION_FRAME")
        return raw
    command=read_fixed(base/ACTIVATION_COMMAND_REVIEW)
    need(hashlib.sha256(command).hexdigest()==row["command_sha256"],"RCV_ACTIVATION_DISPATCH_CHANGED")
    path=base/ACTIVATION_ACK_REVIEW
    if not os.path.lexists(path):return None
    raw=read_fixed(path)
    value=codec.decode(raw,ceiling=ACTIVATION_COMMAND_BYTES)
    expected=dict(schema=1,purpose="RCV01_ACTIVATION_ACK_REVIEW",child=row["child"],
        parent_use_sha256=parent,request_sha256=row["request_sha256"],
        state="QUEUED_REVIEW",authority="NOT_ESTABLISHED",automatic_retry=False)
    need(exact(value,("body","mac")) and _hex(value["mac"])
        and codec.canonical(value["body"])==codec.canonical(expected)
        and hmac.compare_digest(value["mac"],codec._mac(_ACK_DOMAIN,pairing.key,expected)),
        "RCV_ACTIVATION_ACK")
    def accept(dst):
        rows=dst[ACTIVATION_DISPATCH_REVIEW]
        need(rows[parent]==row,"RCV_ACTIVATION_DISPATCH_CHANGED")
        rows[parent]=dict(row,state="QUEUED_REVIEW",ack=expected,
            ack_sha256=hashlib.sha256(raw).hexdigest())
        return rows[parent]
    return store.change(accept)

RECOVERY_CLOSURE_REVIEW="rcv01-recovery-closure-review.json"
_CLOSURE_DOMAIN=b"RCV01-RECOVERY-CLOSURE-REVIEW-V1"

def accept_recovery_closure_review(store,base,run_id,*,parent_run_id,evidence,candidate,
        parent_ledger_rows,child_ledger_rows,pairing,intent,ready_host,expected_snapshot_sha256=None):
    """Independently reconcile signed peer closure with retained Hub records.

    Historical observation only, no current authorization or second-generation
    continuation. The peer snapshot is attested by Lab; a supplied independent
    expected snapshot digest is additionally compared (used in fixed fixture).
    """
    from app import hlt_v2_provider as provider,hlt_v2_client as client
    from pathlib import Path
    import os,stat,hmac,json
    state=store.read();run=state["runs"][run_id];parent=state["runs"][parent_run_id]
    r=run.get("rcv_controller_fixture",{})
    need(r.get("state")=="ACCOUNTING_CLOSED" and r.get("pending") is None
        and r.get("answer") is None and "rcv_closure_review" not in run,
        "RCV_CLOSURE_NOT_OUTSTANDING")
    stop=run.get("rcv_stop_review")
    need(exact(stop,("state","request","response_hex")) and stop["state"]=="SIGNED_STOP_OBSERVED",
        "RCV_CLOSURE_STOP_REQUIRED")
    child=candidate["child"]
    need(pairing.pairing_id==child["pairing_id"] and pairing.session_id==child["session_id"]
        and stop["request"]["op"]=="stop"
        and stop["request"]["pairing_id"]==pairing.pairing_id
        and stop["request"]["session_id"]==pairing.session_id
        and client.validate_response(bytes.fromhex(stop["response_hex"]),pairing.key,
            stop["request"])["state"]=="STOPPED","RCV_CLOSURE_STOP_REQUIRED")
    # Recheck accounting from actual retained authenticated receipts and ledger.
    # The observation is historical, so use the original finite issue time.
    accounting=child_accounting_fixture(state,parent,run,evidence,candidate,
        parent_ledger_rows,child_ledger_rows,pairing,now=candidate["issued"])
    need(accounting["pending_request"] is None,"RCV_CLOSURE_PENDING")
    history=run["rcv_fixture_receipts"];entries=[];last=None
    for seq,x in enumerate(history,1):
        req=x["request"]
        last=client.validate_response(bytes.fromhex(x["response_hex"]),pairing.key,req)
        entries.append(dict(seq=seq,request_sha256=codec.request_digest(req),
            result_sha256=codec.journal_result_digest(last)))
    prefix=provider.common_prefix_proof(pairing_id=child["pairing_id"],session_id=child["session_id"],
        contract_sha256=child["contract_sha256"],entries=entries)
    need(last is not None and run["turns"]==run["tools"]==len(entries)
        and run["requests"]==accounting["committed_judgments"],"RCV_CLOSURE_COUNTERS")
    base=Path(base)
    need(base.is_absolute() and base.is_dir(),"RCV_ACTIVATION_BASE")
    for p in (base,*base.parents):
        info=p.lstat()
        need(stat.S_ISDIR(info.st_mode) and not p.is_symlink()
            and not getattr(info,"st_file_attributes",0)&0x400,"RCV_ACTIVATION_BASE")
    path=base/RECOVERY_CLOSURE_REVIEW
    info=path.lstat()
    need(stat.S_ISREG(info.st_mode) and not path.is_symlink()
        and not getattr(info,"st_file_attributes",0)&0x400 and 0<info.st_size<=8192,
        "RCV_CLOSURE_FILE")
    with path.open("rb") as stream:raw=stream.read(8193)
    value=codec.decode(raw,ceiling=8192)
    need(exact(value,("body","mac")) and _hex(value["mac"]),"RCV_CLOSURE_MAC")
    body=value["body"]
    need(hmac.compare_digest(value["mac"],codec._mac(_CLOSURE_DOMAIN,pairing.key,body)),
        "RCV_CLOSURE_MAC")
    snapshot_sha=body.get("snapshot_sha256")
    need(_hex(snapshot_sha) and (expected_snapshot_sha256 is None or
        expected_snapshot_sha256==snapshot_sha),"RCV_CLOSURE_SNAPSHOT")
    terminal=hashlib.sha256(json.dumps(last,sort_keys=True,ensure_ascii=True,allow_nan=False,
        separators=(",",":")).encode()).hexdigest() if last["state"] in ("COMPLETE","STOPPED") else None
    b=evidence["budget"]
    expected=dict(schema=1,purpose="RCV01_RECOVERY_CLOSURE_REVIEW",
        authority="NOT_ESTABLISHED",state="CLOSED_LOCAL_ONLY",
        parent_use_sha256=evidence["parent_use_sha256"],child=child,
        intent_sha256=intent["record_sha256"],ready_host_sha256=ready_host["record_sha256"],
        baseline_sha256=intent["baseline_sha256"],common_prefix_sha256=prefix["common_prefix_sha256"],
        snapshot_sha256=snapshot_sha,committed=len(entries),max_ticks=candidate["allowances"]["mutations"],
        cumulative_mutations=b["mutations_used"]+len(entries),
        cumulative_saved_decisions=b["judgments_used"]+accounting["committed_judgments"],
        last_state=last["state"],terminal_sha256=terminal,provider_accounting="REQUIRED",
        further_continuation="NOT_AUTHORIZED",automatic_retry=False)
    need(codec.canonical(body)==codec.canonical(expected),"RCV_CLOSURE_MISMATCH")
    result=dict(state="JOINT_CLOSURE_MATCH_REVIEW",authority="NOT_ESTABLISHED",
        further_continuation="NOT_AUTHORIZED",automatic_retry=False,
        peer_sha256=hashlib.sha256(raw).hexdigest(),peer=body,
        cumulative_tokens=accounting["cumulative_tokens"],
        snapshot_independently_matched=expected_snapshot_sha256 is not None)
    def commit(dst):
        need(dst["runs"][run_id]==run and dst["runs"][parent_run_id]==parent,
            "RCV_CLOSURE_CHANGED")
        dst["runs"][run_id]["rcv_closure_review"]=result
    store.change(commit)
    return result

class RecoveryActivationReview:
    """Bounded owner-loop activation, reusing the frozen IPC contract.
    Each poll observes one phase; only the initial proposal and the approved
    START write. No retry after failure, no automatic restart or provider grant.
    """
    def __init__(self,store,base,args,*,owner_consent,pairing,now,
                 context_reader=None,publish_proposal=publish_activation_proposal_file,
                 publish_start=publish_activation_command_file):
        from copy import deepcopy
        import threading
        self.store=store;self.base=base;self.args=deepcopy(args)
        self.consent=deepcopy(owner_consent);self.pairing=pairing;self.now=now
        self.context_reader=context_reader
        self.publish_proposal=publish_proposal;self.publish_start=publish_start
        self.parent=self.args["evidence"]["parent_use_sha256"]
        self.thread=threading.get_ident();self.state="NEW";self.error=None
        self.proposal=None;self.command=None;self.ack=None

    def _owner(self):
        import threading
        need(threading.get_ident()==self.thread,"RCV_ACTIVATION_OWNER_THREAD")

    def _options(self):
        return dict(owner_consent=self.consent,pairing=self.pairing,now=self.now,approved=True)

    def validate_context(self):
        """Rebuild from the trusted source immediately before each write.
        A confirmation or a previously constructed candidate is not freshness.
        """
        self._owner()
        need(callable(self.context_reader),"RCV_CONTEXT_READER_REQUIRED")
        fresh=self.context_reader()
        c=self.args["candidate"]
        need(fresh.get("evidence")==self.args["evidence"]
            and fresh.get("child")==c["child"]
            and fresh.get("issued")==c["issued"] and fresh.get("expires")==c["expires"]
            and fresh.get("allowances")==c["allowances"]
            and fresh.get("parent_consent_sha256")==self.consent["body"]["parent_consent_sha256"]
            and fresh.get("prior_parent_sha256")==digest("RCV01-PRIOR-PARENT-REVIEW",self.args["prior_parent"])
            and fresh.get("authority")=="NOT_ESTABLISHED"
            and fresh.get("automatic_retry") is False,"RCV_CONTEXT_CHANGED")
        return True

    def begin(self,*,approved=False):
        self._owner()
        need(approved is True and self.state=="NEW","RCV_ACTIVATION_APPROVAL")
        self.validate_context()
        self.state="HOLD_REVIEW"
        try:
            self.proposal=dispatch_proposal_review(self.store,self.base,self.args,
                publish=self.publish_proposal,**self._options())
            self.state="WAITING_OWNER"
        except Exception:
            self.error="PROPOSAL_UNCERTAIN"
            raise
        return self.state

    def poll(self):
        self._owner()
        if self.state=="RUNNING_REVIEW":
            with self.scheduler.lock:
                active=self.scheduled_controller.rt.id in self.scheduler.jobs
            if not active:
                if self.worker_result is None:
                    self.state="HOLD_REVIEW";self.error="SCHEDULE_UNCERTAIN"
                else:self.state="WAITING_CLOSURE"
            return self.state
        if self.state not in ("WAITING_OWNER","WAITING_ACK"):return self.state
        try:
            if self.state=="WAITING_OWNER":
                if not proposal_approval_hint(self.store,self.base,self.args,now=self.now()):
                    return self.state
                self.validate_context()
                self.command=dispatch_activation_review(self.store,self.base,self.args,
                    publish=self.publish_start,**self._options())
                self.state="WAITING_ACK"
            else:
                ack=read_activation_review_ack(self.store,self.base,self.parent,
                    pairing=self.pairing,now=self.now())
                if ack is not None:
                    self.ack=ack;self.state="QUEUED_REVIEW"
        except Exception:
            self.error="ACTIVATION_UNCERTAIN";self.state="HOLD_REVIEW"
        return self.state

    def cancel(self):
        self._owner()
        if self.state not in ("CLOSED_REVIEW","HOLD_REVIEW"):
            if self.state=="RUNNING_REVIEW":
                self.scheduler.stop(self.scheduled_controller.rt.id)
            self.state="HOLD_REVIEW";self.error="LOCAL_CANCEL_NOT_REMOTE_STOP"
        return self.state

    def submit_fixture(self,scheduler,controller,*,fixture_send,ledger_lock,day,
                       before_tick=lambda *_:None,after_tick=lambda *_:None,
                       after_decision=lambda *_:None,before_stop=lambda *_:None,approved=False):
        """Bind one accepted activation to the existing finite scheduler.
        No real model transport or generic resume.
        """
        self._owner()
        need(approved is True and self.state=="QUEUED_REVIEW"
            and not hasattr(self,"scheduled_controller")
            and controller.parent_use==self.parent
            and controller.candidate==self.args["candidate"]
            and controller.pairing==self.pairing,"RCV_SCHEDULE_BINDING")
        self.scheduled_controller=controller
        self.scheduler=scheduler;self.worker_result=None
        self.worker_error=None;self.state="RUNNING_REVIEW"
        def work():
            try:
                self.worker_result=controller.run_bounded_fixture(fixture_send=fixture_send,
                    ledger_lock=ledger_lock,day=day,before_tick=before_tick,after_tick=after_tick,
                    after_decision=after_decision,before_stop=before_stop)
            except Exception as exc:
                self.worker_error=exc
                raise
        try:scheduler.submit(controller.rt,work,root=str(self.base))
        except Exception:
            self.state="HOLD_REVIEW";self.error="SCHEDULE_UNCERTAIN";raise
        return self.state

    def accept_closed(self,run_id,*,account_store):
        self._owner()
        need(self.state=="WAITING_CLOSURE","RCV_ACTIVATION_NOT_QUEUED")
        row=account_store.read().get("runs",{}).get(run_id,{})
        close=row.get("rcv_closure_review",{})
        need(run_id==self.scheduled_controller.rt.id and account_store is self.scheduled_controller.rt.store
            and close.get("state")=="JOINT_CLOSURE_MATCH_REVIEW"
            and close.get("peer",{}).get("parent_use_sha256")==self.parent
            and close.get("peer",{}).get("child")==self.args["candidate"]["child"]
            and close.get("authority")=="NOT_ESTABLISHED","RCV_ACTIVATION_CLOSURE_REQUIRED")
        # Keep the dispatch Store's restart gate bound to the independently
        # reconciled account Store record. Failure leaves the review held.
        def remember(state):
            p=state.get(PROPOSAL_DISPATCH_REVIEW,{}).get(self.parent,{})
            a=state.get(ACTIVATION_DISPATCH_REVIEW,{}).get(self.parent,{})
            need(p.get("state")=="PUBLISHED_REVIEW" and a.get("state")=="QUEUED_REVIEW"
                and p.get("child")==a.get("child")==self.args["candidate"]["child"]
                and all(_hex(x) for x in (p.get("proposal_sha256"),a.get("command_sha256"),
                    a.get("ack_sha256"),close.get("peer_sha256")))
                and close.get("snapshot_independently_matched") is True,
                "RCV_DESKTOP_CLOSURE_BINDING")
            rows=state.setdefault("rcv01_desktop_closure_review_v1",{})
            need(self.parent not in rows,"RCV_DESKTOP_CLOSURE_ALREADY_RECORDED")
            rows[self.parent]=dict(state="CLOSED_REVIEW",child=p["child"],
                proposal_sha256=p["proposal_sha256"],command_sha256=a["command_sha256"],
                ack_sha256=a["ack_sha256"],closure_sha256=digest("RCV01-DESKTOP-CLOSURE-REVIEW",close),
                authority="NOT_ESTABLISHED",automatic_retry=False)
            return rows[self.parent]
        try:
            saved=self.store.change(remember)
            need(self.store.read().get("rcv01_desktop_closure_review_v1",{}).get(self.parent)==saved,
                "RCV_DESKTOP_CLOSURE_READBACK")
        except Exception:
            self.state="HOLD_REVIEW";self.error="CLOSURE_SAVE_UNCERTAIN";raise
        self.state="CLOSED_REVIEW"
        return self.state

    def status(self):
        return dict(state=self.state,authority="NOT_ESTABLISHED",
            automatic_retry=False,error=self.error)
