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


# BEGIN CTL V2 compatibility code; pinned user-owned Trading Lab release d7a728f37745323be9fcc9f666e6b1c1e46ba7d8.
# Static source reuse, no downloading/importing/executing a remote module at runtime.
# The planner/controller are kept verbatim except for their module import boundary.
import json,hashlib,math,os,re,stat
from pathlib import Path

RESEARCH_HORIZONS=(1,5,15,30)
REMOTE_OWNER_ID=290672948
REMOTE_OPERATION='adjacent-pair-missingness-v1'
SEQ_READY='CTL_REMOTE_SEQUENCE_READY_V2\n'
SEQ_COMMAND='CTL_REMOTE_SEQUENCE_COMMAND_V2\n'
SEQ_RESULT='CTL_REMOTE_SEQUENCE_RESULT_V2\n'
SEQ_FILE='remote_sequence_v2.local.json'
SEQ_LIMIT=4
SEQ_OPS_LEGACY=(REMOTE_OPERATION,'session-boundary-v1','horizon-completeness-v1')
SEQ_STATS='descriptive-pattern-v1'
SEQ_OPS=SEQ_OPS_LEGACY+(SEQ_STATS,)
SEQ_SERVICE_BATCHES=3
AUTO_REMOTE_FILE='remote_auto_permission.local.json'
AUTO_REMOTE_SECONDS=86400
AUTO_REMOTE_OPS=('adjacent-pair-missingness-v1','session-boundary-v1','horizon-completeness-v1','descriptive-pattern-v1')

def drive_allowed(kind, allow_removable=False):
    return kind == 3 or (allow_removable and kind == 2)

def local_folder(value, allow_removable=False):
    p = Path(value)
    if not p.is_absolute() or '..' in p.parts or str(p).startswith(('\\\\', '//')):
        raise ValueError('LOCAL_FOLDER_REQUIRED')
    if os.name == 'nt':
        import ctypes
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        get_drive_type.argtypes = [ctypes.c_wchar_p]
        get_drive_type.restype = ctypes.c_uint
        if not drive_allowed(get_drive_type(str(p.anchor)), allow_removable):
            raise ValueError('LOCAL_DRIVE_REQUIRED' if allow_removable else 'FIXED_DRIVE_REQUIRED')
    for part in p.parts:
        if re.search(r'(^2026$|^2026[_-](?:holdout|test)|holdout|封印)', part, re.I):
            raise ValueError('HOLDOUT_FOLDER_REFUSED')
    for ancestor in reversed((p, *p.parents)):
        info = ancestor.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('DIRECTORY_OR_REPARSE_REFUSED')
    return p

def seq_batch_path(parent,batch):
    if type(batch) is not int or not 1<=batch<=SEQ_SERVICE_BATCHES:
        raise ValueError('SEQ_BATCH_NUMBER')
    return parent if batch==1 else parent/('remote_sequence_batch_%02d'%batch)

def seq_template(record,number,previous):
    return {'schema':2,'session_id':record['session_id'],'queue_sha256':record['queue_sha256'],
            'sequence':number,'previous_result_sha256':previous,'operation':REMOTE_OPERATION,
            'parameters':{'missing_a':[2,3],'missing_b':[2,5]}}

def seq_ready_body(record):
    extension=('descriptive-pattern-v1: parametersにlength=2..60、horizon=1/5/15/30、pattern=flat/alternating/step、missing=昇順の異なる分位置（最大8件、0始まり）。' if SEQ_STATS in record['operations'] else '')
    return (SEQ_READY+json.dumps(record,sort_keys=True)+'\n'
            '最大4件、結果を確認してから次の指示を1件ずつ投稿。sequenceは1から連番、初回previous_result_sha256はnull、以後は直前の結果JSONのSHA256（ASCII・キー昇順・空白なし）。'
            'operationはadjacent-pair-missingness-v1（parametersに内部位置2個ずつ、A連続/B非連続）、session-boundary-v1（parameters={}）、horizon-completeness-v1（parametersにhorizon=1/5/15/30、missing=0..29の整数1個）。'
            +extension+'人工データのみ。任意コード・パス・URL・市場・封印は禁止。停止は次の指示を送らない。PR #47へマーカーとJSONのみ。\n'
            +SEQ_COMMAND+json.dumps(seq_template(record,1,None),sort_keys=True))

def seq_parse(raw,record,number,previous):
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:
                raise ValueError('SEQ_DUPLICATE_KEY')
            obj[k]=v
        return obj
    if type(raw) is not str or not 1<=len(raw)<=2048:
        raise ValueError('SEQ_SIZE')
    obj=json.loads(raw,object_pairs_hook=unique)
    t=seq_template(record,number,previous)
    if type(obj) is not dict or set(obj)!=set(t) or any(type(obj[k]) is not type(t[k]) or obj[k]!=t[k] for k in ('schema','session_id','queue_sha256','sequence','previous_result_sha256')):
        raise ValueError('SEQ_IDENTITY')
    p=obj['parameters']
    if type(p) is not dict or obj['operation'] not in record['operations']:
        raise ValueError('SEQ_OPERATION')
    if obj['operation']==REMOTE_OPERATION:
        if set(p)!={'missing_a','missing_b'}:
            raise ValueError('SEQ_PARAMETERS')
        remote_parse_command(json.dumps(dict(remote_command_template(record),**p)),record)
    elif obj['operation']=='session-boundary-v1':
        if p!={}:
            raise ValueError('SEQ_PARAMETERS')
    elif obj['operation']==SEQ_STATS:
        seq_stats_validate(p)
    elif set(p)!={'horizon','missing'} or type(p['horizon']) is not int or p['horizon'] not in (1,5,15,30) or type(p['missing']) is not int or not 0<=p['missing']<30:
        raise ValueError('SEQ_PARAMETERS')
    return obj

