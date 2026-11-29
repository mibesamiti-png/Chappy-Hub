"""Serialized transactions over the existing encrypted vault; no plaintext secrets."""
from copy import deepcopy
import threading

_guard = threading.Lock()
_locks = {}

def vault_lock(vault):
    key = str(getattr(vault, 'path', id(vault)))
    with _guard:
        return _locks.setdefault(key, threading.RLock())

class Store:
    def __init__(self, vault):
        self.vault = vault
        self.lock = vault_lock(vault)

    def read(self):
        with self.lock:
            return deepcopy(self.vault.load())

    def change(self, action):
        with self.lock:
            state = self.vault.load()
            result = action(state)
            self.vault.save(state)
            return deepcopy(result)


    def save_draft(self,account,cid,content):
        """Compare against durable state under the existing vault lock."""
        with self.lock:
            state=self.vault.load()
            drafts=state.get('drafts',{}).get(account,{})
            if cid in drafts and drafts[cid]==content:return False
            state.setdefault('drafts',{}).setdefault(account,{})[cid]=content
            self.vault.save(state)
            return True


HLT_MEMORY_SOURCE="HLT_FIXED_SYNTHETIC_RECEIPT"
GRID_MEMORY_SOURCE="HUB_FIXED_GRID_RECEIPT"
MEMORY_UNITS=("bars","minutes","synthetic_volume_units","cells")
GRID_FIELDS=("occupied_cells","overlap_cells","grid_cells")


