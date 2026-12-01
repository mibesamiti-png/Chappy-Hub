"""Finite budgets, durable checkpoints and a project-exclusive thread scheduler."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import threading
import time
import uuid
from app.siwc_protocol import ProtocolError
from app.foundation_projects import project_lock

# Keep the shared Runtime independently usable by older installed packages.
# These are persisted accounting identifiers, not optional HLT imports.
STRICT_ROOT = "cq02_provider_reservations_v1"
STRICT_MODE = "HLT_V2_STRICT"

class BudgetError(ValueError):
    pass

def legacy_accounting_guard(state,run_id):
    if state.get("runs",{}).get(run_id,{}).get("provider_accounting")==STRICT_MODE:
        raise BudgetError("STRICT_RUNTIME_NO_LEGACY_ACCOUNTING")
    if any(r.get("state")=="PENDING" for r in state.get(STRICT_ROOT,{}).values()):
        raise BudgetError("STRICT_RESERVATION_IN_FLIGHT")

def sync_strict_runtime(runtime):
    saved=runtime.store.read()["runs"][runtime.id]
    for field in ("requests","input_tokens","output_tokens","usage_missing",
                  "phase","request_day","provider_accounting","provider_budget_policy","strict_reservation_id",
                  "hlt_provider_attempts"):
        if field in saved:runtime.data[field]=saved[field]

def mark_strict_failure(runtime):
    """Preserve the persisted request identity and count uncertainty once.

    Uses only the shared Store schema, even if the optional v2 adapter is
    absent. Never settle a different reservation or replay an uncertain call.
    """
    import re
    with runtime.store.lock:
        def tx(state):
            run=state["runs"][runtime.id]
            rid=run.get("strict_reservation_id")
            row=state.get(STRICT_ROOT,{}).get(rid) if type(rid) is str else None
            if not (run.get("provider_accounting")==STRICT_MODE
                    and type(rid) is str and re.fullmatch("[0-9a-f]{64}",rid)
                    and type(row) is dict and row.get("run_id")==runtime.id
                    and row.get("state") in ("PENDING","UNKNOWN","BOUND_VIOLATION","SETTLED")):
                raise BudgetError("STRICT_RUNTIME_BINDING")
            if row["state"]!="PENDING":return
            day=row["day"];project=row["project"]
            if not (run["phase"]=="request_in_flight" and run.get("request_day")==day
                    and run["project"]==project):
                raise BudgetError("STRICT_RUNTIME_BINDING")
            totals=(run,state["usage_daily"][day],state["usage_project_daily"][day+" / "+project])
            if any(type(t.get("usage_missing")) is not int or t["usage_missing"]<0 for t in totals):
                raise BudgetError("ACCOUNTING_CORRUPT")
            for target in totals:target["usage_missing"]+=1
            row["state"]="UNKNOWN"
        runtime.store.change(tx)
        sync_strict_runtime(runtime)


@dataclass
class Budget:
    turns: int = 3
    requests: int = 12
    seconds: float = 600
    tokens: int = 100000
    tools: int = 30
    interval: float = 1
    continuation: str = '承認済みの作業を続けてください。完了した作業を繰り返さず、完了時は [DONE] で終了してください。'
    early_done: bool = True
    end_text: str = ''
    objective_path: str = ''
    objective_sha256: str = ''

    def validate(self):
        for name,limit in [('turns',10000),('requests',40000),('tokens',100000000),('tools',100000)]:
            value=getattr(self,name)
            if type(value)is not int or not 1<=value<=limit:raise ProtocolError('予算の値が不正です: '+name)
        if not 1<=self.seconds<=604800 or not 0<=self.interval<=3600:raise ProtocolError('実行時間・間隔が不正です')
        if not self.continuation.strip() or len(self.continuation)>30000:raise ProtocolError('継続メッセージが不正です')
        if self.objective_path:
            import re
            if not re.fullmatch('[0-9a-f]{64}',self.objective_sha256):raise ProtocolError('完了条件のSHA256が不正です')

class Control:
    def __init__(self):
        self.stop=threading.Event();self.pause=threading.Event()

    def wait(self):
        while self.pause.is_set() and not self.stop.wait(.1):pass
        if self.stop.is_set():raise ProtocolError('ユーザーが停止しました')

class Runtime:
    def __init__(self, store, cid, project, budget, control, notify=lambda *_:None, run_id=None):
        budget.validate()
        self.store=store;self.cid=cid;self.project=project;self.budget=budget;self.control=control;self.notify=notify
        self.id=run_id or uuid.uuid4().hex
        self.started=None
        self.data={'id':self.id,'conversation':cid,'project':project,'budget':asdict(budget),'turns':0,'requests':0,
                   'input_tokens':0,'output_tokens':0,'usage_missing':0,'tools':0,'seconds':0,'state':'queued',
                   'phase':'checkpoint','last_answer':'','error':'','log':[], 'day':datetime.now(timezone.utc).astimezone().date().isoformat()}
        if run_id:
            self.data=store.read()['runs'][run_id]
            if self.data.get('conversation','').startswith('hlt-v2:') and not (cid==self.data['conversation'] and project==self.data['project']):
                raise ProtocolError('HLT_V2_RUNTIME_SCOPE')
            if self.data.get('memory_policy_only'):raise ProtocolError('MEMORY_POLICY_NO_RESUME')
            if self.data['state'] not in ('stopped','paused','interrupted'):raise ProtocolError('この実行は再開できません')
            if self.data['phase']!='checkpoint':raise ProtocolError('処理結果が不確定です。ファイルと履歴を確認し、新規実行してください')
            self.budget=Budget(**self.data['budget'])
        self.base_seconds=self.data['seconds']
        self.save()

    def save(self):
        if self.started is not None:self.data['seconds']=self.base_seconds+time.monotonic()-self.started
        self.store.change(lambda s:s.setdefault('runs',{}).__setitem__(self.id,dict(self.data)))
        self.notify('run',self.id)

    def state(self, state):
        self.data['state']=state
        self.data['log']=(self.data['log']+[{'at':time.time(),'state':state,'turns':self.data['turns']}])[-1000:]
        self.save()

    def check_authority(self):
        # Local cancellation and elapsed time are independent of provider usage.
        self.control.wait()
        elapsed=self.base_seconds+(time.monotonic()-self.started if self.started else 0)
        if elapsed>=self.budget.seconds:raise ProtocolError('実行時間の上限です')

    def check(self):
        self.check_authority()
        b=self.budget;d=self.data
        if d['requests']>=b.requests:raise ProtocolError('リクエスト数の上限です')
        if d['input_tokens']+d['output_tokens']>=b.tokens:raise ProtocolError('APIが返したトークン数が上限に到達しました')
        if d['usage_missing']:raise ProtocolError('API利用量が不明なため、次のリクエストを停止しました')

    def before_request(self):
        self.check()
        # Reserve request capacity atomically across parallel sessions.
        def reserve(s):
            legacy_accounting_guard(s,self.id)
            limits=s.get('usage_limits',{})
            day=datetime.now(timezone.utc).astimezone().date().isoformat()
            project_key=day+' / '+self.project
            initial=lambda:dict(requests=0,input_tokens=0,output_tokens=0,usage_missing=0)
            daily=s.setdefault('usage_daily',{}).setdefault(day,initial())
            project=s.setdefault('usage_project_daily',{}).setdefault(project_key,initial())
            for prefix,total in [('daily',daily),('project',project)]:
                requests=total['requests'];tokens=total['input_tokens']+total['output_tokens']
                request_cap=limits.get(prefix+'_requests',0);token_cap=limits.get(prefix+'_tokens',0)
                if request_cap and requests>=request_cap:raise ProtocolError(prefix+': 合計リクエスト上限です')
                if token_cap and tokens>=token_cap:raise ProtocolError(prefix+': 合計トークン上限です')
                if token_cap and total['usage_missing']:raise ProtocolError(prefix+': 利用量不明のため上限を保証できません')
            daily['requests']+=1;project['requests']+=1
            data=dict(self.data);data['requests']+=1;data['phase']='request_in_flight'
            data['request_day']=day
            s.setdefault('runs',{})[self.id]=data
            return data
        self.data=self.store.change(reserve)
        self.notify('run',self.id)

    def on_response(self,response):
        # Check the durable marker in the same accounting transaction below.
        if self.data.get('provider_accounting')==STRICT_MODE:
            raise BudgetError('STRICT_RUNTIME_NO_LEGACY_ACCOUNTING')
        usage=response.get('usage')
        measured={'input_tokens':0,'output_tokens':0,'usage_missing':0}
        if not isinstance(usage,dict) or any(type(usage.get(k))is not int or usage[k]<0 for k in ('input_tokens','output_tokens')):
            self.data['usage_missing']+=1
            measured['usage_missing']=1
        else:
            self.data['input_tokens']+=usage['input_tokens'];self.data['output_tokens']+=usage['output_tokens']
            measured.update(input_tokens=usage['input_tokens'],output_tokens=usage['output_tokens'])
        self.data['phase']='response_received'
        def record(s):
            if s['runs'][self.id].get('provider_accounting')==STRICT_MODE:
                raise BudgetError('STRICT_RUNTIME_NO_LEGACY_ACCOUNTING')
            day=self.data['request_day']
            for total in [s['usage_daily'][day],s['usage_project_daily'][day+' / '+self.project]]:
                for k,v in measured.items():total[k]+=v
            s['runs'][self.id]=dict(self.data)
        self.store.change(record)
        self.notify('run',self.id)

    def on_tool(self):
        if self.data['tools']>=self.budget.tools:raise ProtocolError('ツール回数の上限です')
        self.check();self.data['tools']+=1;self.data['phase']='tool_in_flight';self.save()

    def run(self,prompt,execute,commit,objective=None,checkpoint_stop=None):
        self.started=time.monotonic()
        self.state('running')
        current=self.budget.continuation if self.data['turns'] else prompt
        try:
            while self.data['turns']<self.budget.turns:
                self.check()
                answer=execute(current,self)
                commit(current,answer)
                self.data['turns']+=1;self.data['last_answer']=answer;self.data['phase']='checkpoint';self.save()
                if objective and objective():self.state('completed');return
                if checkpoint_stop is not None and checkpoint_stop():
                    self.state('stopped');return
                if not objective and ((self.budget.early_done and answer.rstrip().endswith('[DONE]')) or (self.budget.end_text and self.budget.end_text in answer)):
                    self.state('completed');return
                if self.data['turns']>=self.budget.turns:break
                if self.control.stop.wait(self.budget.interval):break
                current=self.budget.continuation
            self.state('stopped' if self.control.stop.is_set() else 'budget_reached')
        except Exception as exc:
            # Only reviewed checkpoints may resume. No automatic replay of ambiguous tool effects.
            if self.data.get('provider_accounting')==STRICT_MODE:
                # Already recorded strict uncertainty or settle it exactly once.
                mark_strict_failure(self)
            elif self.data['phase']=='request_in_flight':
                self.data['usage_missing']+=1
                def missing(s):
                    day=self.data.get('request_day')
                    if day:
                        s['usage_daily'][day]['usage_missing']+=1
                        s['usage_project_daily'][day+' / '+self.project]['usage_missing']+=1
                    s['runs'][self.id]=dict(self.data)
                self.store.change(missing)
            self.data['error']=str(exc) if isinstance(exc,ProtocolError) else 'ローカル処理エラー'
            self.state('stopped' if self.control.stop.is_set() and self.data['phase']=='checkpoint' else 'needs_review')
            raise

class Scheduler:
    def __init__(self, concurrency=1, notify=lambda *_:None):
        self.limit=concurrency;self.notify=notify;self.jobs={};self.pending=[];self.active={};self.lock=threading.RLock()
        self.updating=False

    def set_limit(self,value):
        if type(value)is not int or not 1<=value<=8:raise ProtocolError('同時実行数は1～8です')
        with self.lock:self.limit=value;self._pump()

    def submit(self,runtime,fn,root=None):
        with self.lock:
            if self.updating:raise ProtocolError('更新中です')
            if any(j[0].cid==runtime.cid for j in self.jobs.values()):raise ProtocolError('この会話は実行中です')
            self.jobs[runtime.id]=(runtime,fn,root);self.pending.append(runtime.id);self._pump()

    def _pump(self):
        for rid in list(self.pending):
            if len(self.active)>=self.limit:return
            runtime,fn,root=self.jobs[rid]
            lock=None
            if root and any(r==root for r in self.active.values()):continue
            self.pending.remove(rid);self.active[rid]=root
            def work(rid=rid,runtime=runtime,fn=fn,lock=lock):
                try:
                    if lock:
                        with lock:fn()
                    else:fn()
                except Exception as exc:
                    self.notify('error',str(exc) if isinstance(exc,ProtocolError) else 'ローカル処理エラー')
                finally:
                    with self.lock:
                        self.active.pop(rid,None);self.jobs.pop(rid,None);self._pump()
            threading.Thread(target=work,daemon=True).start()

    def stop(self,rid=None):
        with self.lock:
            for key,(r,_,_) in list(self.jobs.items()):
                if rid is None or rid==key:
                    r.control.stop.set()
                    if key in self.pending:
                        self.pending.remove(key);r.state('stopped');self.jobs.pop(key)

    def pause(self,rid):
        with self.lock:
            r=self.jobs[rid][0]
            if r.control.pause.is_set():r.control.pause.clear();r.state('running')
            else:r.control.pause.set();r.state('paused')

def recover_runs(store):
    def action(s):
        for run in s.get('runs',{}).values():
            if run['state'] in ('queued','running','paused'):run['state']='interrupted'
    store.change(action)


def local_run_memory(store, run_id, *, project, conversation, evidence_projector=None):
    """M1 read-only local projection of the durable runtime, not resume authority.

    Single Store snapshot, explicit run/project/conversation binding.
    No model egress, no inferred facts, no change to existing checkpoints.
    The original answer remains an unverified model claim.
    """
    state=store.read()
    runs=state.get("runs", {})
    if type(run_id) is not str or type(runs) is not dict:
        raise ProtocolError("MEMORY_RUN")
    r=runs.get(run_id)
    if (type(r) is not dict or r.get("id")!=run_id
            or r.get("project")!=project or r.get("conversation")!=conversation):
        raise ProtocolError("MEMORY_SCOPE")
    def excerpt(value, limit):
        if value is None:return {"text":None,"truncated":False}
        if type(value) is not str:raise ProtocolError("MEMORY_TEXT")
        return {"text":value[:limit],"truncated":len(value)>limit}
    phase=r.get("phase")
    if phase not in ("checkpoint","request_in_flight","response_received","tool_in_flight"):
        raise ProtocolError("MEMORY_PHASE")
    b=r.get("budget")
    if type(b) is not dict:raise ProtocolError("MEMORY_BUDGET")
    counters={}
    for k in ("turns","requests","tools","input_tokens","output_tokens","usage_missing"):
        v=r.get(k)
        if type(v) is not int or v<0:raise ProtocolError("MEMORY_COUNTER")
        counters[k]=v
    limits={k:b.get(k) for k in ("turns","requests","tools","seconds","tokens")}
    terminal=r.get("hlt_terminal")
    # Do not infer live grant, retry safety or success from a saved phase.
    view={
        "schema":1,"classification":"LOCAL_ONLY","source":"SAVED_RUNTIME",
        "run_id":run_id,"project":project,"conversation":conversation,
        "purpose":excerpt(r.get("prompt"),4096),
        "progress":{"state":r.get("state"),"phase":phase,"counters":counters,
                    "elapsed_seconds":r.get("seconds"),"hlt_terminal":terminal},
        "last_judgment":{"provenance":"UNVERIFIED_MODEL_OUTPUT",
                         **excerpt(r.get("last_answer"),4096)},
        "unresolved":{"error":excerpt(r.get("error"),1000),
                      "checkpoint_uncertain":phase!="checkpoint",
                      "additional_issues":"NOT_ASSESSED"},
        "stop_conditions":{"limits":limits,"end_text":excerpt(b.get("end_text"),1000),
                           "early_done":b.get("early_done"),
                           "objective_sha256":b.get("objective_sha256")},
        "measurements":{"status":"NOT_PROJECTED","source":"EXISTING_RESULT_JOURNAL"},
        "authority":"NOT_ESTABLISHED","external_egress":"NOT_AUTHORIZED",
    }
    if conversation.startswith(("hlt:","hlt-v2:")) and evidence_projector is not None:
        # Trusted installed adapter, never a callable from AI or stored text.
        view.update(evidence_projector(state, r))
    return view
