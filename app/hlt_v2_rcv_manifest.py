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

def remaining(b):
    keys=("policy","issued","expires","unknown_liability")+tuple(
        k+s for k in COUNTS for s in ("_limit","_used"))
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
    return out

def checkpoint_evidence(cp,*,common,provider_lineage_sha256,kernel_sha256,storage_binding_sha256,budget):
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
    rem=remaining(budget)
    need(number(cp.get("saved_decisions"),0,10)
         and number(cp.get("original_mutation_limit"),1,40)
         and budget["mutations_used"]==common["committed"]
         and budget["mutations_limit"]==cp.get("original_mutation_limit")
         and budget["judgments_used"]>=cp["saved_decisions"],"RCV_MANIFEST_CUMULATIVE")
    return dict(schema=1,purpose="RCV01_FIXED_SYNTHETIC_CHECKPOINT",
        parent=parent,parent_use_sha256=digest("RCV01-PARENT-CONSUMPTION-V1",parent),
        checkpoint_sha256=digest("RCV01-LOCAL-CHECKPOINT-V1",cp),
        common=dict(common),kernel_sha256=kernel_sha256,storage_binding_sha256=storage_binding_sha256,
        provider_lineage_sha256=provider_lineage_sha256,budget=dict(budget),remaining=rem)

def child_authorization(e,child,*,consent_sha256,issued,expires,allowances,now,consumed_parent_ids):
    # Local candidate only. No signature, registry write, or authority.
    need(exact(e,("schema","purpose","parent","parent_use_sha256","checkpoint_sha256","common",
        "kernel_sha256","storage_binding_sha256","provider_lineage_sha256","budget","remaining"))
        and type(e["schema"]) is int and e["schema"]==1
        and e["purpose"]=="RCV01_FIXED_SYNTHETIC_CHECKPOINT","RCV_MANIFEST_EVIDENCE_SHAPE")
    p=identity(e["parent"]); c=identity(child)
    need(all(c[k]!=p[k] for k in IDENTITY[1:]),"RCV_MANIFEST_FRESH_CHILD")
    parent_use=digest("RCV01-PARENT-CONSUMPTION-V1",p)
    need(e["parent_use_sha256"]==parent_use,"RCV_MANIFEST_PARENT_USE")
    need(type(consumed_parent_ids) is frozenset and all(_hex(x) for x in consumed_parent_ids),
         "RCV_MANIFEST_CLAIMS")
    need(parent_use not in consumed_parent_ids,"RCV_MANIFEST_PARENT_CONSUMED")
    b=e["budget"]; rem=remaining(b)
    need(exact(e["remaining"],COUNTS) and all(type(e["remaining"][k]) is int and
        e["remaining"][k]==rem[k] for k in COUNTS),"RCV_MANIFEST_REMAINING")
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
    need(exact(allowances,COUNTS) and all(number(allowances[k],1,rem[k]) for k in COUNTS),
        "RCV_MANIFEST_EXHAUSTED_OR_EXPANDED")
    return dict(schema=1,purpose="RCV01_CHILD_AUTHORIZATION_CANDIDATE",parent_use_sha256=parent_use,
        checkpoint_evidence_sha256=digest("RCV01-CHECKPOINT-EVIDENCE-V1",e),child=c,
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
            child_candidate_sha256=digest("RCV01-CHILD-AUTHORIZATION-V1",candidate))
        row["record_sha256"]=digest("RCV01-FIXTURE-CLAIM-V1",row)
        rows[key]=row
        return dict(row,authority="NOT_ESTABLISHED")
    return store.change(tx)