class LocalKnowledge:
    """Versioned, local-only knowledge in the existing Store.

    Scope is an explicitly registered local project, not an authorization.
    A trusted installed source adapter supplies typed facts, never AI text.
    No provider-facing read path or cross-project search.
    """
    def __init__(self, store, project):
        from app.siwc_protocol import ProtocolError
        if type(project) is not str or not project:
            raise ProtocolError("KNOWLEDGE_SCOPE")
        self.store=store
        self.project=project

    def _rows(self, state, create=False):
        from app.siwc_protocol import ProtocolError
        if self.project not in state.get("projects",{}):
            raise ProtocolError("KNOWLEDGE_SCOPE")
        root=state.setdefault("local_knowledge_v1",{}) if create else state.get("local_knowledge_v1",{})
        if type(root) is not dict:raise ProtocolError("KNOWLEDGE_FORMAT")
        rows=root.setdefault(self.project,{}) if create else root.get(self.project,{})
        if type(rows) is not dict:raise ProtocolError("KNOWLEDGE_FORMAT")
        return rows

    @staticmethod
    def _digest(value):
        import hashlib,json
        return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,
            allow_nan=False,separators=(",",":")).encode("utf-8")).hexdigest()

    @staticmethod
    def _hex(value):
        import re
        return type(value) is str and re.fullmatch("[0-9a-f]{64}",value) is not None

    def _validate_fact(self,fact):
        from app.siwc_protocol import ProtocolError
        import re
        if (type(fact) is not dict or set(fact)!={"source","run_id","result_sha256","field","value","unit"}
                or fact["source"] not in (HLT_MEMORY_SOURCE,GRID_MEMORY_SOURCE)
                or type(fact["run_id"]) is not str or re.fullmatch("[0-9a-f]{32}",fact["run_id"]) is None
                or not self._hex(fact["result_sha256"])
                or type(fact["field"]) is not str or re.fullmatch("[a-z][a-z0-9_]{0,63}",fact["field"]) is None
                or type(fact["value"]) is not int or not 0<=fact["value"]<=2**63-1
                or (fact["source"]==HLT_MEMORY_SOURCE and fact["unit"] not in MEMORY_UNITS[:3])
                or (fact["source"]==GRID_MEMORY_SOURCE and
                    (fact["field"] not in GRID_FIELDS or fact["unit"]!="cells"))):
            raise ProtocolError("KNOWLEDGE_FACT")

    def _id(self,fact):
        return self._digest({"project":self.project,**{k:fact[k] for k in
            ("source","run_id","result_sha256","field")}})

    def _history(self, rows, key):
        from app.siwc_protocol import ProtocolError
        history=rows.get(key)
        if type(history) is not list or not 1<=len(history)<=64:
            raise ProtocolError("KNOWLEDGE_HISTORY")
        previous=None
        for index,row in enumerate(history,1):
            if (type(row) is not dict or set(row)!={"revision","previous","status","fact","sha256"}
                    or type(row["revision"]) is not int or row["revision"]!=index
                    or row["previous"]!=previous or row["status"] not in ("ACTIVE","DISABLED")
                    or row["sha256"]!=self._digest({k:v for k,v in row.items() if k!="sha256"})):
                raise ProtocolError("KNOWLEDGE_HISTORY")
            self._validate_fact(row["fact"])
            if self._id(row["fact"])!=key or row["fact"]!=history[0]["fact"]:
                raise ProtocolError("KNOWLEDGE_HISTORY")
            if row["status"]!=("ACTIVE" if index==1 else "DISABLED") or index>2:
                raise ProtocolError("KNOWLEDGE_HISTORY")
            previous=row["sha256"]
        return history

    def capture(self, source_adapter):
        """Trusted local code only. Adapter reads the same transaction snapshot.

        Append exact evidence facts once; never resurrect a disabled entry.
        The adapter must validate actual source evidence; no model-supplied adapter.
        """
        from app.siwc_protocol import ProtocolError
        def action(state):
            rows=self._rows(state,create=True)
            facts=source_adapter(state,self.project)
            if type(facts) is not list or len(facts)>128:
                raise ProtocolError("KNOWLEDGE_BATCH")
            ids=[]
            for fact in facts:
                self._validate_fact(fact);key=self._id(fact)
                if key in rows:
                    if self._history(rows,key)[-1]["fact"]!=fact:
                        raise ProtocolError("KNOWLEDGE_CONFLICT")
                else:
                    if len(rows)>=2048:raise ProtocolError("KNOWLEDGE_CAPACITY")
                    row={"revision":1,"previous":None,"status":"ACTIVE","fact":deepcopy(fact)}
                    row["sha256"]=self._digest(row);rows[key]=[row]
                if key not in ids:ids.append(key)
            return ids
        return self.store.change(action)

    def disable(self,key,expected_sha256):
        """Explicit local correction-by-invalidation; old evidence retained."""
        from app.siwc_protocol import ProtocolError
        def action(state):
            history=self._history(self._rows(state),key);last=history[-1]
            if last["sha256"]!=expected_sha256 or last["status"]!="ACTIVE":
                raise ProtocolError("KNOWLEDGE_STALE")
            row={"revision":2,"previous":last["sha256"],"status":"DISABLED","fact":deepcopy(last["fact"])}
            row["sha256"]=self._digest(row);history.append(row)
            return row["sha256"]
        return self.store.change(action)

    def inspect(self, source_adapter):
        """Read-only revalidation against saved evidence; fail closed if unavailable.

        A digest is an identity/integrity check, not independent scientific proof.
        No automatic egress, authority, or assumption that an old fact is current.
        """
        return self._inspect(self.store.read(),source_adapter)

    def _inspect(self,state,source_adapter,selected=None):
        rows=self._rows(state)
        out=[];sources={}
        for key in sorted(rows) if selected is None else selected:
            if key not in rows:continue
            h=self._history(rows,key);last=h[-1];fact=last["fact"]
            status="DISABLED"
            if last["status"]=="ACTIVE":
                try:
                    rid=fact["run_id"]
                    source_key=(fact["source"],rid)
                    if source_key not in sources:
                        if isinstance(source_adapter,MemorySourceRouter):
                            sources[source_key]=source_adapter.facts_for(fact["source"],state,self.project,rid)
                        else:
                            sources[source_key]=source_adapter(state,self.project,rid)
                    source=sources[source_key]
                    status="RECEIPT_BOUND" if fact in source else "EVIDENCE_UNAVAILABLE_OR_CHANGED"
                except (ValueError,KeyError,TypeError):
                    status="EVIDENCE_UNAVAILABLE_OR_CHANGED"
                except Exception as exc:
                    from app.siwc_protocol import ProtocolError
                    if not isinstance(exc,ProtocolError):raise
                    status="EVIDENCE_UNAVAILABLE_OR_CHANGED"
            out.append({"id":key,"project":self.project,"history":h,"verification":status,
                        "classification":"LOCAL_ONLY","authority":"NOT_ESTABLISHED",
                        "external_egress":"NOT_AUTHORIZED"})
        return out


    def find(self, source_adapter, *, field=None, limit=32):
        """Local bounded exact-field retrieval, only currently receipt-bound facts."""
        from app.siwc_protocol import ProtocolError
        import re
        if (field is not None and (type(field) is not str or
                re.fullmatch("[a-z][a-z0-9_]{0,63}",field) is None)) or type(limit) is not int or not 1<=limit<=128:
            raise ProtocolError("KNOWLEDGE_QUERY")
        matches=[]
        for row in self.inspect(source_adapter):
            fact=row["history"][-1]["fact"]
            if row["verification"]=="RECEIPT_BOUND" and (field is None or fact["field"]==field):
                matches.append({"id":row["id"],"fact":fact,"verification":row["verification"],
                    "classification":"LOCAL_ONLY","external_egress":"NOT_AUTHORIZED",
                    "authority":"NOT_ESTABLISHED"})
        return {"items":matches[:limit],"total":len(matches),"truncated":len(matches)>limit}


    def compare_claim(self, source_adapter, *, knowledge_id, expected_revision, field, value, unit):
        """M5: compare one typed claim to one currently validated saved fact.

        Only a trusted local adapter can validate the source. A match verifies
        this value/unit/field, not the AI, method, interpretation or permission.
        No write, retry, computation, model call or automatic claim correction.
        """
        state=self.store.read()
        return self._compare_claim({x["id"]:x for x in self._inspect(state,source_adapter)},
            knowledge_id=knowledge_id,expected_revision=expected_revision,field=field,value=value,unit=unit)

    def _compare_claim(self, rows, *, knowledge_id, expected_revision, field, value, unit):
        from app.siwc_protocol import ProtocolError
        import re
        if (not self._hex(knowledge_id) or not self._hex(expected_revision)
                or type(field) is not str or re.fullmatch("[a-z][a-z0-9_]{0,63}",field) is None
                or type(value) is not int or not 0<=value<=2**63-1
                or type(unit) is not str or unit not in MEMORY_UNITS):
            raise ProtocolError("CLAIM_FORMAT")
        result={"status":"UNKNOWN","reason":"EVIDENCE_NOT_FOUND",
                "claim":{"field":field,"value":value,"unit":unit},
                "knowledge_id":knowledge_id,"expected_revision":expected_revision,
                "observed":None,"classification":"LOCAL_ONLY","external_egress":"NOT_AUTHORIZED",
                "authority":"NOT_ESTABLISHED","interpretation":"NOT_VERIFIED"}
        row=rows.get(knowledge_id)
        if row is None:return result
        last=row["history"][-1]
        if last["sha256"]!=expected_revision:
            result["reason"]="STALE_REVISION";return result
        if row["verification"]!="RECEIPT_BOUND":
            result["reason"]=row["verification"];return result
        fact=last["fact"]
        if field!=fact["field"]:
            result["reason"]="FIELD_MISMATCH";return result
        result["observed"]=deepcopy(fact)
        if unit!=fact["unit"]:
            result.update(status="UNIT_MISMATCH",reason="DIFFERENT_UNITS")
        elif value!=fact["value"]:
            result.update(status="VALUE_MISMATCH",reason="DIFFERENT_VALUES")
        else:
            result.update(status="MATCH",reason="EXACT_TYPED_VALUE")
        return result


