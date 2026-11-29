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


def trading_lab_mailbox_progress(comments,*,include_state=False):
    """Read-only projection of the fixed CTL V2 mailbox. Validate sender and
    chain binding, not the scientific or numerical correctness of observations.
    Never derive authority to post a command from a READY or result."""
    import json,re,hashlib
    from app.siwc_protocol import ProtocolError
    prefix="CTL_REMOTE_SEQUENCE_"
    markers={prefix+x+"_V2":x for x in ("READY","COMMAND","RESULT")}
    operations={"adjacent-pair-missingness-v1","session-boundary-v1","horizon-completeness-v1","descriptive-pattern-v1"}
    def unique(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError()
        return d
    def digest(obj):
        return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
    def hexstr(x,n):return isinstance(x,str) and bool(re.fullmatch("[0-9a-f]{"+str(n)+"}",x))
    def require(ok):
        if not ok:raise ValueError()
    try:
        require(type(comments)is list and len(comments)<100)
        sessions=[];last=0;seen=set();pending=None;prior=None;current=None
        for item in comments:
            require(isinstance(item,dict) and type(item.get("id"))is int and item["id"]>last and isinstance(item.get("body"),str))
            last=item["id"];parts=item["body"].split("\n",2);marker=parts[0]
            if not marker.startswith(prefix):continue
            require(marker in markers and len(parts)>=2 and len(parts[1].encode("utf-8"))<=8192)
            require(item.get("author_association")=="OWNER" and type(item.get("user",{}).get("id"))is int and item["user"]["id"]==290672948)
            obj=json.loads(parts[1],object_pairs_hook=unique)
            require(type(obj)is dict and type(obj.get("schema"))is int and obj["schema"]==2 and hexstr(obj.get("session_id"),32))
            kind=markers[marker]
            if kind=="READY":
                require(current is None or (pending is None and len(current["items"])==4 and all(x["state"]=="completed" for x in current["items"])))
                require(len(sessions)<3 and obj["session_id"] not in seen and set(obj)=={"schema","session_id","queue_sha256","scope","operation","operations","max_commands","market_access","holdout"})
                require(obj["scope"]=="SYNTHETIC_ONLY" and obj["operation"]=="SEQUENTIAL_SYNTHETIC" and obj["market_access"]==obj["holdout"]=="LOCKED" and type(obj["max_commands"])is int and obj["max_commands"]==4 and hexstr(obj["queue_sha256"],64))
                require(type(obj["operations"])is list and 1<=len(obj["operations"])<=4 and len(set(obj["operations"]))==len(obj["operations"]) and set(obj["operations"])<=operations)
                seen.add(obj["session_id"]);current={"session_id":obj["session_id"],"queue_sha256":obj["queue_sha256"],"operations":obj["operations"],"items":[]};sessions.append(current);prior=None;pending=None
            elif kind=="COMMAND":
                require(current is not None and pending is None and len(current["items"])<4 and all(x["state"]=="completed" for x in current["items"]))
                require(set(obj)=={"schema","session_id","queue_sha256","sequence","previous_result_sha256","operation","parameters"})
                require(obj["session_id"]==current["session_id"] and obj["queue_sha256"]==current["queue_sha256"] and type(obj["sequence"])is int and obj["sequence"]==len(current["items"])+1 and obj["previous_result_sha256"]==prior and obj["operation"] in current["operations"] and type(obj["parameters"])is dict)
                pending=obj
                current["items"].append({"id":str(len(sessions))+"-"+str(obj["sequence"]),"label":obj["operation"],"state":"running","evidence":"命令コメント "+str(last)+" / 結果待ち"})
            else:
                require(current is not None and pending is not None)
                require(set(obj)=={"schema","session_id","sequence","operation","command_sha256","scope","status","observations","market_member_reads","holdout_evaluation","scientific_research_authorized"})
                require(obj["session_id"]==pending["session_id"] and type(obj["sequence"])is int and obj["sequence"]==pending["sequence"] and obj["operation"]==pending["operation"] and obj["command_sha256"]==digest(pending))
                require(obj["scope"]=="SYNTHETIC_ONLY" and obj["holdout_evaluation"]=="NOT_PERFORMED" and obj["scientific_research_authorized"] is False and type(obj["market_member_reads"])is int and obj["market_member_reads"]==0 and obj["status"] in ("PASS","FAIL") and type(obj["observations"])is dict)
                prior=digest(obj);pending=None
                current["items"][-1].update(state="completed" if obj["status"]=="PASS" else "failed",
                    evidence="外部報告 "+obj["status"]+" / 結果コメント "+str(last)+" / 命令SHA照合済み / 数値未独立検証")
        items=[row for s in sessions for row in s["items"]]
        if not items:items=[{"id":"mailbox-empty","label":"人工試験の通信履歴","state":"unknown","evidence":"結果報告なし。新しい実行権限は付与されません。"}]
        progress=parse_external_progress(json.dumps({"schema":"chappy-external-progress-v1","source":"Chappy-Trading-Lab","project":"PR47-synthetic","revision":"V2-"+str(last),"items":items},ensure_ascii=False))
        if not include_state:return progress
        latest=sessions[-1] if sessions else None
        count=len(latest["items"]) if latest else 0
        if not latest:state="WAIT_READY"
        elif pending is not None:state="WAIT_RESULT"
        elif any(x["state"]=="failed" for x in latest["items"]):state="RESULT_FAILED"
        elif count==4:state="PROTOCOL_LIMIT" if len(sessions)==3 else "WAIT_NEW_READY"
        elif count:state="PRIOR_COMMANDS_REQUIRE_INTENTS"
        else:state="FRESH_READY_REPORTED"
        return {"progress":progress,"mailbox_state":state,"sessions":len(sessions),
                "latest_commands":count,"reported_results":sum(x["state"] in ("completed","failed") for x in items),
                "session_limit":3,"command_limit":12,
                "ready_queue_sha256":latest["queue_sha256"] if latest else None,
                "last_comment_id":last}
    except (ValueError,TypeError,KeyError,AttributeError,UnicodeError,RecursionError):
        raise ProtocolError("Trading Lab V2履歴が不整合です。読み取り停止（実行許可なし）") from None


def trading_lab_preflight(account,pr,queue,lease,mailbox):
    """Observations only. A successful read is not a grant, lease acquisition
    or verified live_record callback for the upstream controller."""
    from app.siwc_protocol import ProtocolError
    try:
        owner_ok=type(account.get("id"))is int and account["id"]==290672948
        pr_ok=(type(pr.get("number"))is int and pr["number"]==47 and pr.get("state")=="open" and
               pr.get("base",{}).get("repo",{}).get("full_name")=="mibesamiti-png/Chappy-Trading-Lab")
        holdout=queue["holdout"]
        queue_ok=type(queue.get("schema_version"))is int and queue["schema_version"]==1 and type(queue.get("revision"))is int
        locked=type(holdout.get("year"))is int and holdout["year"]==2026 and holdout.get("status")=="locked"
        tasks=queue["tasks"]
        if type(tasks)is not list or len(tasks)>100:raise ValueError()
        states={}
        for task in tasks:
            if type(task)is not dict or not isinstance(task.get("id"),str) or task["id"] in states or not isinstance(task.get("status"),str):raise ValueError()
            states[task["id"]]=task["status"]
        research_blocked=states.get("CTL-001")=="blocked" and states.get("CTL-006")=="approval_required"
        lease_idle=(type(lease.get("schema_version"))is int and lease["schema_version"]==1 and
                    lease.get("status")=="idle" and "owner" in lease and lease["owner"] is None and
                    "expires_utc" in lease and lease["expires_utc"] is None and lease.get("task_ids")==[])
        try:queue_digest=trading_lab_queue_digest(queue,lease)
        except ProtocolError:queue_digest=None
        ready_digest=mailbox.get("ready_queue_sha256")
        digest_match=queue_digest is not None and ready_digest is not None and queue_digest==ready_digest
        rows=[
            ("owner","GitHub認証アカウント","completed" if owner_ok else "blocked","固定OWNERのアカウントID照合。読取権限と書込権限は別。"),
            ("pr","固定PR #47","completed" if pr_ok else "blocked","対象リポジトリとopen状態を照合。"),
            ("queue","研究キューの封印状態","completed" if queue_ok and locked and research_blocked else "blocked",
             "現在のTASK_QUEUE.jsonの観測。正規化照合は別項目。"),
            ("queue-digest","READYと現行キューのSHA256照合","completed" if digest_match else "blocked",
             "Runnerのrevision 2正規化仕様と照合："+("一致" if digest_match else "未一致または未取得")+"。照合だけでは送信権限なし。"),
            ("lease","共有リースの観測","completed" if lease_idle else "blocked","idleの観測のみ。取得・更新・所有権の付与なし。"),
            ("mailbox","人工通信セッション","completed" if mailbox["mailbox_state"]=="FRESH_READY_REPORTED" else "blocked",
             mailbox["mailbox_state"]+" / セッション "+str(mailbox["sessions"])+"/3 / 結果報告 "+str(mailbox["reported_results"])+"/12"),
            ("grant","実行者の現在の許可と永続送信意図","blocked","Runnerの実許可・共通私有台帳・live_record接続が未確認。命令は送信しません。")]
        return parse_external_progress(__import__("json").dumps({"schema":"chappy-external-progress-v1","source":"Chappy-Trading-Lab",
            "project":"PR47-preflight","revision":"queue-"+str(queue["revision"])+"-mail-"+str(mailbox["last_comment_id"]),
            "items":[{"id":i,"label":label,"state":state,"evidence":evidence} for i,label,state,evidence in rows]+mailbox["progress"]["items"]},ensure_ascii=False))
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
        raise ProtocolError("Trading Labの接続準備情報が不正です。命令送信不可") from None


def trading_lab_queue_digest(queue,lease):
    """Compatibility with CTL PR69 job_snapshot/handoff_job_record.
    The revision-2 approved queue only. Idle is observed, never acquired.
    No local runner grants or controller journal are inferred here."""
    import hashlib,json
    from app.siwc_protocol import ProtocolError
    ids=tuple("CTL-%03d"%i for i in range(1,7))
    try:
        if type(queue["schema_version"])is not int or queue["schema_version"]!=1 or type(queue["revision"])is not int or queue["revision"]!=2:
            raise ValueError()
        h=queue["holdout"]
        if type(h["year"])is not int or h["year"]!=2026 or h["status"]!="locked":raise ValueError()
        if type(lease["schema_version"])is not int or lease["schema_version"]!=1 or lease["status"]!="idle" or lease["owner"] is not None or lease["task_ids"]!=[] or lease["expires_utc"] is not None:
            raise ValueError()
        if type(queue["tasks"])is not list or len(queue["tasks"])!=6:raise ValueError()
        by={}
        for item in queue["tasks"]:
            i=item["id"];deps=item.get("depends_on",[])
            if i not in ids or i in by or type(item["priority"])is not int or item["priority"]<=0 or item["status"] not in ("blocked","completed","approval_required","ready","pending"):
                raise ValueError()
            if type(deps)is not list or len(deps)>6 or any(type(x)is not str or x not in ids or x==i for x in deps) or len(set(deps))!=len(deps):raise ValueError()
            by[i]=item
        if by["CTL-001"]["status"]!="blocked" or by["CTL-006"]["status"]!="approval_required" or any(by[i]["status"]!="completed" for i in ids[1:5]) or by["CTL-005"].get("decision")!="no_go_for_new_predictive_models_on_this_branch":raise ValueError()
        for item in by.values():
            if item["status"]=="completed" and any(by[x]["status"]!="completed" for x in item.get("depends_on",[])):raise ValueError()
        rows=[{"id":x["id"],"status":x["status"],"priority":x["priority"],"dependencies":x.get("depends_on",[])} for x in sorted(by.values(),key=lambda x:(x["priority"],x["id"]))]
        return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()
    except (ValueError,TypeError,KeyError,AttributeError):
        raise ProtocolError("Trading Labのキューまたはリースが承認済み人工試験範囲と異なります") from None