def seq_observations(cmd,compute=False):
    p=cmd['parameters']
    if cmd['operation']==REMOTE_OPERATION:
        return remote_compute(p) if compute else remote_expected(p)
    if cmd['operation']=='session-boundary-v1':
        return pilot_compare() if compute else pilot_expected()
    if cmd['operation']==SEQ_STATS:
        return seq_stats_observations(p,compute)
    h,missing=p['horizon'],p['missing']
    expected={'complete_windows':30//h-1,'missing_windows':1,'tail_minutes':0,'observed_volume':30-h}
    if not compute:
        return expected
    rows=[(i,100+i,100+i,100+i,100+i,1) for i in range(30) if i!=missing]
    a=aggregate_session_rows(rows,30,h)
    actual={'complete_windows':len(a['bars']),'missing_windows':a['missing_windows'],
            'tail_minutes':a['tail_minutes'],'observed_volume':sum(b[5] for b in a['bars'])}
    if actual!=expected:
        raise ValueError('SEQ_COMPUTE_MISMATCH')
    return actual

def seq_receipt(cmd,compute=False):
    return {'schema':2,'session_id':cmd['session_id'],'sequence':cmd['sequence'],
            'command_sha256':pilot_digest(cmd),'operation':cmd['operation'],'scope':'SYNTHETIC_ONLY',
            'status':'PASS','observations':seq_observations(cmd,compute),'market_member_reads':0,
            'holdout_evaluation':'NOT_PERFORMED','scientific_research_authorized':False}

def seq_body(receipt):
    return SEQ_RESULT+json.dumps(receipt,sort_keys=True)

def seq_scan(comments,record):
    if type(comments) is not list or len(comments)>=100:
        raise ValueError('SEQ_MAIL_LIMIT')
    ready=None; commands=[]; replies=[]
    for c in comments:
        if type(c) is not dict or type(c.get('body')) is not str:
            raise ValueError('SEQ_MAIL_FORMAT')
        body=c['body']
        if not body.startswith((SEQ_READY,SEQ_COMMAND,SEQ_RESULT)):
            continue
        if (c.get('author_association')!='OWNER' or type(c.get('user')) is not dict or c['user'].get('id')!=REMOTE_OWNER_ID or
                type(c.get('id')) is not int or c['id']<=0 or len(body)>8192):
            raise ValueError('SEQ_AUTHOR')
        if record is None:
            raise ValueError('SEQ_ORPHAN')
        if body.startswith(SEQ_READY):
            if ready is not None or commands or body!=seq_ready_body(record):
                raise ValueError('SEQ_READY_MISMATCH')
            ready=c['id']
        elif body.startswith(SEQ_COMMAND):
            if ready is None or len(commands)!=len(replies) or len(commands)>=SEQ_LIMIT:
                raise ValueError('SEQ_COMMAND_ORDER')
            if c['id']<=(replies[-1][0] if replies else ready):
                raise ValueError('SEQ_COMMAND_ORDER')
            previous=pilot_digest(replies[-1][1]) if replies else None
            commands.append((c['id'],seq_parse(body[len(SEQ_COMMAND):],record,len(commands)+1,previous)))
        else:
            if len(commands)!=len(replies)+1 or c['id']<=commands[-1][0]:
                raise ValueError('SEQ_REPLY_ORDER')
            expected=seq_receipt(commands[-1][1])
            if body!=seq_body(expected):
                raise ValueError('SEQ_REPLY_MISMATCH')
            replies.append((c['id'],expected))
    return ready,commands,replies

def remote_command_template(record):
    return {'schema':1,'session_id':record['session_id'],'queue_sha256':record['queue_sha256'],
            'operation':REMOTE_OPERATION,'missing_a':[2,3],'missing_b':[2,5]}

def remote_parse_command(raw,record):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:
                raise ValueError('REMOTE_DUPLICATE_KEY')
            out[k]=v
        return out
    if type(raw) is not str or not 1<=len(raw)<=2048:
        raise ValueError('REMOTE_COMMAND_SIZE')
    obj=json.loads(raw,object_pairs_hook=unique)
    expected=remote_command_template(record)
    if type(obj) is not dict or set(obj)!=set(expected) or any(type(obj[k]) is not type(expected[k]) or obj[k]!=expected[k] for k in ('schema','session_id','queue_sha256','operation')):
        raise ValueError('REMOTE_COMMAND_IDENTITY')
    a,b=obj['missing_a'],obj['missing_b']
    for mask in (a,b):
        if type(mask) is not list or len(mask)!=2 or any(type(x) is not int or not 1<=x<=6 for x in mask) or not mask[0]<mask[1]:
            raise ValueError('REMOTE_MASK')
    if a[1]-a[0]!=1 or b[1]-b[0]<=1:
        raise ValueError('REMOTE_COMPARISON')
    return obj

def remote_expected(cmd):
    result={}
    for label,mask in (('complete',[]),('contiguous',cmd['missing_a']),('dispersed',cmd['missing_b'])):
        result[label]={'observed_minutes':8-len(mask),'adjacent_pairs':sum(i not in mask and i+1 not in mask for i in range(7))}
    return result

def remote_compute(cmd):
    result={}
    for label,mask in (('complete',[]),('contiguous',cmd['missing_a']),('dispersed',cmd['missing_b'])):
        rows=[(i,100+i,100+i,100+i,100+i,1) for i in range(8) if i not in mask]
        bars=aggregate_session_rows(rows,8,1)['bars']
        result[label]={'observed_minutes':len(bars),'adjacent_pairs':sum(b[0]-a[0]==1 for a,b in zip(bars,bars[1:]))}
    if result!=remote_expected(cmd):
        raise ValueError('REMOTE_COMPUTE_MISMATCH')
    return result

def seq_stats_validate(p):
    if (type(p) is not dict or set(p)!={'length','horizon','pattern','missing'} or
            type(p['length']) is not int or not 2<=p['length']<=60 or
            type(p['horizon']) is not int or p['horizon'] not in (1,5,15,30) or
            type(p['pattern']) is not str or p['pattern'] not in ('flat','alternating','step') or
            type(p['missing']) is not list or len(p['missing'])>8 or
            any(type(x) is not int or not 0<=x<p['length'] for x in p['missing']) or
            p['missing']!=sorted(set(p['missing']))):
        raise ValueError('SEQ_STATS_PARAMETERS')

def seq_stats_observations(p,compute=False):
    seq_stats_validate(p)
    length,h,pattern,missing=p['length'],p['horizon'],p['pattern'],set(p['missing'])
    prices=[100 if pattern=='flat' or (pattern=='alternating' and i%2==0) or
            (pattern=='step' and i<length//2) else 200 for i in range(length)]
    # Independent oracle: enumerate complete windows using sets and compute
    # returns exactly in units of 1/2 (prices are always 100 or 200).
    windows=[None if missing.intersection(range(i,i+h)) else prices[i+h-1]
             for i in range(0,length-length%h,h)]
    units=[2*(b-a)//a for a,b in zip(windows,windows[1:]) if a is not None and b is not None]
    n=len(units)
    total=sum(units)
    squares=sum(x*x for x in units)
    absolute=sum(abs(x) for x in units)
    complete=sum(x is not None for x in windows)
    possible=max(0,len(windows)-1)
    expected={'complete_bars':complete,'missing_windows':len(windows)-complete,
              'tail_minutes':length%h,'possible_pairs':possible,'observed_pairs':n,
              'unobserved_pairs':possible-n,'positive':sum(x>0 for x in units),
              'negative':sum(x<0 for x in units),'zero':sum(x==0 for x in units),
              'volume_sum':complete*h,
              'mean_return_ratio':[total,2*n] if n else None,
              'mean_absolute_return_ratio':[absolute,2*n] if n else None,
              'sample_return_variance_ratio':[n*squares-total*total,4*n*(n-1)] if n>1 else None}
    if compute:
        rows=[(i,c,c,c,c,1) for i,c in enumerate(prices) if i not in missing]
        result=describe_session_horizon([(length,rows)],h)
        if any(result[k]!=v for k,v in expected.items() if not k.endswith('_ratio')):
            raise ValueError('SEQ_STATS_COUNT_MISMATCH')
        for key,ratio_key in (('mean_return','mean_return_ratio'),
                              ('mean_absolute_return','mean_absolute_return_ratio'),
                              ('sample_return_sd','sample_return_variance_ratio')):
            ratio=expected[ratio_key]
            v=result[key]
            if ratio is None:
                if v is not None:
                    raise ValueError('SEQ_STATS_NULL_MISMATCH')
            elif v is None or not math.isclose(v*v if key=='sample_return_sd' else v,
                                                ratio[0]/ratio[1],rel_tol=1e-12,abs_tol=1e-15):
                raise ValueError('SEQ_STATS_VALUE_MISMATCH')
    return expected

def describe_session_horizon(sessions,horizon,*,float_prices=False):
    # Input sessions are independent (length, rows) pairs in normalized
    # integer price units. Weight complete bars/pairs equally, not dates.
    if type(sessions) not in (list,tuple) or not 1<=len(sessions)<=366:
        raise ValueError('STATS_SESSION_LIMIT')
    returns=[]
    bars_count=0
    volume_sum=0
    missing_windows=0
    tail_minutes=0
    possible_pairs=0
    positive=negative=zero=0
    for length,rows in sessions:
        result=aggregate_session_rows(rows,length,horizon,float_prices=float_prices)
        bars=result['bars']
        bars_count+=len(bars)
        missing_windows+=result['missing_windows']
        tail_minutes+=result['tail_minutes']
        possible_pairs+=max(0,length//horizon-1)
        previous=None
        for bar in bars:
            if any(v>10**18 for v in bar[1:]):
                raise ValueError('STATS_VALUE_LIMIT')
            volume_sum+=bar[5]
            if previous is not None and bar[0]-previous[0]==horizon:
                delta=bar[4]-previous[4]
                returns.append(delta/previous[4])
                positive+=delta>0
                negative+=delta<0
                zero+=delta==0
            previous=bar
    n=len(returns)
    mean=math.fsum(returns)/n if n else None
    return {'complete_bars':bars_count,'missing_windows':missing_windows,
            'tail_minutes':tail_minutes,'possible_pairs':possible_pairs,
            'observed_pairs':n,'unobserved_pairs':possible_pairs-n,
            'positive':positive,'negative':negative,'zero':zero,
            'mean_return':mean,
            'mean_absolute_return':math.fsum(abs(x) for x in returns)/n if n else None,
            'sample_return_sd':math.sqrt(math.fsum((x-mean)**2 for x in returns)/(n-1)) if n>1 else None,
            'volume_sum':volume_sum,'mean_volume':volume_sum/bars_count if bars_count else None}

def aggregate_session_rows(rows,session_minutes,horizon,*,float_prices=False):
    if type(session_minutes) is not int or not 1<=session_minutes<=1440 or type(horizon) is not int or horizon not in RESEARCH_HORIZONS:
        raise ValueError('SESSION_POLICY')
    if type(rows) not in (list,tuple) or len(rows)>session_minutes:
        raise ValueError('SESSION_ROWS')
    by_minute={}
    previous=-1
    for row in rows:
        if (type(row) not in (list,tuple) or len(row)!=6 or type(row[0]) is not int or type(row[5]) is not int or
                (any(type(v) is not float or not math.isfinite(v) for v in row[1:5]) if float_prices else any(type(v) is not int for v in row[1:5]))):
            raise ValueError('SESSION_ROW_SCHEMA')
        minute,o,h,l,c,v=row
        if not previous<minute<session_minutes or min(o,h,l,c)<=0 or h<max(o,l,c) or l>min(o,h,c) or v<0:
            raise ValueError('SESSION_ROW_INVALID')
        previous=minute
        by_minute[minute]=(o,h,l,c,v)
    bars=[]
    missing=0
    tail=session_minutes%horizon
    for start in range(0,session_minutes-tail,horizon):
        window=[by_minute.get(i) for i in range(start,start+horizon)]
        if any(x is None for x in window):
            missing+=1
            continue
        bars.append((start,window[0][0],max(x[1] for x in window),
                     min(x[2] for x in window),window[-1][3],sum(x[4] for x in window)))
    return {'bars':bars,'missing_windows':missing,'tail_minutes':tail,
            'missing_minutes':session_minutes-len(rows)}

def pilot_compare():
    # Two invented sessions, four and six minutes. Compare the correct
    # session-aware aggregation against an intentionally naive join.
    a=[(i,10,10,10,10,1) for i in range(4)]
    b=[(i,20,20,20,20,1) for i in range(6)]
    separate=[aggregate_session_rows(rows,len(rows),5) for rows in (a,b)]
    joined=aggregate_session_rows(a+[(i+4,*row[1:]) for i,row in enumerate(b)],10,5)
    result={'separate_complete_bars':sum(len(r['bars']) for r in separate),
            'separate_tail_minutes':sum(r['tail_minutes'] for r in separate),
            'separate_volume':sum(bar[5] for r in separate for bar in r['bars']),
            'joined_complete_bars':len(joined['bars']),
            'joined_tail_minutes':joined['tail_minutes'],
            'joined_volume':sum(bar[5] for bar in joined['bars']),
            'joined_cross_boundary_bars':sum(bar[0]<4<bar[0]+5 for bar in joined['bars'])}
    if result!=pilot_expected():
        raise ValueError('PILOT_COMPARISON_MISMATCH')
    return result

def pilot_expected():
    return {'separate_complete_bars':1,'separate_tail_minutes':5,'separate_volume':5,
            'joined_complete_bars':2,'joined_tail_minutes':0,'joined_volume':10,
            'joined_cross_boundary_bars':1}

def pilot_digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode('utf-8')).hexdigest()

def auto_remote_record(now,nonce):
    if type(now) is not int or now<1 or type(nonce) is not str or not re.fullmatch('[0-9a-f]{32}',nonce):
        raise ValueError('AUTO_REMOTE_GRANT')
    return {'schema':1,'scope':'SYNTHETIC_ONLY','grant_id':nonce,
            'issued_utc':now,'expires_utc':now+AUTO_REMOTE_SECONDS,
            'max_total_commands':12,'operations':list(AUTO_REMOTE_OPS),
            'market_access':'LOCKED','holdout':'LOCKED'}

OPS = ('adjacent-pair-missingness-v1', 'session-boundary-v1',
       'horizon-completeness-v1', 'descriptive-pattern-v1')


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def build_plan(record, steps, issued, seconds, *, parse, digest):
    if (type(record) is not dict or not _int(record.get('schema'), 2, 2) or
            record.get('operation') != 'SEQUENTIAL_SYNTHETIC' or
            record.get('scope') != 'SYNTHETIC_ONLY' or
            record.get('market_access') != 'LOCKED' or record.get('holdout') != 'LOCKED' or
            type(record.get('session_id')) is not str or not re.fullmatch(r'[0-9a-f]{32}', record['session_id']) or
            type(record.get('queue_sha256')) is not str or not re.fullmatch(r'[0-9a-f]{64}', record['queue_sha256']) or
            type(record.get('operations')) is not list or tuple(record['operations']) not in (OPS[:3], OPS) or
            not _int(record.get('max_commands'), 4, 4)):
        raise ValueError('PLAN_SESSION')
    if not _int(issued, 1, 2**53-1) or not _int(seconds, 1, 600):
        raise ValueError('PLAN_BUDGET')
    if type(steps) is not list or not 1 <= len(steps) <= 4:
        raise ValueError('PLAN_LENGTH')
    clean = []
    for n, step in enumerate(steps, 1):
        if type(step) is not dict or set(step) != {'operation', 'parameters'}:
            raise ValueError('PLAN_STEP')
        cmd = dict(schema=2, session_id=record['session_id'], queue_sha256=record['queue_sha256'],
                   sequence=n, previous_result_sha256=None if n == 1 else '0'*64, **step)
        parsed = parse(json.dumps(cmd, allow_nan=False), record, n, cmd['previous_result_sha256'])
        clean.append({k: parsed[k] for k in ('operation', 'parameters')})
    if len({digest(step) for step in clean}) != len(clean):
        raise ValueError('PLAN_DUPLICATE_STEP')
    plan = dict(schema=1, scope='SYNTHETIC_ONLY', session_id=record['session_id'],
                queue_sha256=record['queue_sha256'], issued=issued, expires=issued+seconds,
                steps=clean, ready_sha256=digest(record))
    return dict(plan, plan_sha256=digest(plan))


def next_action(plan, record, comments, now, *, parse, scan, digest):
    if type(plan) is not dict or not _int(plan.get('issued'), 1, 2**53-1) or not _int(plan.get('expires'), 2, 2**53+600):
        raise ValueError('PLAN_FORMAT')
    expected = build_plan(record, plan.get('steps'), plan['issued'], plan['expires']-plan['issued'], parse=parse, digest=digest)
    if digest(plan) != digest(expected):
        raise ValueError('PLAN_CHANGED')
    if not _int(now, plan['issued'], plan['expires']-1):
        return {'state': 'STOPPED', 'reason': 'PLAN_EXPIRED_OR_CLOCK', 'command': None}
    ready, commands, replies = scan(comments, record)
    if ready is None:
        return {'state': 'WAIT_READY', 'command': None}
    if len(commands) > len(plan['steps']) or len(replies) > len(commands) or len(commands)-len(replies) > 1:
        raise ValueError('PLAN_HISTORY')
    for index, (_, command) in enumerate(commands):
        if {k: command[k] for k in ('operation', 'parameters')} != plan['steps'][index]:
            raise ValueError('PLAN_HISTORY_CHANGED')
    if len(commands) != len(replies):
        return {'state': 'WAIT_RESULT', 'command': None}
    if len(replies) == len(plan['steps']):
        return {'state': 'COMPLETE', 'command': None}
    previous = digest(replies[-1][1]) if replies else None
    cmd = dict(schema=2, session_id=record['session_id'], queue_sha256=record['queue_sha256'],
               sequence=len(replies)+1, previous_result_sha256=previous, **plan['steps'][len(replies)])
    cmd = parse(json.dumps(cmd, allow_nan=False), record, len(replies)+1, previous)
    return {'state': 'PROPOSE_COMMAND', 'command': cmd}

READY='CTL_REMOTE_SEQUENCE_READY_V2\n'
COMMAND='CTL_REMOTE_SEQUENCE_COMMAND_V2\n'
RESULT='CTL_REMOTE_SEQUENCE_RESULT_V2\n'


def session_comments(comments, record, *, scan):
    """Validate every visible earlier complete session; never skip unknown history."""
    if type(comments) is not list or len(comments)>=100:
        raise ValueError('CONTROLLER_MAIL_LIMIT')
    batches=[]
    last=0
    seen=set()
    for item in comments:
        if (type(item) is not dict or type(item.get('id')) is not int or
                item['id']<=last or type(item.get('body')) is not str):
            raise ValueError('CONTROLLER_MAIL_ORDER')
        last=item['id']
        body=item['body']
        if body.startswith(READY):
            try:
                rec=json.loads(body.split('\n',2)[1])
                nonce=rec['session_id']
            except (ValueError,KeyError,TypeError,IndexError):
                raise ValueError('CONTROLLER_READY')
            if type(nonce) is not str or nonce in seen or len(batches)>=3:
                raise ValueError('CONTROLLER_SESSIONS')
            seen.add(nonce)
            batches.append((rec,[item]))
        elif body.startswith((COMMAND,RESULT)):
            if not batches:
                raise ValueError('CONTROLLER_ORPHAN')
            batches[-1][1].append(item)
    if not batches:
        return []
    for rec,items in batches[:-1]:
        ready,cmds,replies=scan(items,rec)
        if ready is None or len(cmds)!=4 or len(replies)!=4:
            raise ValueError('CONTROLLER_PRIOR_INCOMPLETE')
    rec,items=batches[-1]
    if rec!=record:
        raise ValueError('CONTROLLER_STALE_SESSION')
    scan(items,record)
    return items


def _read(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
        raise ValueError('CONTROLLER_FILE')
    with path.open('rb') as f:
        raw=f.read(8193)
    if len(raw)>8192:
        raise ValueError('CONTROLLER_SIZE')
    return json.loads(raw)


def _once(path,value):
    raw=json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False).encode()
    if len(raw)>8192:
        raise ValueError('CONTROLLER_SIZE')
    with path.open('xb') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def _directory(path):
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('CONTROLLER_LOCAL_ROOT')
    for p in reversed((path,*path.parents)):
        info=p.lstat()
        if not stat.S_ISDIR(info.st_mode) or p.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
            raise ValueError('CONTROLLER_LOCAL_ROOT')
    return path


def controller_tick(root,plan,record,*,read,post,live_record,allowed,now,parse,scan,digest):
    """Return one state; at most one POST. The caller owns trusted auth and transport.

    root must be a persistent private shared directory for cooperating controllers.
    allowed(plan,record) must check the actual owner's current grant.
    live_record(record) must independently re-fetch and validate queue and lease.
    read/post are bound to the fixed authorized PR #47, never model-provided URLs.
    """
    def guard():
        if allowed(plan,record) is not True:
            raise ValueError('CONTROLLER_APPROVAL')
        if digest(live_record(record))!=digest(record):
            raise ValueError('CONTROLLER_LIVE_CHANGED')
    guard()
    items=session_comments(read(),record,scan=scan)
    action=next_action(plan,record,items,now(),parse=parse,scan=scan,digest=digest)
    if action['state'] in ('STOPPED','WAIT_READY'):
        return action
    root=_directory(root)
    folder=root/record['session_id']
    folder.mkdir(exist_ok=True)
    folder=_directory(folder)
    binding=folder/'plan.json'
    try:
        _once(binding,plan)
    except FileExistsError:
        pass
    if digest(_read(binding))!=digest(plan):
        raise ValueError('CONTROLLER_PLAN_BOUND')
    _,commands,replies=scan(items,record)
    # A local intent precedes each post. Existing remote commands without
    # a matching local intent cannot be adopted by an active controller.
    for i,(_,cmd) in enumerate(commands,1):
        marker=folder/('send_%d.json'%i)
        if _read(marker)!={'plan_sha256':plan['plan_sha256'],'command_sha256':digest(cmd)}:
            raise ValueError('CONTROLLER_INTENT_MISMATCH')
    if action['state']!='PROPOSE_COMMAND':
        return action
    command=action['command']
    marker=folder/('send_%d.json'%command['sequence'])
    intent={'plan_sha256':plan['plan_sha256'],'command_sha256':digest(command)}
    # Revalidate immediately before claiming; if an earlier attempt has
    # an uncertain post, never send another command automatically.
    guard()
    current=session_comments(read(),record,scan=scan)
    fresh=next_action(plan,record,current,now(),parse=parse,scan=scan,digest=digest)
    if current!=items or fresh!=action:
        raise ValueError('CONTROLLER_TRANSCRIPT_CHANGED')
    try:
        _once(marker,intent)
    except FileExistsError:
        if _read(marker)!=intent:
            raise ValueError('CONTROLLER_INTENT_MISMATCH')
        return {'state':'POST_UNCERTAIN','command':None}
    # If interruption or revoke occurs after claim, the claim stays.
    guard()
    if session_comments(read(),record,scan=scan)!=items:
        raise ValueError('CONTROLLER_TRANSCRIPT_CHANGED')
    if next_action(plan,record,items,now(),parse=parse,scan=scan,digest=digest)!=action:
        return {'state':'STOPPED','command':None}
    body=COMMAND+json.dumps(command,sort_keys=True,ensure_ascii=True,separators=(',',':'))
    try:
        response=post(body)
    except Exception:
        return {'state':'POST_UNCERTAIN','command':None}
    after=session_comments(read(),record,scan=scan)
    _,seen,results=scan(after,record)
    n=command['sequence']
    if (type(response) is not dict or type(response.get('id')) is not int or
            len(seen)!=n or seen[-1]!=(response['id'],command)):
        return {'state':'POST_UNCERTAIN','command':None}
    return {'state':'POSTED','command':None,'comment_id':response['id']}
# END CTL V2 compatibility code.


def ctl_local_record(path):
    """Read only the explicitly selected local Runner authority/READY records."""
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink() or info.st_nlink!=1 or getattr(info,"st_file_attributes",0)&0x400:
        raise ValueError("CTL_LOCAL_RECORD_PATH")
    def unique(pairs):
        obj=dict(pairs)
        if len(obj)!=len(pairs):raise ValueError("CTL_LOCAL_RECORD_DUPLICATE")
        return obj
    with path.open("rb") as f:raw=f.read(8193)
    if len(raw)>8192:raise ValueError("CTL_LOCAL_RECORD_SIZE")
    value=json.loads(raw,object_pairs_hook=unique)
    if type(value)is not dict:raise ValueError("CTL_LOCAL_RECORD_FORMAT")
    return value

def ctl_runner_grant(root,now):
    grant=ctl_local_record(root/AUTO_REMOTE_FILE)
    if grant!=auto_remote_record(grant.get("issued_utc"),grant.get("grant_id")) or type(now)is not int or not grant["issued_utc"]<=now<grant["expires_utc"]:
        raise ValueError("CTL_RUNNER_GRANT_EXPIRED_OR_REVOKED")
    return grant

def ctl_context_record(context):
    account,pr,queue,lease,comments=(context[k] for k in ("account","pr","queue","lease","comments"))
    if type(account.get("id"))is not int or account["id"]!=REMOTE_OWNER_ID:
        raise ValueError("CTL_OWNER")
    if type(pr.get("number"))is not int or pr["number"]!=47 or pr.get("state")!="open" or pr.get("base",{}).get("repo",{}).get("full_name")!="mibesamiti-png/Chappy-Trading-Lab":
        raise ValueError("CTL_PR")
    digest=trading_lab_queue_digest(queue,lease)
    mailbox=trading_lab_mailbox_progress(comments,include_state=True)
    ready=[c for c in comments if c["body"].startswith(SEQ_READY)]
    if not ready:raise ValueError("CTL_WAIT_READY")
    record=json.loads(ready[-1]["body"].split("\n",2)[1])
    if record["queue_sha256"]!=digest:raise ValueError("CTL_QUEUE_CHANGED")
    items=session_comments(comments,record,scan=seq_scan)
    return record,mailbox,items

def ctl_fixed_steps(record):
    steps=[{"operation":OPS[0],"parameters":{"missing_a":[2,3],"missing_b":[2,5]}},
           {"operation":OPS[1],"parameters":{}},
           {"operation":OPS[2],"parameters":{"horizon":5,"missing":7}}]
    steps.append({"operation":OPS[3],"parameters":{"length":10,"horizon":5,"pattern":"alternating","missing":[]}}
                 if OPS[3] in record["operations"] else {"operation":OPS[2],"parameters":{"horizon":30,"missing":0}})
    return steps

class TradingLabControllerSession:
    """Single bounded synthetic session using the existing D4 controller.
    The caller provides trusted, fixed endpoint transport. The preparation
    itself cannot post; start requires explicit approval of the exact plan."""
    def __init__(self,runner_root,read_context,read_comments,post,now,stopped=lambda:False):
        self.root=local_folder(str(runner_root));self.context=read_context;self.read=read_comments;self.post=post;self.now=now;self.stopped=stopped
        self.grant=ctl_runner_grant(self.root,now())
        context=read_context()
        self.record,mail,items=ctl_context_record(context)
        self.prior_evidence=ctl_prior_evidence(context["comments"],self.record)
        self.proposal=None
        if mail["mailbox_state"]!="FRESH_READY_REPORTED":raise ValueError("CTL_NEW_READY_REQUIRED")
        self.batch=mail["sessions"]
        self.ready_path=seq_batch_path(self.root,self.batch)/SEQ_FILE
        local_folder(str(self.ready_path.parent))
        if ctl_local_record(self.ready_path)!=self.record:raise ValueError("CTL_LOCAL_READY_MISMATCH")
        self.plan=build_plan(self.record,ctl_fixed_steps(self.record),now(),600,parse=seq_parse,digest=pilot_digest)
        self.journal=self.root/"hub-controller-v2"
        self.approved=False;self.finished=False
    def preview(self):
        return {"scope":"SYNTHETIC_ONLY","session":self.batch,"plan":self.plan,
                "runner_grant_expires":self.grant["expires_utc"],
                "limits":"固定PR47のみ、4件、600秒、他の制御主体との同時実行禁止",
                "market_access":"LOCKED","holdout":"LOCKED","ai_proposal":self.proposal}
    def proposal_prompt(self):
        if self.approved or self.finished or self.proposal is not None:raise ValueError("CTL_PROPOSAL_STATE")
        self._local_gate()
        return ctl_proposal_prompt(self.record,self.prior_evidence)
    def apply_proposal(self,raw):
        if self.approved or self.finished or self.proposal is not None:raise ValueError("CTL_PROPOSAL_STATE")
        self._local_gate()
        # The plan may not be adopted after the runner/session has changed.
        context=self.context()
        current,mail,_=ctl_context_record(context)
        if current!=self.record or mail["mailbox_state"]!="FRESH_READY_REPORTED" or ctl_prior_evidence(context["comments"],self.record)!=self.prior_evidence:
            raise ValueError("CTL_SESSION_CHANGED")
        proposal,plan=ctl_validate_proposal(raw,self.record,self.prior_evidence,self.now())
        self.proposal=proposal;self.plan=plan
        return self.preview()
    def start(self,approved_plan_sha256,*,exclusive_confirmed=False):
        if self.approved or self.finished or exclusive_confirmed is not True or approved_plan_sha256!=self.plan["plan_sha256"]:
            raise ValueError("CTL_EXPLICIT_PLAN_APPROVAL_REQUIRED")
        self._local_gate()
        self.journal.mkdir(exist_ok=True)
        local_folder(str(self.journal))
        self.approved=True
    def _local_gate(self):
        local_folder(str(self.root))
        if self.stopped() or not self.plan["issued"]<=self.now()<self.plan["expires"] or ctl_runner_grant(self.root,self.now())!=self.grant:
            raise ValueError("CTL_STOP_OR_GRANT_CHANGED")
        local_folder(str(self.ready_path.parent))
        if ctl_local_record(self.ready_path)!=self.record:raise ValueError("CTL_LOCAL_READY_CHANGED")
    def _local_gate_for_cycle(self,grant):
        local_folder(str(self.root))
        if self.stopped() or ctl_runner_grant(self.root,self.now())!=grant:
            raise ValueError("CTL_CYCLE_GRANT_CHANGED")
    def _allowed(self,plan,record):
        if not self.approved or self.finished or plan!=self.plan or record!=self.record:return False
        self._local_gate()
        return True
    def _completed_prefix(self,comments):
        # A later READY is legal only after the exact original four replies.
        # Never let a new session become writable under the earlier grant.
        trading_lab_mailbox_progress(comments,include_state=True)
        found=False
        for i,item in enumerate(comments):
            if not item["body"].startswith(SEQ_READY):continue
            obj=json.loads(item["body"].split("\n",2)[1])
            if found:
                prefix=comments[:i]
                _,commands,replies=seq_scan(session_comments(prefix,self.record,scan=seq_scan),self.record)
                if len(commands)!=4 or len(replies)!=4:raise ValueError("CTL_PREVIOUS_SESSION_INCOMPLETE")
                return prefix
            if obj==self.record:found=True
        if not found:raise ValueError("CTL_READY_MISSING")
        return comments
    def _read_current(self):
        self.last_verified_prefix=self._completed_prefix(self.read())
        return self.last_verified_prefix
    def completion_evidence(self):
        if not self.finished or not hasattr(self,"last_verified_prefix"):raise ValueError("CTL_COMPLETION_NOT_OBSERVED")
        rows=ctl_verified_history(self.last_verified_prefix)["sessions"]
        row=next((x for x in rows if x["session_id"]==self.record["session_id"]),None)
        if row is None or len(row["results"])!=4 or [x["step"] for x in row["results"]]!=self.plan["steps"]:
            raise ValueError("CTL_COMPLETION_NOT_OBSERVED")
        return row
    def _live(self,record):
        self._local_gate()
        context=self.context()
        current,_,_=ctl_context_record(context)
        if current!=record:
            prefix=self._completed_prefix(context["comments"])
            _,commands,replies=seq_scan(session_comments(prefix,record,scan=seq_scan),record)
            if len(commands)!=4 or len(replies)!=4:raise ValueError("CTL_SESSION_CHANGED")
        return record
    def _post(self,body):
        # The upstream controller has already durably claimed this exact
        # command. Recheck local grant/time immediately before transmission.
        self._local_gate()
        return self.post(body)
    def tick(self):
        if not self.approved or self.finished:raise ValueError("CTL_NOT_RUNNING")
        try:
            result=controller_tick(self.journal,self.plan,self.record,read=self._read_current,post=self._post,
                live_record=self._live,allowed=self._allowed,now=self.now,parse=seq_parse,scan=seq_scan,digest=pilot_digest)
            if result["state"] in ("COMPLETE","STOPPED","POST_UNCERTAIN"):self.finished=True
            return result
        except Exception:
            self.finished=True
            raise


def ctl_run_session(session,*,notify=lambda _:None,wait,stopped):
    """Finite driver. No AI calls while waiting and no automatic retry of errors."""
    sent=0
    for _ in range(60):
        if stopped():return {"state":"STOPPED","sent":sent}
        result=session.tick()
        state=result["state"]
        if state=="POSTED":sent+=1
        notify({"state":state,"sent":sent,"comment_id":result.get("comment_id")})
        if state in ("COMPLETE","STOPPED","POST_UNCERTAIN"):return {"state":state,"sent":sent}
        if state not in ("POSTED","WAIT_RESULT","WAIT_READY"):raise ValueError("CTL_DRIVER_STATE")
        if wait(10):return {"state":"STOPPED","sent":sent}
    return {"state":"CHECK_LIMIT","sent":sent}


def ctl_prior_evidence(comments,record):
    """Only exact verified synthetic replies from completed earlier sessions.
    Never expose comment prose, account identifiers, private paths or tokens."""
    trading_lab_mailbox_progress(comments,include_state=True)
    batches=[];current=None
    for item in comments:
        body=item["body"]
        if body.startswith(SEQ_READY):
            current=(json.loads(body.split("\n",2)[1]),[])
            batches.append(current)
        if current is not None and body.startswith((SEQ_READY,SEQ_COMMAND,SEQ_RESULT)):
            current[1].append(item)
    evidence=[]
    for rec,items in batches:
        _,commands,replies=seq_scan(items,rec)
        if rec==record:return evidence
        if len(commands)!=4 or len(replies)!=4:raise ValueError("CTL_PRIOR_INCOMPLETE")
        for (_,cmd),(_,reply) in zip(commands,replies):
            evidence.append({"operation":cmd["operation"],"parameters":cmd["parameters"],"observations":reply["observations"]})
    raise ValueError("CTL_READY_MISSING")

def ctl_proposal_prompt(record,evidence):
    if not evidence or len(evidence)>8:raise ValueError("CTL_PRIOR_RESULTS_REQUIRED")
    scope={"operations":record["operations"],"prior_verified_synthetic_results":evidence}
    return ("人工データ試験の次の計画を提案してください。以前の試験と同じ操作・引数の組合せは禁止。"
        "科学研究、実市場、2026年、任意コード、パス、URL、ツール利用は禁止。"
        "既存の検証結果は人工計算だけの証拠であり、市場の結論ではありません。"
        "JSONのみを返す。形式は {\"summary\":\"目的と限界（日本語、400文字以内）\",\"steps\":[{\"operation\":\"...\",\"parameters\":{}}]}。"
        "stepsは異なる4件。使用可能な操作と引数："
        "adjacent-pair-missingness-v1: missing_a/missing_bは1..6の昇順整数2個ずつ、A隣接、B非隣接。"
        "session-boundary-v1: 空のparameters。"
        "horizon-completeness-v1: horizon=1/5/15/30、missing=0..29の整数。"
        "descriptive-pattern-v1: length=2..60、horizon=1/5/15/30、pattern=flat/alternating/step、"
        "missing=0..length-1の昇順の異なる整数最大8件。"
        "現セッションに許可されている操作のみ。\n"+json.dumps(scope,ensure_ascii=False,sort_keys=True))

def ctl_validate_proposal(raw,record,evidence,now):
    """Validate AI data, never execute text or derive authorization from it."""
    if not evidence or len(evidence)>8:raise ValueError("CTL_PRIOR_RESULTS_REQUIRED")
    def unique(pairs):
        value=dict(pairs)
        if len(value)!=len(pairs):raise ValueError("CTL_PROPOSAL_DUPLICATE_KEY")
        return value
    def reject(_):raise ValueError("CTL_PROPOSAL_CONSTANT")
    if not isinstance(raw,str) or len(raw.encode("utf-8"))>8192:raise ValueError("CTL_PROPOSAL_SIZE")
    proposal=json.loads(raw,object_pairs_hook=unique,parse_constant=reject)
    if type(proposal)is not dict or set(proposal)!={"summary","steps"} or not isinstance(proposal["summary"],str) or not 1<=len(proposal["summary"].strip())<=400 or len(proposal["summary"])>400 or type(proposal["steps"])is not list or len(proposal["steps"])!=4:
        raise ValueError("CTL_PROPOSAL_FORMAT")
    plan=build_plan(record,proposal["steps"],now,600,parse=seq_parse,digest=pilot_digest)
    prior={pilot_digest({"operation":x["operation"],"parameters":x["parameters"]}) for x in evidence}
    if any(pilot_digest(x) in prior for x in plan["steps"]):raise ValueError("CTL_PROPOSAL_REPEATS_PRIOR_STEP")
    return {"summary":proposal["summary"],"steps":plan["steps"],"evidence_sha256":pilot_digest(evidence),
            "status":"VALIDATED_PROPOSAL_NOT_AUTHORIZED"},plan


def ctl_run_cycles(initial,*,max_sessions,propose,prepare,notify=lambda _:None,wait,stopped,now):
    """Explicitly approved finite synthetic research scope, not arbitrary autonomy.
    No automatic retry, no adoption of a partially executed foreign session."""
    if type(max_sessions)is not int or not 1<=max_sessions<=min(2,4-initial.batch):
        raise ValueError("CTL_CYCLE_LIMIT")
    if initial.approved or initial.finished or initial.proposal is not None or not initial.prior_evidence:
        raise ValueError("CTL_CYCLE_INITIAL_STATE")
    begin=now();deadline=min(begin+1200,initial.grant["expires_utc"])
    initial_grant=initial.grant
    queue_digest=initial.record["queue_sha256"]
    allowed_operations=tuple(initial.record.get("operations",()))
    session=initial;completed=0;calls=0;sent=0
    def check():
        return not stopped() and begin<=now()<deadline
    def result(state):
        return {"state":state,"completed_sessions":completed,"proposal_requests":calls,"sent":sent}
    for index in range(max_sessions):
        if not check():return result("STOPPED")
        if session.grant!=initial_grant or session.record["queue_sha256"]!=queue_digest or session.batch!=initial.batch+index or tuple(session.record.get("operations",()))!=allowed_operations:
            raise ValueError("CTL_CYCLE_SCOPE_CHANGED")
        previous_stop=getattr(session,"stopped",lambda:False)
        session.stopped=lambda old=previous_stop:old() or not check()
        prompt=session.proposal_prompt()
        # Caller must durably reserve the one request for this session.
        calls+=1
        notify({"state":"AI_PLANNING","session":session.batch})
        raw=propose(session,prompt)
        if not check():return result("STOPPED")
        preview=session.apply_proposal(raw)
        notify({"state":"PLAN_VALIDATED","session":session.batch,"preview":preview})
        if not check():return result("STOPPED")
        session.start(preview["plan"]["plan_sha256"],exclusive_confirmed=True)
        run=ctl_run_session(session,notify=lambda data:notify(dict(data,session=session.batch)),
                            wait=wait,stopped=lambda:not check())
        sent+=run["sent"]
        if run["state"]!="COMPLETE":return result(run["state"])
        completed+=1
        notify({"state":"SESSION_COMPLETE","session":session.batch,"completed_sessions":completed,
                "evidence":session.completion_evidence()})
        if index+1==max_sessions:return result("COMPLETE")
        # Wait only for a new READY, never treat an incomplete previous
        # transcript, changed grant, or another controller's commands as work.
        next_session=None
        for _ in range(60):
            if not check():return result("STOPPED")
            session._local_gate_for_cycle(initial_grant)
            ctx=session.context()
            rec,mail,items=ctl_context_record(ctx)
            if rec["queue_sha256"]!=queue_digest:raise ValueError("CTL_CYCLE_SCOPE_CHANGED")
            if mail["sessions"]==session.batch:
                if rec!=session.record or mail["mailbox_state"] not in ("WAIT_NEW_READY","PROTOCOL_LIMIT"):raise ValueError("CTL_CYCLE_TRANSCRIPT_CHANGED")
            elif mail["sessions"]==session.batch+1 and mail["mailbox_state"]=="FRESH_READY_REPORTED":
                next_session=prepare()
                if next_session.record!=rec or next_session.batch!=session.batch+1:raise ValueError("CTL_CYCLE_SCOPE_CHANGED")
                break
            else:raise ValueError("CTL_CYCLE_TRANSCRIPT_CHANGED")
            notify({"state":"WAIT_NEXT_READY","session":session.batch+1})
            if wait(10):return result("STOPPED")
        if next_session is None:return result("CHECK_LIMIT")
        session=next_session
    return result("COMPLETE")


def ctl_verified_history(comments):
    """Recompute synthetic expected replies using the pinned Runner scanner.
    A verified reply is not proof that a particular local Hub sent the command,
    nor evidence for market research. Read-only even after the protocol limit."""
    trading_lab_mailbox_progress(comments,include_state=True)
    batches=[]
    for row in comments:
        body=row["body"]
        if body.startswith(SEQ_READY):batches.append((json.loads(body.split("\n",2)[1]),[row]))
        elif body.startswith((SEQ_COMMAND,SEQ_RESULT)):batches[-1][1].append(row)
    out=[]
    for record,rows in batches:
        ready,commands,replies=seq_scan(rows,record)
        results=[]
        for (cid,cmd),(rid,reply) in zip(commands,replies):
            results.append({"command_id":cid,"result_id":rid,"step":{k:cmd[k] for k in ("operation","parameters")},
                            "observations":reply["observations"],"result_sha256":pilot_digest(reply)})
        out.append({"session_id":record["session_id"],"ready_comment_id":ready,"commands":len(commands),
                    "results":results,"pending":len(commands)-len(results)})
    count=sum(len(x["results"]) for x in out)
    return {"schema":"ctl-hub-verified-history-v1","source":"PR47_SYNTHETIC_TRANSCRIPT","sessions":out,
            "verified_replies":count,"limit":12,"market_access":"LOCKED","holdout":"LOCKED",
            "note":"公開人工通信の期待値一致。Hubによる送信主体・実市場・科学研究の成功は証明しない。"}

class CtlCycleHistory:
    """Small durable report, separate from the upstream send-intent ledger.
    Persist significant events before continuing; no resume authority."""
    def __init__(self,store,run_id,scope,now):
        self.store=store;self.id=run_id;self.now=now
        self.data={"schema":"ctl-hub-cycle-report-v1","id":run_id,"scope":dict(scope),
                   "state":"RUNNING","started":now(),"updated":now(),"events":[],"result":None}
        self.save()
    def save(self):
        from copy import deepcopy
        self.data["updated"]=self.now()
        snapshot=deepcopy(self.data)
        def record(s):
            history=s.setdefault("ctl_cycle_history",{})
            history[self.id]=snapshot
            # Keep the latest 20 reports; send-intent journals are untouched.
            for rid in list(history)[:-20]:history.pop(rid)
        self.store.change(record)
    def event(self,data):
        if self.data["state"]!="RUNNING":raise ValueError("CTL_REPORT_CLOSED")
        if data["state"] not in ("AI_PLANNING","PLAN_VALIDATED","POSTED","SESSION_COMPLETE"):return
        if len(self.data["events"])>=20:raise ValueError("CTL_REPORT_LIMIT")
        self.data["events"].append(dict(data));self.save()
    def finish(self,result):
        if self.data["state"]!="RUNNING":raise ValueError("CTL_REPORT_CLOSED")
        self.data["state"]=result["state"];self.data["result"]=dict(result);self.save()
    def fail(self,error):
        self.finish({"state":"NEEDS_REVIEW","reason":error})
def ctl_saved_cycle_reports(state,*,running=False):
    from copy import deepcopy
    rows=[]
    for report in reversed(list(state.get("ctl_cycle_history",{}).values())):
        row=deepcopy(report)
        if row["state"]=="RUNNING" and not running:
            row["state"]="INTERRUPTED_UNVERIFIED"
            row["result"]={"state":"INTERRUPTED_UNVERIFIED","reason":"保存済み終了記録なし。自動再開しない。"}
        rows.append(row)
    return rows


def ctl_startup_status_history(comments):
    """Read only the fixed Runner v0.8.45 startup status contract.
    Reported PASS is not original Work identity or scientific authorization."""
    from app.siwc_protocol import ProtocolError
    marker="CTL001_STARTUP_STATUS_V1\n"
    local_keys=("completed_task_ids","pilot_receipts","selected_db")
    dep_keys=("exchange_calendars","numpy","pandas","pyarrow","sqlite")
    dep_codes=("PASS","NOT_INSTALLED","FAIL_IMPORT","FAIL_PERMISSION","FAIL_OPERATION",
               "FAIL_TIMEOUT","FAIL_IO","FAIL_RECEIPT")
    def unique(pairs):
        value=dict(pairs)
        if len(value)!=len(pairs):raise ValueError()
        return value
    try:
        if type(comments)is not list or len(comments)>=100:raise ValueError()
        last=0;ids=set();reports=[]
        for row in comments:
            if type(row)is not dict or type(row.get("id"))is not int or row["id"]<=last or type(row.get("body"))is not str:raise ValueError()
            last=row["id"];body=row["body"]
            if not body.startswith(marker):continue
            if row.get("author_association")!="OWNER" or type(row.get("user",{}).get("id"))is not int or row["user"]["id"]!=REMOTE_OWNER_ID or len(body.encode("utf-8"))>8192:raise ValueError()
            obj=json.loads(body[len(marker):],object_pairs_hook=unique)
            if type(obj)is not dict or set(obj)!={"schema","scope","report_id","version","local_checks","dependency_checks",
                "ctl001","original_work","research_access","holdout","market_member_reads"}:raise ValueError()
            if type(obj["schema"])is not int or obj["schema"]!=1 or obj["scope"]!="PUBLIC_FIXED_STARTUP_STATUS_ONCE" or not re.fullmatch(r"[0-9a-f]{64}",obj["report_id"]) or obj["report_id"] in ids or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}",obj["version"]):raise ValueError()
            if obj["ctl001"]!="BLOCKED" or obj["original_work"]!="UNVERIFIED" or obj["research_access"]!="LOCKED" or obj["holdout"]!="LOCKED" or type(obj["market_member_reads"])is not int or obj["market_member_reads"]!=0:raise ValueError()
            local=obj["local_checks"];deps=obj["dependency_checks"]
            if type(local)is not dict or set(local)!=set(local_keys) or any(type(v)is not str or v not in ("PASS","FAIL","UNVERIFIED") for v in local.values()):raise ValueError()
            if type(deps)is not dict or set(deps)!=set(dep_keys) or any(type(v)is not str or v not in dep_codes for v in deps.values()):raise ValueError()
            ids.add(obj["report_id"]);reports.append({"comment_id":last,**obj})
        latest=reports[-1] if reports else None
        blockers=["元WorkのDB/成果との同一性と独立AI引き継ぎが未検証","科学研究の共有実行権・別途許可未確認"]
        if latest:
            blockers += [k+": "+v for k,v in latest["local_checks"].items() if v!="PASS"]
            blockers += [k+": "+v for k,v in latest["dependency_checks"].items() if v!="PASS"]
        else:blockers.append("固定起動時報告なし")
        return {"schema":"ctl-hub-startup-observation-v1","source":"PR47_RUNNER_REPORTED_STATUS","reports":reports,
                "latest":latest,"blockers":blockers,"ctl001":"BLOCKED","research_access":"LOCKED","holdout":"LOCKED",
                "note":"Runner側の報告。現PCの再測定、Work環境の同一性、科学研究権限は証明しない。"}
    except (ValueError,TypeError,KeyError,AttributeError,UnicodeError,RecursionError):
        raise ProtocolError("CTL-001起動時報告の形式または範囲が不正です") from None


# H07/H10: local, non-authorizing update/launch evidence. No network.
UPDATE_CONTINUITY_KEYS=("books","selected_conversations","drafts","projects","runs",
                        "usage_daily","usage_project_daily","usage_limits",
                        "ctl_cycle_history","ctl_last_cycle","ctl_runner_folder",
                        "integrated_github_target","integrated_update_settings",
                        "github_project_write_holds_v1","github_project_write_reviews_v1",
                        "file_backups","installed_offline_cycle_pilot_v1","sandbox_settings")
def update_continuity(state):
    return {k:hashlib.sha256(json.dumps(state.get(k),sort_keys=True,ensure_ascii=True,
              separators=(",",":"),allow_nan=False).encode()).hexdigest() for k in UPDATE_CONTINUITY_KEYS}

def integrated_target_config(repo,branch,base):
    from app.github_mcp_bridge import GitHubReadBridge
    parts=repo.split("/")
    if len(parts)!=2:raise ValueError("GITHUB_TARGET")
    GitHubReadBridge(*parts,"refs/heads/"+branch)
    GitHubReadBridge(*parts,"refs/heads/"+base)
    if any(len(x)>240 for x in (repo,branch,base)):raise ValueError("GITHUB_TARGET")
    return {"repository":repo,"branch":branch,"base":base}

def _update_installation_id(root):
    # Stored only in the private local vault; never include a local path in
    # diagnostics or use this as a proof of exclusive process ownership.
    return hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest()

def record_update_intent(store,root,old,manifest,automatic,now):
    from app import integrated_update as update
    import uuid
    channel=update.channel_for(root)
    update.validate(manifest,channel=channel)
    if type(old)is not int or old<1 or manifest["revision"]<=old or type(automatic)is not bool or not re.fullmatch(r"[0-9a-f]{64}",manifest["manifest_hash"]):
        raise ValueError("UPDATE_INTENT")
    def record(s):
        if s.get("integrated_update_intent"):raise ValueError("UPDATE_INTENT_PENDING")
        s["integrated_update_intent"]={"id":uuid.uuid4().hex,"from":old,"to":manifest["revision"],
            "commit":manifest["commit"],"channel":channel,"manifest_hash":manifest["manifest_hash"],"files":dict(manifest["files"]),
            "automatic":automatic,"started":now,"installation":_update_installation_id(root),
            "continuity":update_continuity(s)}
    store.change(record)

def measure_update_launch(store,root,now):
    from app import integrated_update as update
    root=Path(root).resolve()
    state=store.read();intent=state.get("integrated_update_intent")
    if intent is None:return None
    if intent.get("installation")!=_update_installation_id(root):
        # A different installation using the same history must not consume
        # or certify the pending record.
        return None
    # Do not infer successful helper restart or external AI access from a
    # subsequent GUI initialization, even when the installed bytes match.
    channel=update.channel_for(root)
    if intent.get("channel",update.CHANNEL)!=channel:raise ValueError("UPDATE_CHANNEL_CHANGED")
    expected=update.validate({"channel":channel,"commit":intent["commit"],"revision":intent["to"],"files":intent["files"]},channel=channel)
    actual=int(update.safe(root,update.VERSION).read_text().strip())
    checks={}
    for name,digest in expected["files"].items():
        p=update.safe(root,name)
        checks[name]=p.is_file() and p.stat().st_size<=update.MAX_FILE and hashlib.sha256(p.read_bytes()).hexdigest()==digest
    current=update_continuity(state)
    # Older installations did not measure the added safety records. Do not
    # fabricate their before-update hashes or infer that missing means empty.
    previous=intent.get("continuity")
    if not isinstance(previous,dict):raise ValueError("UPDATE_CONTINUITY_FORMAT")
    unmeasured=[k for k in UPDATE_CONTINUITY_KEYS if k not in previous]
    continuity={k:current[k]==previous[k] if k in previous else None for k in UPDATE_CONTINUITY_KEYS}
    matched=actual==intent["to"] and all(checks.values()) and all(v is True for v in continuity.values()) and not update.journal(root,update.PENDING).exists()
    receipt={"schema":"chappy-update-launch-v1","id":intent["id"],"from":intent["from"],"target":intent["to"],
             "observed_revision":actual,"commit":intent["commit"],"manifest_hash":intent["manifest_hash"],
             "automatic_requested":intent["automatic"],"observed_at":now,
             "state":"MATCHED_AT_GUI_LAUNCH" if matched else "NEEDS_REVIEW",
             "files_matched":sum(checks.values()),"files_total":len(checks),
             "mismatched_files":[k for k,v in checks.items() if not v],
             "continuity":continuity,"continuity_unmeasured":unmeasured,"helper_restart_verified":False,
             "note":"GUI初期化後のローカル照合。自動再起動の主体・API認証・無人運転は未証明。"}
    def record(s):
        if s.get("integrated_update_intent")!=intent:raise ValueError("UPDATE_INTENT_CHANGED")
        s.pop("integrated_update_intent")
        s["integrated_update_receipts"]=(s.get("integrated_update_receipts",[])+[receipt])[-20:]
    store.change(record)
    return receipt

def update_retry_allowed(state,manifest):
    # A mismatch is not resolved by repeatedly applying the same release.
    if state.get("integrated_update_intent"):return False
    rows=state.get("integrated_update_receipts",[])
    return not any(x.get("manifest_hash")==manifest.get("manifest_hash") and x.get("state")!="MATCHED_AT_GUI_LAUNCH" for x in rows[-20:])


def development_acceptance_overview(state,ledger_rows):
    """Read-only view; imported external progress never qualifies as a Hub run."""
    from app.ai_collaboration import development_usage_evidence,validate_development_acceptance
    from app.siwc_protocol import ProtocolError
    rows=[]
    for rid,run in state.get("runs",{}).items():
        receipt=run.get("development_acceptance")
        if run.get("provider")!="Batch" or not isinstance(receipt,dict):continue
        project=state.get("projects",{}).get(run.get("project"),{})
        scope_ok=project.get("acceptance_fixture") is True and project.get("root")==run.get("batch_root")
        try:validate_development_acceptance(run["batch_snapshot"])
        except (ProtocolError,ValueError,KeyError,TypeError,AttributeError):scope_ok=False
        usage=development_usage_evidence(run,ledger_rows)
        local_pass=(scope_ok and run.get("state")=="completed" and
                    receipt.get("schema")=="chappy-development-acceptance-v1" and receipt.get("status")=="PASS_LIMITED" and
                    receipt.get("checkpoint_reload_verified") is True and receipt.get("stages")==6 and receipt.get("measured_jobs")==2 and
                    all(receipt.get(k) is True for k in ("writes_match","cross_job_read","review_reads")) and
                    run.get("batch_integrity")=={"state":"MATCHED","jobs":2} and usage["state"]=="LOCAL_LEDGER_MATCHED")
        rows.append({"run_id":rid,"day":run.get("day",""),"revision":run.get("development_acceptance_revision"),
                     "state":"LOCAL_ACCEPTANCE_RECORDED" if local_pass else "NOT_VERIFIED",
                     "receipt":receipt,"ledger":usage,"scope_matches":scope_ok})
    return {"schema":"chappy-development-acceptance-overview-v1","records":list(reversed(rows)),
            "note":"私有保存記録の照合。模擬CIは実機記録に加算しない。現在の成果ファイル、プロセス再起動、GitHub書込み、Windows Docker、外部の独立証明は対象外。正式ゲートは変更しない。"}


def local_acceptance_summary(state,ledger_rows):
    """Allowlisted historical local evidence, never a release or live attestation."""
    from app.ai_collaboration import development_usage_evidence,validate_docker_acceptance,project_batch_evidence
    from app.siwc_protocol import ProtocolError
    routes={name:{"recorded":0,"not_verified":0} for name in
            ("fixed_development","windows_docker","other_docker","windows_debug","other_debug","general_project")}
    from app.foundation_python import debug_acceptance_receipt
    projects=state.get("projects",{})
    for rid,run in state.get("runs",{}).items():
        if not isinstance(run,dict):continue
        if run.get("provider")=="Debug" and "debug_acceptance" in run:
            host=run.get("debug_acceptance_host_os")
            route="windows_debug" if host=="nt" else "other_debug"
            ok=False
            try:
                receipt=debug_acceptance_receipt(run,ledger_rows)
                ok=(host in ("nt","posix") and receipt==run["debug_acceptance"] and
                    receipt.get("status")=="PASS_LIMITED" and receipt.get("automatic_actions")==3)
            except (ProtocolError,ValueError,KeyError,TypeError,AttributeError,IndexError):pass
            routes[route]["recorded" if ok else "not_verified"]+=1
        if run.get("provider")!="Batch":continue
        if "project_batch_evidence" in run:
            ok=False
            try:
                receipt=project_batch_evidence(run,ledger_rows)
                project=projects.get(run.get("project"),{})
                ok=(receipt==run["project_batch_evidence"] and receipt.get("state")=="LOCAL_PROJECT_EVIDENCE_MATCHED" and
                    isinstance(project,dict) and bool(project.get("root")) and project["root"]==run.get("batch_root") and
                    not project.get("acceptance_fixture") and not any(k in run for k in ("development_acceptance","docker_acceptance")))
            except (ProtocolError,ValueError,KeyError,TypeError,AttributeError,IndexError):pass
            routes["general_project"]["recorded" if ok else "not_verified"]+=1
        if "development_acceptance" in run:
            ok=False
            try:
                rows=development_acceptance_overview({"runs":{rid:run},"projects":projects},ledger_rows)["records"]
                ok=len(rows)==1 and rows[0]["state"]=="LOCAL_ACCEPTANCE_RECORDED"
                receipt=run["development_acceptance"]
                snap=run["batch_snapshot"]
                ok=ok and receipt.get("source_commit")==snap["commit"] and receipt.get("source_blob")==snap["blob_sha"]
            except (ProtocolError,ValueError,KeyError,TypeError,AttributeError):ok=False
            routes["fixed_development"]["recorded" if ok else "not_verified"]+=1
        if "docker_acceptance" in run:
            receipt=run.get("docker_acceptance")
            receipt=receipt if isinstance(receipt,dict) else {}
            host=run.get("batch_isolation_host_os")
            route="windows_docker" if host=="nt" else "other_docker"
            ok=False
            try:
                snap=run["batch_snapshot"];validate_docker_acceptance(snap)
                project=projects.get(run.get("project"),{})
                q=receipt.get("qualification",{});checks=q.get("checks",[])
                usage=development_usage_evidence(run,ledger_rows,jobs=1)
                ok=(host in ("nt","posix") and receipt.get("host_os")==host and
                    project.get("acceptance_fixture") is True and bool(project.get("root")) and
                    project.get("root")==run.get("batch_root") and run.get("state")=="completed" and
                    receipt.get("schema")=="chappy-docker-acceptance-v1" and receipt.get("status")=="PASS_LIMITED" and
                    receipt.get("source_commit")==snap["commit"] and receipt.get("source_blob")==snap["blob_sha"] and
                    q==run.get("batch_isolation_qualification") and q.get("qualified") is True and
                    q.get("backend")=="docker-linux" and
                    [x.get("check") for x in checks]==["uid/root/network","exception","timeout"] and
                    all(x.get("passed") is True for x in checks) and receipt.get("measured_output_match") is True and
                    receipt.get("review_read") is True and receipt.get("stages")==3 and
                    receipt.get("requests")==run.get("requests") and receipt.get("usage_missing")==0 and
                    run.get("batch_integrity")=={"state":"MATCHED","jobs":1} and
                    usage["state"]=="LOCAL_LEDGER_MATCHED")
            except (ProtocolError,ValueError,KeyError,TypeError,AttributeError):ok=False
            routes[route]["recorded" if ok else "not_verified"]+=1
    for row in routes.values():
        row["state"]="HISTORICAL_LOCAL_RECORDS" if row["recorded"] else "NOT_VERIFIED"
    return {"schema":"chappy-local-acceptance-summary-v1","routes":routes,
            "current_installation_acceptance":"NOT_VERIFIED",
            "other_gates":"NOT_ASSESSED",
            "note":"保存済みの限定人工受入・一般プロジェクトの測定記録と利用量の照合件数。現在のファイル状態・実AI・独立証明・正式完成の判定ではない。外部報告は加算しない。未保存の実行は未測定。公開送信なし。"}


# The installed pilot is a named, artificial-only route. It does not use the
# ordinary HLT protocol, model adapters, project files, or release credentials.
from app.siwc_protocol import ProtocolError

OFFLINE_PILOT_KEY = "installed_offline_cycle_pilot_v1"
OFFLINE_PILOT_SCOPE = "LOCAL_CONFIGURABLE_SYNTHETIC_CYCLES_ONLY"
# Signed production Lab v0.8.64, immutable compatibility pin for saved trials.
OFFLINE_LAB_PILOT_FILES = {
    "START_GUI.pyw": "c64904fe33e40f74440f0c3c48db6ae6ed528cb5f00bb33ea9a8a31b2f6de0e8",
    "api_bridge.py": "9fe3bc27ae45554d5d069a45d9aad5e36c873c290bca0260bc4c388ff98cf7c4",
    "app_version.py": "30e6d45fb279b0b03afdca7a6fba730501b456831fe5f73d6bca25bbc1a75041",
    "desktop.py": "76d0c2b0655150f41308ae79e8b3419c97a30ddad2dbc726321ae0a7c828c502",
    "synthetic_mailbox.py": "637396af2621023165e1533fc9a0cec83f051d6f1419a6c07fa811db9f172e5a",
    "vault.py": "3a653fbc656016e1a2236107f62d08fbda57631c21dd5185ca86e338e56e2ad2"
}
_OFFLINE_LAB_NAMES = frozenset(("START_GUI.pyw", "api_bridge.py", "app_version.py",
                                "desktop.py", "synthetic_mailbox.py", "vault.py"))
# A version is an immutable full set, never a per-file fallback. Existing rows
# without a version predate multiple accepted builds and bind only to 0.8.64.
_OFFLINE_LAB_LEGACY_VERSION = "0.8.64"
_OFFLINE_LAB_PILOT_RELEASES = {
    _OFFLINE_LAB_LEGACY_VERSION: OFFLINE_LAB_PILOT_FILES,
    # Prospective isolated Lab v0.8.65 candidate 7bf2c17032b7cca11cb31cf1af2b151aa9349bdb.
    "0.8.65": dict(OFFLINE_LAB_PILOT_FILES, **{
        "START_GUI.pyw": "fef8ecefa4514cda1f39b2d16fcf9020bc666e75730ab51e2bef33606257cb86",
        "app_version.py": "1366edbfde92608a3fdf15f983e7c6c787a599a3b162f124c3f47500f65266c8",
    }),
}
_OFFLINE_PILOT_STATES = frozenset(("READY", "PAUSED", "COMPLETE", "STOPPED"))
_OFFLINE_PILOT_TERMINAL = frozenset(("COMPLETE", "STOPPED"))


def offline_pilot_limit(value):
    if type(value) is not int or not 1 <= value <= 5:
        raise ProtocolError("人工試験のサイクル数は1～5の整数です")
    return value


def _offline_lab_pilot_payload(path, *, expected_version=None):
    import hashlib
    from pathlib import Path
    from app.foundation_projects import reject_link
    builds = _OFFLINE_LAB_PILOT_RELEASES
    if (any(set(spec) != _OFFLINE_LAB_NAMES for spec in builds.values())
            or expected_version is not None and expected_version not in builds):
        raise ProtocolError("対応するLab人工試験ビルドは未登録です")
    selected = Path(path)
    if not selected.is_absolute() or selected.name != "START_GUI.pyw" or selected.resolve() != selected:
        raise ProtocolError("検証済みLabのSTART_GUI.pywを選んでください")
    for p in (selected.parent, *selected.parent.parents):
        reject_link(p)
    payload, digests = {}, {}
    for name in sorted(_OFFLINE_LAB_NAMES):
        p = selected.parent / name
        reject_link(p)
        if not p.is_file() or p.stat().st_size > 2 * 1024 * 1024:
            raise ProtocolError("固定Lab人工試験ビルドの照合に失敗しました: " + name)
        with p.open("rb") as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ProtocolError("固定Lab人工試験ビルドの照合に失敗しました: " + name)
        payload[name] = raw
        digests[name] = hashlib.sha256(raw).hexdigest()
    matches = [v for v, expected in builds.items() if expected == digests]
    if len(matches) != 1 or expected_version is not None and matches[0] != expected_version:
        raise ProtocolError("固定Lab人工試験ビルドのバージョンまたは照合値が一致しません")
    return selected, matches[0], payload


def offline_lab_pilot_path(path):
    return _offline_lab_pilot_payload(path)[0]


def offline_lab_pilot_version(path):
    return _offline_lab_pilot_payload(path)[1]


def installed_lab_pilot_path():
    """Read only the official launcher's selected Lab version, then verify all six files."""
    import json
    import os
    import re
    import stat
    from pathlib import Path
    from app.foundation_projects import reject_link

    appdata = Path(os.environ.get("LOCALAPPDATA", ""))
    if not appdata.is_absolute():
        return None
    root = appdata / "CTL_Runner_v2"
    pointer = root / "active.json"
    try:
        for p in (*reversed(pointer.parents), pointer):
            reject_link(p)
        if not stat.S_ISREG(pointer.lstat().st_mode):
            return None
        with pointer.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None

        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate Lab pointer field")
            return obj

        row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        if type(row) is not dict or set(row) != {"version", "folder"}:
            return None
        version, folder = row["version"], row["folder"]
        if (type(version) is not str or re.fullmatch(r"0\.[0-9]+\.[0-9]+", version) is None
                or type(folder) is not str
                or re.fullmatch(re.escape(version) + r"-[0-9a-f]{16}", folder) is None):
            return None
        return _offline_lab_pilot_payload(root / "versions" / folder / "START_GUI.pyw", expected_version=version)[0]
    except (OSError, ValueError, RecursionError, ProtocolError):
        return None


def _offline_lab_pilot_call(path, action, trial_id, *, expected_version, cap=None):
    import json
    import os
    import subprocess
    import sys
    import tempfile
    import re
    from pathlib import Path
    if (action not in ("start", "status", "tick", "pause", "resume", "revoke")
            or type(trial_id) is not str or re.fullmatch("[0-9a-f]{32}", trial_id) is None
            or (action == "start") != (cap is not None)):
        raise ProtocolError("人工試験の操作が不正です")
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        raise ProtocolError("今回のインストール受入は隔離Windowsのみです")
    _, _, payload = _offline_lab_pilot_payload(path, expected_version=expected_version)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "LOCALAPPDATA") if k in os.environ}
    # Run a private snapshot of the exact reviewed bytes, not a caller-controlled
    # script path that can be replaced after the hash check.
    try:
        with tempfile.TemporaryDirectory(prefix="hub-lab-offline-pilot-") as scratch:
            for name, raw in payload.items():
                (Path(scratch) / name).write_bytes(raw)
            app = Path(scratch) / "START_GUI.pyw"
            args = [sys.executable, "-I", "-B", str(app), "--offline-lab-json", action, "--trial-id", trial_id]
            if cap is not None:
                args.extend(("--max-cycles", str(offline_pilot_limit(cap))))
            env.update(TEMP=scratch, TMP=scratch)
            r = subprocess.run(args, executable=sys.executable, cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode != 0 or len(r.stdout) > 65536:
            raise ValueError("bad local reply")
        return json.loads(r.stdout.decode("utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ProtocolError("Lab人工試験の応答を確認できません。自動再試行しません") from None


def _offline_pilot_projection(value, trial_id, cap):
    import re
    if (type(value) is not dict or value.get("scope") != OFFLINE_PILOT_SCOPE
            or value.get("session_id") != trial_id or type(value.get("max_cycles")) is not int
            or value["max_cycles"] != cap or value.get("research_access") != "LOCKED"
            or value.get("holdout") != "LOCKED" or value.get("state") not in _OFFLINE_PILOT_STATES):
        raise ProtocolError("Labが返した人工試験の範囲または上限が一致しません")
    completed = value.get("completed_cycles")
    remaining = value.get("remaining_cycles")
    evidence = value.get("cycle_prefix_sha256")
    measured = value.get("fixed_computations")
    summary_digest = value.get("evidence_sha256")
    if (type(completed) is not int or not 0 <= completed <= cap or type(remaining) is not int
            or remaining != cap - completed or (value["state"] == "COMPLETE" and completed != cap)
            or type(evidence) is not list or len(evidence) != completed
            or any(type(x) is not str or re.fullmatch("[0-9a-f]{64}", x) is None for x in evidence)
            or type(measured) is not int or measured not in (0, 1) or (completed and measured != 1)
            or type(summary_digest) is not str or re.fullmatch("[0-9a-f]{64}", summary_digest) is None):
        raise ProtocolError("Labが返した人工試験の進捗または証拠が不正です")
    return {"state": value["state"], "completed_cycles": completed, "remaining_cycles": remaining,
            "cycle_sha256": list(evidence), "fixed_computations": measured, "evidence_sha256": summary_digest}


class InstalledOfflinePilot:
    """One explicit artificial trial per Hub profile, with durable no-replay state."""

    def __init__(self, store, call=_offline_lab_pilot_call):
        self.store = store
        self.call = call

    def saved(self):
        return self.store.read().get(OFFLINE_PILOT_KEY)

    def _replace(self, expected, value):
        def tx(s):
            if s.get(OFFLINE_PILOT_KEY) != expected:
                raise ProtocolError("人工試験の保存状態が変わりました")
            s[OFFLINE_PILOT_KEY] = value
        self.store.change(tx)

    @staticmethod
    def _bound_version(row):
        version = row.get("lab_version", _OFFLINE_LAB_LEGACY_VERSION)
        if type(version) is not str or version not in _OFFLINE_LAB_PILOT_RELEASES:
            raise ProtocolError("保存済みLab人工試験のバージョンが不明です")
        return version

    def _action(self, row, operation, *, previous=None):
        import copy
        version = self._bound_version(row)
        pending = copy.deepcopy(row)
        pending["pending"] = operation
        self._replace(previous if operation == "start" else row, pending)
        result = self.call(row["lab_path"], operation, row["trial_id"], expected_version=version,
                           **({"cap": row["max_cycles"]} if operation == "start" else {}))
        projection = _offline_pilot_projection(result, row["trial_id"], row["max_cycles"])
        prior = row["result"]
        old_count = prior["completed_cycles"] if prior else 0
        expected = old_count + (operation == "tick")
        states = {"start": ("READY",), "tick": ("READY", "COMPLETE"), "pause": ("PAUSED",),
                  "resume": ("READY",), "revoke": ("STOPPED",)}
        if (projection["completed_cycles"] != expected or projection["state"] not in states[operation]
                or (prior and (projection["cycle_sha256"][:old_count] != prior["cycle_sha256"]
                    or projection["fixed_computations"] < prior["fixed_computations"]))
                or (operation == "tick" and expected == row["max_cycles"] and projection["state"] != "COMPLETE")):
            raise ProtocolError("Labの進捗が人工試験の承認範囲と一致しません。自動再試行しません")
        finished = dict(row, result=projection, pending=None)
        self._replace(pending, finished)
        return finished

    def start(self, path, cap, *, approved=False, expected_version=None):
        import uuid
        if approved is not True:
            raise ProtocolError("人工試験の初回承認が必要です")
        cap = offline_pilot_limit(cap)
        selected, version, _ = _offline_lab_pilot_payload(path, expected_version=expected_version)
        prev = self.saved()
        if prev is not None and (prev.get("pending") is not None or
                                    prev.get("result", {}).get("state") not in _OFFLINE_PILOT_TERMINAL):
            raise ProtocolError("保存中または未終了の人工試験を先に確認してください")
        row = {"schema": 1, "scope": OFFLINE_PILOT_SCOPE, "trial_id": uuid.uuid4().hex,
               "lab_path": str(selected), "lab_version": version,
               "max_cycles": cap, "pending": None, "result": None}
        return self._action(row, "start", previous=prev)

    def status(self):
        row = self.saved()
        if row is None:
            return None
        if row.get("pending") is not None:
            return row  # Explicit hold; uncertain state is never replayed.
        cap = offline_pilot_limit(row["max_cycles"])
        actual = _offline_pilot_projection(
            self.call(row["lab_path"], "status", row["trial_id"], expected_version=self._bound_version(row)),
            row["trial_id"], cap)
        if actual != row["result"]:
            raise ProtocolError("LabとHubで保存済みの人工試験証拠が一致しません")
        return row

    def advance(self, *, pause_after=None, resume=False):
        row = self.status()
        if not row or row.get("pending") is not None:
            raise ProtocolError("保留中の人工試験は再実行しません")
        current, cap = row["result"], row["max_cycles"]
        if current["state"] in _OFFLINE_PILOT_TERMINAL:
            return row
        if pause_after is not None and (type(pause_after) is not int or
                                            not current["completed_cycles"] < pause_after < cap):
            raise ProtocolError("保存停止点は残り範囲内の整数で指定してください")
        if current["state"] == "PAUSED":
            if resume is not True:
                raise ProtocolError("保存済み人工試験は再開操作が必要です")
            row = self._action(row, "resume")
        elif resume is True:
            raise ProtocolError("一時停止された人工試験だけを再開できます")
        while row["result"]["completed_cycles"] < cap:
            row = self._action(row, "tick")
            if row["result"]["completed_cycles"] == pause_after:
                return self._action(row, "pause")
            if row["result"]["state"] in _OFFLINE_PILOT_TERMINAL:
                break
        return row

    def stop(self):
        row = self.status()
        if row is None or row.get("pending") is not None:
            raise ProtocolError("保留中の人工試験を自動再試行しません")
        if row["result"]["state"] in _OFFLINE_PILOT_TERMINAL:
            return row
        return self._action(row, "revoke")