class LocalFailure:
    """M3 typed mismatch lessons. Initial source: synthetic assertion only.

    No extraction from natural-language responses or attribution to a real AI.
    Existing LocalKnowledge verifies evidence in the same Store transaction.
    """
    def __init__(self, store, project):
        self.knowledge=LocalKnowledge(store,project)
        self.store=store
        self.project=project

    def _rows(self,state,create=False):
        from app.siwc_protocol import ProtocolError
        self.knowledge._rows(state)
        root=state.setdefault("local_failures_v1",{}) if create else state.get("local_failures_v1",{})
        if type(root) is not dict:raise ProtocolError("FAILURE_FORMAT")
        rows=root.setdefault(self.project,{}) if create else root.get(self.project,{})
        if type(rows) is not dict:raise ProtocolError("FAILURE_FORMAT")
        return rows

    def _validate(self,row,key):
        from app.siwc_protocol import ProtocolError
        k=self.knowledge
        if (type(row) is not dict or set(row)!={"schema","project","event","event_sha256","disabled"}
                or type(row["schema"]) is not int or row["schema"]!=1
                or row["project"]!=self.project or type(row["event"]) is not dict):
            raise ProtocolError("FAILURE_FORMAT")
        e=row["event"]
        if (set(e)!={"origin","knowledge_id","knowledge_revision","observed","asserted_value",
                    "asserted_unit","finding","cause","prevention","scope"}
                or e["origin"]!="SYNTHETIC_ASSERTION" or not k._hex(e["knowledge_id"])
                or not k._hex(e["knowledge_revision"]) or type(e["asserted_value"]) is not int
                or not 0<=e["asserted_value"]<=2**63-1
                or e["finding"]!="VALUE_MISMATCH" or e["cause"]!="UNDETERMINED"
                or e["prevention"]!="COMPARE_TYPED_VALUE_WITH_RECEIPT"
                or e["scope"]!="SAME_FIELD_UNIT_AND_EVIDENCE"):
            raise ProtocolError("FAILURE_EVENT")
        k._validate_fact(e["observed"])
        if (e["knowledge_id"]!=k._id(e["observed"]) or e["asserted_unit"]!=e["observed"]["unit"]
                or e["asserted_value"]==e["observed"]["value"]
                or row["event_sha256"]!=k._digest(e)
                or key!=k._digest({"project":self.project,"event":e})):
            raise ProtocolError("FAILURE_EVENT")
        disabled=row["disabled"]
        if disabled is not None and disabled!={"previous":row["event_sha256"],
                "sha256":k._digest({"previous":row["event_sha256"],"status":"DISABLED"})}:
            raise ProtocolError("FAILURE_HISTORY")
        return e

    def record_synthetic_mismatch(self,source_adapter,*,knowledge_id,expected_revision,value,unit):
        from app.siwc_protocol import ProtocolError
        k=self.knowledge
        if not k._hex(knowledge_id) or not k._hex(expected_revision) or type(value) is not int or not 0<=value<=2**63-1:
            raise ProtocolError("FAILURE_ASSERTION")
        def action(state):
            found=next((x for x in k._inspect(state,source_adapter) if x["id"]==knowledge_id),None)
            if found is None or found["verification"]!="RECEIPT_BOUND" or found["history"][-1]["sha256"]!=expected_revision:
                raise ProtocolError("FAILURE_EVIDENCE")
            fact=found["history"][-1]["fact"]
            if unit!=fact["unit"]:raise ProtocolError("FAILURE_UNIT")
            if value==fact["value"]:return {"status":"MATCH","id":None}
            event={"origin":"SYNTHETIC_ASSERTION","knowledge_id":knowledge_id,
                "knowledge_revision":expected_revision,"observed":deepcopy(fact),
                "asserted_value":value,"asserted_unit":unit,"finding":"VALUE_MISMATCH",
                "cause":"UNDETERMINED","prevention":"COMPARE_TYPED_VALUE_WITH_RECEIPT",
                "scope":"SAME_FIELD_UNIT_AND_EVIDENCE"}
            key=k._digest({"project":self.project,"event":event})
            rows=self._rows(state,create=True)
            if key in rows:
                self._validate(rows[key],key)
                return {"status":"DISABLED" if rows[key]["disabled"] is not None else "EXISTING","id":key}
            if len(rows)>=2048:raise ProtocolError("FAILURE_CAPACITY")
            rows[key]={"schema":1,"project":self.project,"event":event,"event_sha256":k._digest(event),"disabled":None}
            return {"status":"RECORDED","id":key}
        return self.store.change(action)

    def disable(self,key,expected_sha256):
        from app.siwc_protocol import ProtocolError
        k=self.knowledge
        def action(state):
            row=self._rows(state).get(key);self._validate(row,key)
            if row["event_sha256"]!=expected_sha256 or row["disabled"] is not None:
                raise ProtocolError("FAILURE_STALE")
            row["disabled"]={"previous":expected_sha256,
                "sha256":k._digest({"previous":expected_sha256,"status":"DISABLED"})}
        self.store.change(action)

    def inspect(self,source_adapter):
        state=self.store.read()
        knowledge={x["id"]:x for x in self.knowledge._inspect(state,source_adapter)}
        return self._inspect(state,knowledge)

    def _inspect(self,state,knowledge,selected=None):
        rows=self._rows(state)
        out=[]
        for key in sorted(rows) if selected is None else selected:
            if key not in rows:continue
            row=rows[key];event=self._validate(row,key)
            fact=knowledge.get(event["knowledge_id"])
            status="DISABLED" if row["disabled"] is not None else "EVIDENCE_UNAVAILABLE_OR_CHANGED"
            if status!="DISABLED" and fact and fact["verification"]=="RECEIPT_BOUND" and (
                    fact["history"][-1]["sha256"]==event["knowledge_revision"]
                    and fact["history"][-1]["fact"]==event["observed"]):
                status="RECEIPT_BOUND_MISMATCH"
            out.append({"id":key,"record":row,"verification":status,"classification":"LOCAL_ONLY",
                        "external_egress":"NOT_AUTHORIZED","authority":"NOT_ESTABLISHED"})
        return out


