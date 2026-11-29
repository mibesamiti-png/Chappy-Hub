"""Minimal provider/executor contracts; no speculative integrations."""
from typing import Protocol, Callable

class Provider(Protocol):
    async def complete(self, history:list, prompt:str, model:str, *, stopped:Callable, on_delta:Callable)->str: ...

class Executor(Protocol):
    def run(self, source:str, *, approved:bool, stopped:Callable, timeout:float)->dict: ...


# Read-only projection of persisted state. "completed" is a runtime state, not
# proof of research success. No filesystem scans, provider requests or code execution.
def research_dashboard(state,project_id):
    projects=state.get("projects",{})
    project=projects.get(project_id,{})
    def count(value):
        return value if type(value)is int and value>=0 else 0
    rows=[]
    totals={"runs":0,"active":0,"review":0,"completed_runs":0,"jobs":0,"passed":0,
            "failed":0,"unmeasured":0,"requests":0,"input_tokens":0,"output_tokens":0,"usage_missing":0}
    for rid,run in state.get("runs",{}).items():
        if (run.get("project") or "")!=project_id:continue
        provider=run.get("provider","GPT")
        status=run.get("state","unknown")
        phase=run.get("phase","unknown")
        jobs=[]
        if provider=="Batch":
            plan=run.get("batch_plan") or run.get("batch_snapshot",{}).get("plan",{})
            results=run.get("batch_results",[])
            for job in plan.get("jobs",[]):
                matched=[x for x in results if x.get("id")==job.get("id")]
                result=matched[0] if len(matched)==1 else {}
                mark=result.get("status")
                outcome="PASS" if mark=="PASS" else "NOT_VERIFIED" if mark=="NOT_VERIFIED" else "UNMEASURED"
                jobs.append({"id":job["id"],"path":job["objective_path"],"status":outcome,
                             "kind":job.get("objective",{}).get("kind","sha256"),
                             "recorded_sha256":result.get("measured_sha256",result.get("objective_sha256")) if mark=="PASS" else None})
        summary=run.get("batch_summary",{})
        row={"id":rid,"provider":provider,"state":status,"phase":phase,"day":run.get("day",""),
             "plan_id":(run.get("batch_plan") or run.get("batch_snapshot",{}).get("plan",{})).get("id",""),
             "turns":count(run.get("turns")),"turn_limit":count(run.get("budget",{}).get("turns")),
             "jobs":jobs,"requests":count(run.get("requests")),"input_tokens":count(run.get("input_tokens")),
             "output_tokens":count(run.get("output_tokens")),"usage_missing":count(run.get("usage_missing")),
             "report_status":summary.get("report_status","NOT_REQUESTED"),
             "error":run.get("error","") or summary.get("error","")}
        rows.append(row)
        totals["runs"]+=1
        totals["active"]+=int(status in ("queued","running","paused"))
        totals["completed_runs"]+=int(status=="completed")
        totals["review"]+=int(status in ("needs_review","interrupted","stopped","budget_reached") or
                              (status not in ("queued","running","paused") and phase!="checkpoint") or
                              row["usage_missing"]>0 or any(j["status"]=="NOT_VERIFIED" for j in jobs))
        totals["jobs"]+=len(jobs)
        for job in jobs:
            totals[{"PASS":"passed","NOT_VERIFIED":"failed","UNMEASURED":"unmeasured"}[job["status"]]]+=1
        for k in ("requests","input_tokens","output_tokens","usage_missing"):totals[k]+=row[k]
    rows.reverse()
    return {"schema":"chappy-hub-progress-v1","source":"local_saved_history","project_id":project_id,
            "project_name":project.get("name","未割当" if not project_id else "登録なし"),
            "totals":totals,"runs":rows,"note":"保存時点の測定結果。現在のファイル再検証ではありません。実行完了は研究成功と同義ではありません。"}

def parse_external_progress(raw):
    """Explicit data-only interchange. Imported claims never change Hub state."""
    import json,re
    from app.siwc_protocol import ProtocolError
    def unique(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError()
        return d
    def ident(x):
        return isinstance(x,str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",x))
    def string(x,limit):
        return isinstance(x,str) and 0<len(x)<=limit and not any(ord(ch)<32 and ch not in "\n\t" for ch in x)
    try:
        if not isinstance(raw,str) or len(raw.encode("utf-8"))>65536:raise ValueError()
        data=json.loads(raw,object_pairs_hook=unique)
        if not isinstance(data,dict) or set(data)!={"schema","source","project","revision","items"} or data["schema"]!="chappy-external-progress-v1":raise ValueError()
        if not ident(data["source"]) or not ident(data["project"]) or not ident(data["revision"]):raise ValueError()
        items=data["items"]
        if not isinstance(items,list) or len(items)>200:raise ValueError()
        seen=set()
        for row in items:
            if not isinstance(row,dict) or set(row)!={"id","label","state","evidence"} or not ident(row["id"]) or row["id"] in seen:raise ValueError()
            seen.add(row["id"])
            if not string(row["label"],160) or row["state"] not in ("pending","running","completed","failed","blocked","unknown"):raise ValueError()
            if not isinstance(row["evidence"],str) or len(row["evidence"])>1000:raise ValueError()
        return data
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise ProtocolError("外部進捗JSONの形式が不正です") from None