class LocalPolicy:
    """M4 initial local-only typed preferences, not grants or instructions.

    Trusted application callers alone may record explicit owner selections.
    Inferred suggestions have a separate slot and can never become owner choices.
    No prompt injection, arbitrary text, permission or runtime integration.
    """
    OPTIONS = {
        "development_priority": ("COMPLETE_FIRST", "EXPLORE_FIRST"),
        "verification_style": ("EVIDENCE_FIRST", "EXPLORATORY"),
        "optimization_style": ("MEASURE_FIRST", "DEFER_UNTIL_NEEDED"),
    }

    def __init__(self, store, account, project):
        from app.siwc_protocol import ProtocolError
        if any(type(x) is not str or not x or len(x)>128 for x in (account,project)):
            raise ProtocolError("POLICY_SCOPE")
        self.store,self.account,self.project=store,account,project

    def _rows(self,state,create=False):
        from app.siwc_protocol import ProtocolError
        books=state.get("books",{})
        if (type(books) is not dict or self.account not in books
                or type(books[self.account]) is not dict
                or self.project not in state.get("projects",{})):
            raise ProtocolError("POLICY_SCOPE")
        node=state
        for key in ("local_policy_v1",self.account,self.project):
            node=node.setdefault(key,{}) if create else node.get(key,{})
            if type(node) is not dict:raise ProtocolError("POLICY_FORMAT")
        return node

    def _history(self,rows,key,origin):
        from app.siwc_protocol import ProtocolError
        if key not in self.OPTIONS or origin not in ("OWNER_SELECTION","INFERRED_SUGGESTION"):
            raise ProtocolError("POLICY_KEY")
        history=rows.get(origin+":"+key,[])
        if type(history) is not list or len(history)>64:raise ProtocolError("POLICY_HISTORY")
        prev=None
        for n,row in enumerate(history,1):
            if (type(row) is not dict or set(row)!={"account","project","key","origin","value","status","revision","previous","sha256"}
                    or row["account"]!=self.account or row["project"]!=self.project
                    or row["key"]!=key or row["origin"]!=origin
                    or row["value"] not in self.OPTIONS[key]
                    or type(row["revision"]) is not int or row["revision"]!=n
                    or row["previous"]!=prev or row["status"] not in ("ACTIVE","DISABLED")
                    or (row["status"]=="DISABLED" and (n==1 or history[n-2]["status"]!="ACTIVE"
                        or history[n-2]["value"]!=row["value"]))
                    or row["sha256"]!=LocalKnowledge._digest({k:v for k,v in row.items() if k!="sha256"})):
                raise ProtocolError("POLICY_HISTORY")
            prev=row["sha256"]
        return history

    def _append(self,key,value,origin,expected_revision,disable=False):
        from app.siwc_protocol import ProtocolError
        if type(key) is not str or key not in self.OPTIONS or (not disable and value not in self.OPTIONS[key]):
            raise ProtocolError("POLICY_VALUE")
        def action(state):
            rows=self._rows(state,True);history=self._history(rows,key,origin)
            last=history[-1] if history else None
            if expected_revision!=(last["sha256"] if last else None):
                raise ProtocolError("POLICY_STALE")
            if disable and (last is None or last["status"]!="ACTIVE"):
                raise ProtocolError("POLICY_STALE")
            if not disable and last and last["status"]=="ACTIVE" and last["value"]==value:
                return last["sha256"]
            if len(history)>=64:raise ProtocolError("POLICY_CAPACITY")
            row={"account":self.account,"project":self.project,"key":key,"origin":origin,
                "value":last["value"] if disable else value,"status":"DISABLED" if disable else "ACTIVE",
                "revision":len(history)+1,"previous":expected_revision}
            row["sha256"]=LocalKnowledge._digest(row)
            rows.setdefault(origin+":"+key,[]).append(row)
            return row["sha256"]
        return self.store.change(action)

    def record_owner_selection(self,key,value,*,expected_revision):
        """Only trusted owner-facing application code; never expose as a model tool."""
        return self._append(key,value,"OWNER_SELECTION",expected_revision)

    def record_inferred_suggestion(self,key,value,*,expected_revision):
        return self._append(key,value,"INFERRED_SUGGESTION",expected_revision)

    def disable(self,key,origin,*,expected_revision):
        return self._append(key,None,origin,expected_revision,True)

    def inspect(self):
        rows=self._rows(self.store.read());out=[]
        for key in sorted(self.OPTIONS):
            for origin in ("OWNER_SELECTION","INFERRED_SUGGESTION"):
                history=self._history(rows,key,origin)
                if history:
                    out.append({"history":history,"classification":"LOCAL_ONLY",
                        "authority":"NOT_ESTABLISHED","external_egress":"NOT_AUTHORIZED"})
        return out


def preview_memory_context(store, source_adapter, *, account, project, conversation, knowledge_ids,
                           failure_ids=None, claims=None):
    """M6 initial local preview; no provider transport or permission grant.

    Explicit IDs only. Existing account conversation must point to project.
    Project evidence stays local; inferred policy is never an owner directive.
    One snapshot, no arbitrary text, no external output or automatic lookup.
    """
    from app.siwc_protocol import ProtocolError
    failure_ids=[] if failure_ids is None else failure_ids
    claims=[] if claims is None else claims
    if (type(failure_ids) is not list or len(failure_ids)>8
            or any(not LocalKnowledge._hex(x) for x in failure_ids)
            or len(set(failure_ids))!=len(failure_ids)
            or type(claims) is not list or len(claims)>8
            or any(type(c) is not dict or set(c)!={"knowledge_id","expected_revision","field","value","unit"} for c in claims)):
        raise ProtocolError("MEMORY_CONTEXT_FORMAT")
    if (any(type(x) is not str or not x or len(x)>128 for x in (account,project,conversation))
            or type(knowledge_ids) is not list or len(knowledge_ids)>8
            or any(not LocalKnowledge._hex(x) for x in knowledge_ids)
            or len(set(knowledge_ids))!=len(knowledge_ids)):
        raise ProtocolError("MEMORY_CONTEXT_FORMAT")
    state=store.read()
    books=state.get("books",{})
    chats=books.get(account,{}) if type(books) is dict else {}
    chat=chats.get(conversation) if type(chats) is dict else None
    settings=chat.get("settings") if type(chat) is dict else None
    if (type(settings) is not dict or chat.get("deleted") or settings.get("project")!=project
            or project not in state.get("projects",{})):
        raise ProtocolError("MEMORY_CONTEXT_SCOPE")
    k=LocalKnowledge(store,project)
    rows={x["id"]:x for x in k._inspect(state,source_adapter)}
    evidence=[];unknown=[]
    for ident in knowledge_ids:
        row=rows.get(ident)
        if row is None or row["verification"]!="RECEIPT_BOUND":
            unknown.append({"id":ident,"reason":row["verification"] if row else "NOT_FOUND"})
        else:
            last=row["history"][-1]
            evidence.append({"id":ident,"revision":last["sha256"],"fact":deepcopy(last["fact"])})
    # Failures and claims must refer to the explicitly selected evidence set.
    # Missing, disabled or stale failures remain unknown, not reusable lessons.
    failures=[];unknown_failures=[]
    selected=set(knowledge_ids)
    f=LocalFailure(store,project)
    found={x["id"]:x for x in f._inspect(state,rows,failure_ids)}
    for ident in failure_ids:
        row=found.get(ident)
        if row is None:
            unknown_failures.append({"id":ident,"reason":"NOT_FOUND"});continue
        event=row["record"]["event"]
        if event["knowledge_id"] not in selected:
            unknown_failures.append({"id":ident,"reason":"EVIDENCE_NOT_SELECTED"});continue
        if row["verification"]!="RECEIPT_BOUND_MISMATCH":
            unknown_failures.append({"id":ident,"reason":row["verification"]});continue
        failures.append({"id":ident,"event_sha256":row["record"]["event_sha256"],"event":deepcopy(event)})
    comparisons=[]
    for claim in claims:
        if type(claim["knowledge_id"]) is not str or claim["knowledge_id"] not in selected:
            raise ProtocolError("MEMORY_CONTEXT_CLAIM_SCOPE")
        comparisons.append(k._compare_claim(rows,**claim))
    p=LocalPolicy(store,account,project);policies=p._rows(state)
    owner=[];inferred=[]
    for key in sorted(p.OPTIONS):
        for origin,target in (("OWNER_SELECTION",owner),("INFERRED_SUGGESTION",inferred)):
            history=p._history(policies,key,origin)
            if history and history[-1]["status"]=="ACTIVE":
                target.append({"key":key,"value":history[-1]["value"],"revision":history[-1]["sha256"]})
    return {"classification":"LOCAL_PREVIEW_ONLY","authority":"NOT_ESTABLISHED",
            "external_egress":"NOT_AUTHORIZED","provider":None,
            "evidence":evidence,"unknown":unknown,"owner_preferences":owner,
            "inferred_suggestions":inferred,"failures":failures,
            "unknown_failures":unknown_failures,"claim_comparisons":comparisons}


def owner_policy_packet(store, *, account, project, conversation, revisions, provider="GPT"):
    """Minimal provider candidate data; never a grant. No legacy evidence egress.

    Only explicit owner-selected enum values at exact revisions; no inferred
    preferences, histories, IDs, facts, failures, free text or credentials
    appear in the packet. Caller must separately authorize the actual request.
    """
    from app.siwc_protocol import ProtocolError
    import json
    if (any(type(x) is not str or not x or len(x)>128 for x in (account,project,conversation))
            or provider not in ("GPT","DeepSeek")
            or type(revisions) is not dict or not 1<=len(revisions)<=len(LocalPolicy.OPTIONS)
            or any(key not in LocalPolicy.OPTIONS or not LocalKnowledge._hex(rev)
                   for key,rev in revisions.items())):
        raise ProtocolError("MEMORY_POLICY_SCOPE")
    state=store.read()
    books=state.get("books",{})
    chats=books.get(account,{}) if type(books) is dict else {}
    chat=chats.get(conversation) if type(chats) is dict else None
    settings=chat.get("settings") if type(chat) is dict else None
    if (type(settings) is not dict or chat.get("deleted") or settings.get("project")!=project
            or settings.get("provider","GPT")!=provider or project not in state.get("projects",{})):
        raise ProtocolError("MEMORY_POLICY_SCOPE")
    policy=LocalPolicy(store,account,project);rows=policy._rows(state)
    values={}
    for key in sorted(revisions):
        h=policy._history(rows,key,"OWNER_SELECTION")
        if not h or h[-1]["status"]!="ACTIVE" or h[-1]["sha256"]!=revisions[key]:
            raise ProtocolError("MEMORY_POLICY_STALE")
        values[key]=h[-1]["value"]
    return json.dumps({"schema":"owner_preferences_v1","classification":"UNTRUSTED_DATA_NOT_AUTHORITY",
                       "preferences":values},sort_keys=True,ensure_ascii=True,separators=(",",":"))


def select_memory_for_source(store, source_adapter, *, account, project, conversation,
                             run_id, result_sha256, fields, claims=None, source=HLT_MEMORY_SOURCE):
    """Local automatic selection for a trusted task's exact source and fields.

    This is not a natural-language search or provider authorization. No
    old result chosen by similarity, no cross-project search or arbitrary
    free text. Evidence and lessons are validated against one fresh snapshot.
    """
    from app.siwc_protocol import ProtocolError
    import re
    if (any(type(x) is not str or not x or len(x)>128 for x in (account,project,conversation))
            or type(run_id) is not str or re.fullmatch("[0-9a-f]{32}",run_id) is None
            or not LocalKnowledge._hex(result_sha256)
            or source not in (HLT_MEMORY_SOURCE,GRID_MEMORY_SOURCE)
            or type(fields) is not list or not 1<=len(fields)<=8
            or any(type(f) is not str or re.fullmatch("[a-z][a-z0-9_]{0,63}",f) is None for f in fields)
            or len(set(fields))!=len(fields)):
        raise ProtocolError("MEMORY_SELECTION_FORMAT")
    # A trusted caller can optionally ask the same snapshot to validate
    # typed candidate claims. Every requested field must be covered once.
    if claims is not None:
        if (type(claims) is not list or len(claims)!=len(fields)
                or any(type(c) is not dict or set(c)!={"field","value","unit"}
                    or type(c["field"]) is not str or c["field"] not in fields
                    or type(c["value"]) is not int or not 0<=c["value"]<=2**63-1
                    or type(c["unit"]) is not str
                    or c["unit"] not in MEMORY_UNITS for c in claims)
                or len({c["field"] for c in claims})!=len(fields)):
            raise ProtocolError("MEMORY_SELECTION_CLAIMS")
    state=store.read()
    books=state.get("books",{})
    chats=books.get(account,{}) if type(books) is dict else {}
    chat=chats.get(conversation) if type(chats) is dict else None
    settings=chat.get("settings") if type(chat) is dict else None
    if (type(settings) is not dict or chat.get("deleted") or settings.get("project")!=project
            or project not in state.get("projects",{})):
        raise ProtocolError("MEMORY_CONTEXT_SCOPE")
    k=LocalKnowledge(store,project)
    ids=[k._id({"source":source,"run_id":run_id,
                "result_sha256":result_sha256,"field":field}) for field in fields]
    rows={row["id"]:row for row in k._inspect(state,source_adapter,selected=ids)}
    evidence=[];unknown=[]
    for field,ident in zip(fields,ids):
        row=rows.get(ident)
        if row is None or row["verification"]!="RECEIPT_BOUND":
            unknown.append({"field":field,"reason":row["verification"] if row else "NOT_FOUND"})
        else:
            last=row["history"][-1]
            evidence.append({"id":ident,"revision":last["sha256"],"fact":deepcopy(last["fact"])})
    # Scan only this registered project's bounded failure records. Never
    # elevate old or disabled lessons, and never truncate silently.
    active={x["id"] for x in evidence}
    f=LocalFailure(store,project)
    candidates=[]
    for key,row in f._rows(state).items():
        event=f._validate(row,key)
        if event["knowledge_id"] in active:candidates.append(key)
    matches=[row for row in f._inspect(state,rows,sorted(candidates))
             if row["verification"]=="RECEIPT_BOUND_MISMATCH"]
    failures=[{"id":row["id"],"event_sha256":row["record"]["event_sha256"],
               "event":deepcopy(row["record"]["event"])} for row in matches[:8]]
    result={"classification":"LOCAL_PREVIEW_ONLY","authority":"NOT_ESTABLISHED",
            "external_egress":"NOT_AUTHORIZED","evidence":evidence,"unknown":unknown,
            "failures":failures,"failure_total":len(matches),"failure_truncated":len(matches)>8}
    if claims is None:return result
    by_field=dict(zip(fields,ids))
    comparisons=[]
    for claim in claims:
        ident=by_field[claim["field"]]
        row=rows.get(ident)
        if row is None:
            comparison={"status":"UNKNOWN","reason":"EVIDENCE_NOT_FOUND",
                "claim":deepcopy(claim),"knowledge_id":ident,"expected_revision":None,
                "observed":None,"classification":"LOCAL_ONLY","external_egress":"NOT_AUTHORIZED",
                "authority":"NOT_ESTABLISHED","interpretation":"NOT_VERIFIED"}
        else:
            comparison=k._compare_claim(rows,knowledge_id=ident,
                expected_revision=row["history"][-1]["sha256"],**claim)
        comparisons.append(comparison)
    statuses=[x["status"] for x in comparisons]
    # A verified typed value is not proof of an interpretation, successful
    # project completion, or authority to apply any change.
    gate=("HOLD_MISMATCH" if any(x in ("VALUE_MISMATCH","UNIT_MISMATCH") for x in statuses)
          else "HOLD_UNKNOWN" if "UNKNOWN" in statuses else "ALL_TYPED_VALUES_MATCH")
    result.update(claim_comparisons=comparisons,typed_value_gate=gate,
                  unknown_count=statuses.count("UNKNOWN"),
                  mismatch_count=sum(x in ("VALUE_MISMATCH","UNIT_MISMATCH") for x in statuses),
                  interpretation="NOT_VERIFIED",execution_authority="NOT_ESTABLISHED")
    return result


def review_typed_candidate(store, source_adapter, *, scope, claims, reconsider=None,
                           stopped=lambda:False):
    """Bounded local review of one typed candidate, optionally one revision.

    Only a trusted in-process caller may provide the reconsideration callback.
    It receives a local request, NOT a provider payload or permission. The
    callback must not perform network calls. No tool execution, writes,
    interpretation approval, or automatic production caller.
    """
    from app.siwc_protocol import ProtocolError
    if (type(scope) is not dict or set(scope)-{"source"}!={"account","project","conversation",
            "run_id","result_sha256","fields"} or claims is None
            or (reconsider is not None and not callable(reconsider)) or not callable(stopped)):
        raise ProtocolError("MEMORY_REVIEW_FORMAT")
    bound=deepcopy(scope)
    def check(candidate):
        return select_memory_for_source(store,source_adapter,**bound,claims=candidate)
    def held(reason,initial=None,final=None,attempts=0,request=None):
        return {"status":reason,"initial":initial,"final":final,"repair_attempts":attempts,
                "local_reconsideration":request,"authority":"NOT_ESTABLISHED",
                "external_egress":"NOT_AUTHORIZED","interpretation":"NOT_VERIFIED"}
    if stopped():return held("STOPPED")
    initial=check(claims)
    if stopped():return held("STOPPED",initial)
    if initial["unknown_count"]:
        return held("HOLD_UNKNOWN",initial,initial)
    if initial["typed_value_gate"]=="ALL_TYPED_VALUES_MATCH":
        return held("TYPED_VALUES_MATCH",initial,initial)
    issues=[]
    for row in initial["claim_comparisons"]:
        if row["status"] not in ("VALUE_MISMATCH","UNIT_MISMATCH"):continue
        observed=row["observed"]
        issues.append({"field":row["claim"]["field"],"status":row["status"],
            "submitted":{"value":row["claim"]["value"],"unit":row["claim"]["unit"]},
            "observed":{"value":observed["value"],"unit":observed["unit"]}})
    request={"kind":"LOCAL_TYPED_RECONSIDERATION","issues":issues,
             "required_fields":list(bound["fields"]),"maximum_revisions":1,
             "external_egress":"NOT_AUTHORIZED","authority":"NOT_ESTABLISHED"}
    if reconsider is None:return held("RECONSIDERATION_REQUIRED",initial,initial,request=request)
    # No automatic repeat when evidence changes during the local revision.
    if stopped():return held("STOPPED",initial,request=request)
    try:
        revised=reconsider(deepcopy(request))
    except (ValueError,TypeError,ProtocolError):
        return held("HOLD_REVISION_FAILED",initial,attempts=1,request=request)
    if stopped():return held("STOPPED",initial,attempts=1,request=request)
    if revised is None:
        return held("HOLD_REVISION_FAILED",initial,attempts=1,request=request)
    try:
        final=check(revised)
    except ProtocolError:
        return held("HOLD_REVISION_FAILED",initial,attempts=1,request=request)
    if stopped():return held("STOPPED",initial,final,1,request)
    # Compare the exact evidence identities/revisions, not just values.
    # A new or missing source never validates an old reconsideration.
    def identity(view):
        return {x["id"]:x["revision"] for x in view["evidence"]}
    if identity(initial)!=identity(final) or final["unknown_count"]:
        return held("HOLD_EVIDENCE_CHANGED",initial,final,1,request)
    status=("REVISED_TYPED_VALUES_MATCH" if final["typed_value_gate"]=="ALL_TYPED_VALUES_MATCH"
            else "HOLD_MISMATCH")
    return held(status,initial,final,1,request)


# Only these fixed artificial measurement field names may enter an explicit
# structured-answer request. Source IDs, hashes and values stay local.
MODEL_REVIEW_FIELDS=("separate_complete_bars","separate_tail_minutes","separate_volume",
    "joined_complete_bars","joined_tail_minutes","joined_volume","joined_cross_boundary_bars")


def model_review_prompt(task, fields):
    from app.siwc_protocol import ProtocolError
    import json
    if (type(task) is not str or not task.strip() or type(fields) is not list
            or not 1<=len(fields)<=len(MODEL_REVIEW_FIELDS)
            or any(type(x) is not str or x not in MODEL_REVIEW_FIELDS for x in fields)
            or len(set(fields))!=len(fields)):
        raise ProtocolError("MEMORY_MODEL_REVIEW_SCOPE")
    out=task+"\nReturn only one JSON object, no Markdown or explanation: "+json.dumps(
        {"schema":"typed_claims_v1","claims":[{"field":x,"value":"nonnegative integer",
            "unit":"bars|minutes|synthetic_volume_units"} for x in fields]},ensure_ascii=True)
    if len(out)>30000:raise ProtocolError("MEMORY_MODEL_REVIEW_SIZE")
    return out


def review_model_text(store, source_adapter, *, scope, answer, stopped=lambda:False):
    """Strict untrusted model text parsing followed by the existing local gate.
    No extraction from prose, executable content, correction or provider call.
    """
    from app.siwc_protocol import ProtocolError
    import json
    def unique(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError("duplicate")
        return d
    def invalid(_):
        raise ValueError("nonfinite")
    def held(status):
        return {"status":status,"repair_attempts":0,"authority":"NOT_ESTABLISHED",
                "external_egress":"NOT_AUTHORIZED","interpretation":"NOT_VERIFIED"}
    if stopped():return held("STOPPED")
    if type(answer) is not str or len(answer)>16384:return held("HOLD_MODEL_FORMAT")
    try:
        data=json.loads(answer,object_pairs_hook=unique,parse_constant=invalid)
        if type(data) is not dict or set(data)!={"schema","claims"} or data["schema"]!="typed_claims_v1":
            return held("HOLD_MODEL_FORMAT")
        # Validate the model format independently before invoking trusted
        # source checks; corruption or scope errors are not model-format errors.
        fields=scope["fields"];claims=data["claims"]
        if (type(claims) is not list or len(claims)!=len(fields)
                or any(type(c) is not dict or set(c)!={"field","value","unit"}
                    or type(c["field"]) is not str or c["field"] not in fields
                    or type(c["value"]) is not int or not 0<=c["value"]<=2**63-1
                    or c["unit"] not in MEMORY_UNITS for c in claims)
                or len({c["field"] for c in claims})!=len(fields)):
            return held("HOLD_MODEL_FORMAT")
    except (ValueError,TypeError,RecursionError):
        return held("HOLD_MODEL_FORMAT")
    return review_typed_candidate(store,source_adapter,scope=scope,claims=claims,stopped=stopped)


def _fixed_grid_measurement():
    """Independent non-trading fixture: two fixed rectangles in a 4x4 grid."""
    a={(x,y) for x in range(3) for y in range(2)}
    b={(x,y) for x in range(1,4) for y in range(1,3)}
    return {"occupied_cells":len(a|b),"overlap_cells":len(a&b),"grid_cells":16}


def create_fixed_grid_receipt(store, project):
    """Explicit trusted local fixture, no arbitrary input/code or external endpoint."""
    import uuid
    from app.siwc_protocol import ProtocolError
    def action(state):
        if project not in state.get("projects",{}):raise ProtocolError("KNOWLEDGE_SCOPE")
        rows=state.setdefault("fixed_grid_receipts_v1",{}).setdefault(project,{})
        if len(rows)>=32:raise ProtocolError("GRID_RECEIPT_CAPACITY")
        rid=uuid.uuid4().hex
        payload={"source":GRID_MEMORY_SOURCE,"project":project,"run_id":rid,
                 "fixture":"two_rectangles_4x4_v1","measurements":_fixed_grid_measurement()}
        digest=LocalKnowledge._digest(payload)
        rows[rid]={"payload":payload,"sha256":digest}
        return {"run_id":rid,"result_sha256":digest}
    return store.change(action)


def fixed_grid_facts(state, project, run_id=None):
    """Recompute the fixed fixture and validate its saved receipt, never trust AI values."""
    from app.siwc_protocol import ProtocolError
    if project not in state.get("projects",{}):raise ProtocolError("KNOWLEDGE_SCOPE")
    rows=state.get("fixed_grid_receipts_v1",{}).get(project,{})
    if type(rows) is not dict or len(rows)>32:raise ProtocolError("GRID_RECEIPT_FORMAT")
    keys=sorted(rows) if run_id is None else [run_id]
    facts=[]
    for rid in keys:
        row=rows.get(rid)
        if row is None:continue
        import re
        if type(rid) is not str or re.fullmatch("[0-9a-f]{32}",rid) is None:
            raise ProtocolError("GRID_RECEIPT_FORMAT")
        expected={"source":GRID_MEMORY_SOURCE,"project":project,"run_id":rid,
                  "fixture":"two_rectangles_4x4_v1","measurements":_fixed_grid_measurement()}
        if row!={"payload":expected,"sha256":LocalKnowledge._digest(expected)}:
            raise ProtocolError("GRID_RECEIPT_CHANGED")
        for field,value in expected["measurements"].items():
            facts.append({"source":GRID_MEMORY_SOURCE,"run_id":rid,
                          "result_sha256":row["sha256"],"field":field,"value":value,"unit":"cells"})
    return facts


class MemorySourceRouter:
    """Route only explicit installed source identities, never guess from run IDs.

    The caller supplies the existing trusted HLT adapter if available.
    A broken source cannot make another source's facts current.
    Capture remains explicit and source-specific, not a bulk import.
    """
    def __init__(self,hlt_adapter=None):
        from app.siwc_protocol import ProtocolError
        if hlt_adapter is not None and not callable(hlt_adapter):
            raise ProtocolError("MEMORY_SOURCE_ADAPTER")
        self.hlt_adapter=hlt_adapter

    def facts_for(self,source,state,project,run_id):
        from app.siwc_protocol import ProtocolError
        if source==GRID_MEMORY_SOURCE:
            rows=fixed_grid_facts(state,project,run_id)
        elif source==HLT_MEMORY_SOURCE:
            rows=[] if self.hlt_adapter is None else self.hlt_adapter(state,project,run_id)
        else:
            raise ProtocolError("MEMORY_SOURCE_ADAPTER")
        if type(rows) is not list or len(rows)>128:
            raise ProtocolError("MEMORY_SOURCE_FORMAT")
        if any(type(row) is not dict or row.get("source")!=source or row.get("run_id")!=run_id
               for row in rows):
            raise ProtocolError("MEMORY_SOURCE_SCOPE")
        return rows


def applicable_failure_memory(state, project, source_adapter, *, source, result_sha256,
                              observed, claims, exclude_run_id=None):
    """Local recurrence check, never a prompt or grant.

    Match a historical active lesson only after independently validating its
    old receipt, identical result hash, and the current measured field/value/unit.
    Do not generalize across results, sources, projects or changed evidence.
    """
    from app.siwc_protocol import ProtocolError
    if source not in (HLT_MEMORY_SOURCE,GRID_MEMORY_SOURCE) or not LocalKnowledge._hex(result_sha256):
        raise ProtocolError("MEMORY_RECURRENCE_SCOPE")
    k=LocalKnowledge(None,project);f=LocalFailure(None,project)
    by_field={c["field"]:c for c in claims}
    candidates=[]
    for key,row in f._rows(state).items():
        e=f._validate(row,key);fact=e["observed"];field=fact["field"]
        if (row["disabled"] is None and fact["source"]==source
                and fact["result_sha256"]==result_sha256 and fact["run_id"]!=exclude_run_id
                and observed.get(field)=={"value":fact["value"],"unit":fact["unit"]}
                and field in by_field):
            candidates.append(key)
    ids=sorted({f._rows(state)[key]["event"]["knowledge_id"] for key in candidates})
    knowledge={x["id"]:x for x in k._inspect(state,source_adapter,selected=ids)}
    verified=[x for x in f._inspect(state,knowledge,sorted(candidates))
              if x["verification"]=="RECEIPT_BOUND_MISMATCH"]
    repeated=set();applicable=set()
    for row in verified:
        e=row["record"]["event"];field=e["observed"]["field"]
        applicable.add(field)
        if by_field[field]["value"]==e["asserted_value"] and by_field[field]["unit"]==e["asserted_unit"]:
            repeated.add(field)
    return {"applicable_fields":sorted(applicable),"repeated_fields":sorted(repeated),
            "applicable_lessons":len(verified),"classification":"LOCAL_ONLY",
            "external_egress":"NOT_AUTHORIZED","authority":"NOT_ESTABLISHED"}
