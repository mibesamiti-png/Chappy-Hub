"""Existing Hub GUI/Scheduler binding. Pairing import never grants model egress."""
import json
import os
import queue
import threading
import time
from pathlib import Path

def import_protected_pairing(hlt, path, *, unprotect=None):
    from app.foundation_projects import reject_link
    p=Path(path)
    hlt.require(p.is_absolute() and p.name=='hlt_pairing.dpapi' and not str(p).startswith(('\\\\','//')),
                'HLT_PAIRING_FILE')
    for ancestor in (p,*p.parents):
        reject_link(ancestor)
    hlt.require(p.is_file() and 1<=p.stat().st_size<=16384,'HLT_PAIRING_FILE')
    if unprotect is None:
        import win32crypt
        unprotect=lambda data:win32crypt.CryptUnprotectData(data,None,None,None,1)[1]
    try:
        raw=unprotect(p.read_bytes()).decode('utf-8')
        return hlt.import_pairing_record(raw)
    except Exception:
        raise hlt.HLTError('HLT_PAIRING_UNREADABLE') from None


def session_usage(run,ledger_rows):
    """Only the ledger IDs explicitly linked to this run, never unrelated requests.
    Missing rows and missing details are not zero. Billing estimates are not charges.
    """
    from decimal import Decimal, InvalidOperation
    attempts=run.get('hlt_provider_attempts') or []
    details=[];groups={};seen=set();complete=True
    if type(attempts) is not list:attempts=[];complete=False
    def count(v):return v if type(v) is int and v>=0 else None
    for a in attempts:
        if type(a) is not dict:complete=False;continue
        rid=a.get('ledger_id');provider=a.get('provider');model=a.get('model')
        if type(rid) is not str or rid in seen or provider not in ('GPT','DeepSeek') or type(model) is not str:
            complete=False;continue
        seen.add(rid)
        r=ledger_rows.get(rid,{})
        match=type(r) is dict and r.get('provider')==provider and r.get('model')==model
        u=r.get('usage') if match and r.get('state')=='reported' else None
        u=u if type(u) is dict else {}
        i,o=count(u.get('input_tokens')),count(u.get('output_tokens'))
        known=i is not None and o is not None
        cache,reason=count(u.get('cached_tokens')),count(u.get('reasoning_tokens'))
        cache=cache if known and cache is not None and cache<=i else None
        reason=reason if known and reason is not None and reason<=o else None
        cost=None
        if known and provider=='DeepSeek':
            try:
                v=r.get('cost_usd')
                if type(v) is list and len(v)==2:
                    lo,hi=map(Decimal,v)
                    if lo.is_finite() and hi.is_finite() and 0<=lo<=hi:cost=[str(lo),str(hi)]
            except (ValueError,TypeError,InvalidOperation):pass
        if not known:complete=False
        row=dict(provider=provider,model=model,stage=a.get('stage'),cycle=a.get('cycle'),
            ledger_state=r.get('state') if match else 'UNAVAILABLE_OR_MISMATCH',
            input_tokens=i,output_tokens=o,cached_tokens=cache,reasoning_tokens=reason,
            estimated_cost_usd=cost,actual_billed_usd=None,
            prompt_utf8_bytes=a.get('prompt_utf8_bytes'),prompt_sha256=a.get('prompt_sha256'),
            response_validation=a.get('response_validation'))
        details.append(row)
        g=groups.setdefault((provider,model),dict(provider=provider,model=model,attempts=0,
            usage_known=0,usage_unknown=0,reported_input_tokens=0,reported_output_tokens=0,
            cached_tokens_known=0,reasoning_tokens_known=0,details_unknown=0,
            estimate_rows=0,estimated_cost_low=Decimal(0),estimated_cost_high=Decimal(0)))
        g['attempts']+=1
        if known:
            g['usage_known']+=1;g['reported_input_tokens']+=i;g['reported_output_tokens']+=o
            g['cached_tokens_known']+=cache or 0;g['reasoning_tokens_known']+=reason or 0
            if cache is None or reason is None:g['details_unknown']+=1
        else:g['usage_unknown']+=1
        if cost is not None:
            g['estimate_rows']+=1;g['estimated_cost_low']+=Decimal(cost[0]);g['estimated_cost_high']+=Decimal(cost[1])
    for g in groups.values():
        lo,hi=g.pop('estimated_cost_low'),g.pop('estimated_cost_high')
        g['estimated_cost_usd']=[str(lo),str(hi)] if g['estimate_rows'] else None
        g['actual_billed_usd']=None
    expected=count(run.get('requests'))
    match=(expected is not None and expected==len(details) and complete and
        sum(r['input_tokens'] or 0 for r in details)==run.get('input_tokens') and
        sum(r['output_tokens'] or 0 for r in details)==run.get('output_tokens') and
        run.get('usage_missing')==0)
    return dict(scope='HLT_PROVIDER_REPORTED_ONLY_NOT_WORK_TOTAL',actual_total_billed_usd=None,
        work_total_tokens=None,runtime_attempts=expected,linked_ledger_attempts=len(details),
        runtime_ledger_reconciled=match,per_model=list(groups.values()),attempts=details)


SETUP_REASONS={
    'HLT_BUSY':'別の処理・設定が実行中です。終了後に確認してください。',
    'HLT_PROJECT':'対象プロジェクトを選択してください。',
    'HLT_PROJECT_MISSING':'登録済みプロジェクトを確認してください。',
    'HLT_GPT_CATALOG':'GPTの認証確認・モデル一覧更新を行ってください。',
    'HLT_GPT_MODEL':'GPTモデルを選択してください。',
    'HLT_GPT_AUTH':'GPTの保存済み認証を確認してください。',
    'HLT_DEEPSEEK_AUTH':'DeepSeekの保存済み認証を確認してください。',
    'HLT_DEEPSEEK_MODEL':'DeepSeekモデルを選択してください。',
    'HLT_PROVIDER_IDENTITY':'認証が変化しました。選択内容を再確認してください。',
    'HLT_PAIRING_FILE':'Labの「接続ファイル場所コピー」で取得した v2 または v1 の暗号化ファイルを選択してください。',
    'HLT_V2_CONTROL_REQUIRED':'保存済み通信契約を確認してください。別の接続情報には切り替えません。',
    'HLT_V2_PEER_NOT_READY':'Lab側の「Hub連携 v2」で実行同意を確認し、実行準備を再確認してください。',
    'HLT_V2_CONTRACT_REVIEW':'選択した接続の契約・取消・保存状態を確認してください。自動再作成なし。',
    'HLT_V2_BUNDLE_PARTIAL_MODULES':'内蔵通信モジュールの読込状態を確認してください。実行許可なし。',
    'HLT_V2_BUNDLE_MODULE_CONFLICT':'内蔵通信モジュールの版不一致。実行許可なし。',
    'HLT_PAIRING_UNREADABLE':'接続情報を復号できません。同じPC・ユーザーのLab設定を確認してください。',
    'HLT_PAIRING_RECORD':'接続情報の形式を確認してください。',
    'HLT_SETUP_ALREADY_BOUND':'既存の接続設定・許可・保存上限を確認してください。',
    'HLT_SETUP_STALE':'設定中に状態が変化しました。新規許可は作成しません。',
    'HLT_TRANSPORT_UNCERTAIN':'Labの待受・接続先・起動状態を確認してください。',
    'HLT_REMOTE_AUTHORITY':'Lab側の新規有限許可・期限・未使用状態を確認してください。',
    'HLT_AUTHORITY':'許可期限を確認してください。自動再許可なし。',
    'HLT_STATUS':'署名付き状態の形式が不正です。Labの版・接続情報を確認してください。',
    'HLT_HTTP':'LabからのHTTP応答を確認してください。',
    'HLT_HTTP_LENGTH':'Labからの応答長が不正です。',
    'HLT_LOCAL_ERROR':'ローカル設定・保存状態を確認してください。自動再作成なし。',
}


def setup_diagnostic(error):
    # Strict allowlist. Never echo exception text, paths, credentials or peer payloads.
    code=str(error).split(':',1)[0]
    # Translate only exact known protocol codes, never arbitrary peer text.
    mapping={
        'MALFORMED:PAIRING_FILE':'HLT_PAIRING_FILE',
        'MALFORMED:PAIRING_UNREADABLE':'HLT_PAIRING_UNREADABLE',
        'PROFILE_MISMATCH:SESSION_ALREADY_BOUND':'HLT_V2_CONTRACT_REVIEW',
        'PROFILE_MISMATCH:CONTROL_SETUP_REVIEW':'HLT_V2_CONTRACT_REVIEW',
        'PROFILE_MISMATCH:CONTROL_PIN_CHANGED':'HLT_V2_CONTRACT_REVIEW',
        'UNCERTAIN_COMMIT:TRANSPORT':'HLT_TRANSPORT_UNCERTAIN',
        'UNCERTAIN_COMMIT:HTTP':'HLT_HTTP',
        'UNCERTAIN_COMMIT:HTTP_LENGTH':'HLT_HTTP_LENGTH',
        'UNAUTHORIZED:REMOTE_GRANT':'HLT_V2_PEER_NOT_READY'}
    code=mapping.get(str(error),code)
    if code not in SETUP_REASONS:code='HLT_LOCAL_ERROR'
    return code+' / '+SETUP_REASONS[code]


PUBLIC_REPORT_TARGET=('mibesamiti-png','Chappy-Hub','chappy-work/qa01-public-reports','main')


def public_evidence_report(h,record):
    """Closed projection: no user/model text, private IDs, local paths or private hashes."""
    h.require(type(record) is dict and set(record)=={'payload','sha256'}
        and h.digest(record['payload'])==record['sha256'],'HLT_EVIDENCE_CHANGED')
    p=record['payload']
    h.require(type(p) is dict and p.get('schema')==1 and p.get('classification')=='LOCAL_ONLY'
        and p.get('outcome') in ('COMPLETE_RECEIPT_RECORDED','STOPPED_OR_PARTIAL'),'HLT_EVIDENCE_CHANGED')
    e=p['evidence'];rt=e['runtime'];usage=e['provider_usage']
    h.require(e.get('scope')==h.SCOPE,'HLT_EVIDENCE_SCOPE')
    def number(value,maximum):
        return value if type(value) is int and 0<=value<=maximum else None
    def enum(value,allowed):
        return value if type(value) is str and value in allowed else 'UNKNOWN'
    terminal=rt.get('hlt_terminal') or {}
    if type(terminal) is not dict:terminal={}
    memory=rt.get('hlt_memory_capture') or {}
    if type(memory) is not dict:memory={}
    stop=e.get('stop') or {}
    if type(stop) is not dict:stop={}
    reason=enum(rt.get('error'),('HLT_PROVIDER_REVIEW_TEXT','HLT_TYPED_CLAIM_MISMATCH',
        'HLT_PROVIDER_RESPONSE_INVALID','HLT_PROVIDER_ACCOUNTING','HLT_CONTROLLER_AUTHORITY',
        'HLT_AUTHORITY','HLT_REMOTE_AUTHORITY','HLT_TRANSPORT_UNCERTAIN'))
    result=dict(schema=1,classification='PUBLIC_FIXED_SYNTHETIC_AGGREGATES',
        scope='LOCAL_FIXED_SYNTHETIC_CYCLES_ONLY',hub_version='UNVERIFIED',
        lab_version='UNVERIFIED',outcome=p['outcome'],
        runtime=enum(rt.get('state'),('completed','stopped','needs_review','budget_reached','interrupted')),
        local_revocation='REVOKED' if e.get('revoked') is True else 'NOT_RECORDED',
        peer_stop=enum(stop.get('state'),('STOPPED','UNKNOWN','NOT_REQUESTED')),
        reason_code=reason,completed_cycles=number(terminal.get('completed_cycles'),2),
        mutation_intents=number(e.get('mutation_intents'),40),
        mutation_receipts=number(e.get('mutation_receipts'),40),
        fixed_computation_receipts=number(e.get('fixed_computation_receipts'),1),
        provider_requests=number(rt.get('requests'),10),
        input_tokens=number(rt.get('input_tokens'),10000000),
        output_tokens=number(rt.get('output_tokens'),10000000),
        usage_missing=number(rt.get('usage_missing'),10),
        usage_reconciled=usage.get('runtime_ledger_reconciled') is True,
        memory_status=enum(memory.get('status'),('CAPTURED','SAVED','NEEDS_REVIEW','NOT_CAPTURED','ALREADY_CAPTURED')),
        memory_count=number(memory.get('count'),7),lab_db_save='UNVERIFIED',
        research='LOCKED',holdout='LOCKED')
    # The only published hash derives from the already-public aggregate itself.
    return dict(report=result,report_sha256=h.digest(result))


def public_report_file(h,record):
    report=public_evidence_report(h,record)
    path='chappy-reports/hlt/'+report['report_sha256']+'.json'
    return path,json.dumps(report,sort_keys=True,ensure_ascii=True,indent=2)+'\n'


async def publish_public_evidence(h,record,config,*,approved_path,approved_content,
                                  allowed,opener=None):
    """One exact separately-approved report, existing bridge, create-only, readback.
    No model call, grant, raw evidence transfer, branch creation, or auto retry.
    """
    from app.github_project_write_tools import open_project_write_tools,blob_sha
    path,content=public_report_file(h,record)
    h.require(type(config) is tuple and len(config)==6 and config[1:5]==PUBLIC_REPORT_TARGET,
        'HLT_REPORT_TARGET')
    h.require(path==approved_path and content==approved_content and allowed() is True,
        'HLT_REPORT_APPROVAL')
    opener=opener or open_project_write_tools
    async with opener(*config) as (bridge,invoke):
        before=await invoke('read_before',{'path':path})
        expected={'sha':blob_sha(content),'content':content}
        if before is not None:
            h.require(before==expected,'HLT_REPORT_EXISTS')
            return {'state':'ALREADY_VERIFIED','path':path,'blob_sha':expected['sha']}
        h.require(allowed() is True,'HLT_REPORT_APPROVAL')
        call={'type':'function_call','namespace':'github','name':'write_project_file',
              'status':'completed','call_id':'hlt_public_report',
              'arguments':json.dumps({'path':path,'content':content,'message':'Chappy Hub fixed synthetic aggregate report'})}
        def approve(name,args):
            return (allowed() is True and name=='WRITE FILE' and args=={
                'owner':PUBLIC_REPORT_TARGET[0],'repo':PUBLIC_REPORT_TARGET[1],
                'branch':PUBLIC_REPORT_TARGET[2],'path':path,'content':content,
                'message':'Chappy Hub fixed synthetic aggregate report'})
        receipt=json.loads((await bridge.execute(call,invoke,approve))['output'])
        h.require(receipt=={'verified':True,'path':path,'blob_sha':expected['sha']},
                  'HLT_REPORT_READBACK')
        return {'state':'VERIFIED','path':path,'blob_sha':receipt['blob_sha']}


class DesktopLink:
    def __init__(self, owner, hlt):
        self.o,self.hlt=owner,hlt
        self.runs={}
        self.attempted=set()
        self.blocked={}
        self.probes={}
        self.stop_threads=[]
        self.results=queue.Queue()
        self.closing=False
        self.status='未設定 / 研究ロック中'
        self.window=None
        self.next_probe={}
        self.next_scan=0.0
        self.setup_generation=0
        self.pending_setup=None
        self.v2_start_cancel=None
        self.setup_worker=None
        self.stop_notice=None
        self.evidence_failures=set()
        self.report_worker=None
        self.report_cancel=threading.Event()


    def busy(self):
        return (bool(self.probes) or self.pending_setup is not None or
                (self.setup_worker is not None and self.setup_worker.is_alive()) or
                (self.report_worker is not None and self.report_worker.is_alive()) or
                any(t.is_alive() for t in self.stop_threads))

    def begin_setup(self):
        self.hlt.require(not self.closing and not self.busy(),'HLT_BUSY')
        self.setup_generation+=1
        self.pending_setup=self.setup_generation
        return self.pending_setup

    def cancel_setup(self):
        self.setup_generation+=1
        self.pending_setup=None
        if self.v2_start_cancel is not None:
            self.v2_start_cancel.set()
            self.v2_start_cancel=None

    def setup_current(self,generation):
        return not self.closing and self.pending_setup==generation

    def finish_setup(self,generation):
        if self.pending_setup==generation:self.pending_setup=None

    def begin_v2_start(self,generation):
        self.hlt.require(self.setup_current(generation) and self.v2_start_cancel is None,
                         'HLT_SETUP_STALE')
        cancel=threading.Event()
        self.v2_start_cancel=cancel
        return cancel

    def finish_v2_start(self,generation,cancel):
        if self.v2_start_cancel is cancel:
            self.v2_start_cancel=None
        self.finish_setup(generation)

    def setup_recheck(self,generation,project,root,roles,identity):
        o=self.o;h=self.hlt
        h.require(self.setup_current(generation),'HLT_SETUP_STALE')
        h.require(not (self.active() or self.probes or any(t.is_alive() for t in self.stop_threads)
            or o.scheduler.jobs or o.scheduler.updating or o.busy or o.lab_open),'HLT_BUSY')
        row=o.store.read().get('projects',{}).get(project,{})
        h.require(row.get('root')==root and isinstance(root,str) and bool(root),'HLT_SETUP_STALE')
        h.require(0<=o.model.current()<len(o.catalog),'HLT_GPT_MODEL')
        gm=o.catalog[o.model.current()]['slug']
        dm=o.dsmodel.get() or o.book.chats.get(o.cid,{}).get('settings',{}).get('dsmodel','')
        h.require(all(role['model']==(gm if role['provider']=='GPT' else dm) for role in roles.values()),'HLT_SETUP_STALE')
        h.require(self._identity(roles)==identity,'HLT_PROVIDER_IDENTITY')
        return list(o.catalog)

    def v2_job_ids(self):
        # Scheduler jobs are tuples; do not load optional v2 modules or
        # inspect credentials in the existing GUI refresh loop.
        return [rid for rid,job in list(self.o.scheduler.jobs.items())
                if isinstance(job,tuple) and job and
                getattr(job[0],"cid","").startswith("hlt-v2:")]

    def active(self):
        return bool(self.v2_job_ids()) or any(r.runtime is not None and r.runtime.id in self.o.scheduler.jobs for r in self.runs.values())

    def snapshot(self,state=None):
        # Redacted local GUI view; never return the pairing key/config record.
        # Reuse the current scan snapshot only for display, not authorization.
        if state is None:state=self.o.store.read()
        rows=[]
        jobs=getattr(getattr(self.o,'scheduler',None),'jobs',{})
        now=time.time()
        for sid,cfg in state.get('hlt_project_bindings',{}).items():
            run=state.get('runs',{}).get(cfg.get('run_id'),{})
            ticks=state.get('hlt_sessions',{}).get(sid,{}).get('ticks',[])
            last=ticks[-1].get('result') if ticks else None
            stop=state.get('hlt_stop_observations',{}).get(sid,{})
            issued=cfg.get('issued');deadline=cfg.get('deadline')
            authority=('REVOKED' if cfg.get('revoked') is True else
                ('EXPIRED' if type(deadline) is int and now>=deadline else
                ('ACTIVE_WINDOW' if cfg.get('revoked') is False and type(issued) is int
                 and type(deadline) is int and issued<=now<deadline else 'UNKNOWN')))
            runtime=run.get('state','UNKNOWN')
            terminal=run.get('hlt_terminal')
            rows.append(dict(session=sid,project=cfg.get('project'),deadline=deadline,
                authority=authority,runtime=runtime,terminal=(terminal or {}).get('state') if isinstance(terminal,dict) else None,
                scheduled=cfg.get('run_id') in jobs,blocked=self.blocked.get(sid),
                state=self.blocked.get(sid) or ('取消済み' if cfg.get('revoked') else
                    ('期限外' if type(deadline) is int and now>=deadline else runtime)),
                ticks=len(ticks),max_ticks=cfg.get('max_ticks'),requests=run.get('requests',0),
                max_decisions=cfg.get('max_decisions'),tokens=run.get('input_tokens',0)+run.get('output_tokens',0),
                token_limit=cfg.get('tokens'),cycles=(last or {}).get('completed_cycles'),
                reason=run.get('error') or (last or {}).get('reason'),remote_stop=stop.get('state','未要求')))
        # Local v2 contract history only; never infer live authority from it.
        for sid,intent in state.get('cq02_v2_setup_intents',{}).items():
            cfg=state.get('hlt_v2_execution_consents',{}).get(sid,{})
            launch=state.get('hlt_v2_execution_launches',{}).get(sid,{})
            rid=launch.get('run_id')
            run=state.get('runs',{}).get(rid,{})
            ticks=state.get('hlt_v2_sessions',{}).get(sid,{}).get('ticks',[])
            last=(ticks[-1].get('result') or {}) if ticks else {}
            authority=('REVOKED' if cfg.get('revoked') is True else
                'EXPIRED' if type(cfg.get('deadline')) is int and now>=cfg['deadline'] else
                'LOCAL_ONLY' if cfg else 'NOT_ESTABLISHED')
            terminal=run.get('hlt_terminal') or {}
            rows.append(dict(session='v2:'+sid,project=intent.get('project'),deadline=cfg.get('deadline'),
                authority=authority,runtime=run.get('state','NOT_STARTED'),terminal=terminal.get('state'),
                run_id=rid,scheduled=rid in jobs,blocked='v2 実AI有効化未承認' if not cfg else None,
                state=intent.get('state','UNKNOWN'),ticks=len(ticks),max_ticks=cfg.get('max_ticks'),
                requests=run.get('requests',0),max_decisions=cfg.get('max_decisions'),
                tokens=run.get('input_tokens',0)+run.get('output_tokens',0),token_limit=cfg.get('tokens'),
                cycles=terminal.get('completed_cycles',last.get('completed_cycles')),
                reason=run.get('error') or terminal.get('reason') or last.get('reason'),
                usage_missing=run.get('usage_missing'),
                remote_stop=('STOPPED' if state.get('hlt_v2_stop_observations',{}).get(sid,{}).get('state')=='STOPPED'
                             else '未確認（v2）')))
        return rows

    def evidence_ids(self,state):
        # Keep legacy IDs stable; qualify v2 to avoid collisions.
        return list(state.get('hlt_project_bindings',{}))+[
            'v2:'+sid for sid in state.get('cq02_v2_setup_intents',{})]

    def v2_evidence_view(self,state,sid):
        # No network, consent creation, or public report. Reuse the installed
        # bundle's historical journal validator, not a live peer connection.
        h=self.hlt
        h.require(sid.startswith('v2:'),'HLT_EVIDENCE_SELECTION')
        key=sid[3:]
        intent=state['cq02_v2_setup_intents'][key]
        launch=state.get('hlt_v2_execution_launches',{}).get(key,{})
        cfg=state.get('hlt_v2_execution_consents',{}).get(key,{})
        rid=launch.get('run_id')
        if not rid:
            return dict(classification='LOCAL_ONLY_UNFINALIZED',session=sid,
                outcome='NOT_STARTED' if not launch and not cfg else 'NEEDS_REVIEW',
                authority='NOT_ESTABLISHED')
        run=state['runs'][rid]
        h.require(run.get('id')==rid and run.get('conversation')=='hlt-v2:'+key
            and run.get('project')==intent.get('project'),'HLT_EVIDENCE_BINDING')
        ticks,decisions=self.o.hlt_v2_saved_journals(state,run)
        stop=state.get('hlt_v2_stop_observations',{}).get(key,{})
        ledger=self.evidence_ledger()
        assess=getattr(self.o,'hlt_v2_recovery_assessment',None)
        recovery=assess(state,run,ledger,decisions) if assess else None
        # Snapshot is read-only historical local verification, not a new
        # independent signature or immutable final evidence capture.
        return dict(classification='LOCAL_ONLY_VERIFIED_PROJECTION',
            observed_at=int(time.time()),session=sid,scope=h.SCOPE,
            runtime={k:run.get(k) for k in ('state','phase','error','requests','input_tokens',
                'output_tokens','usage_missing','hlt_provider_attempts','hlt_terminal','hlt_memory_capture')},
            revoked=cfg.get('revoked'),deadline=cfg.get('deadline'),
            mutation_intents=len(ticks),mutation_receipts=sum(t.get('result') is not None for t in ticks),
            decisions_committed=sum(x.get('answer') is not None for x in decisions),
            ticks=[{k:t.get(k) for k in ('seq','request_sha256','result','result_sha256')} for t in ticks],
            decisions=[{k:x.get(k) for k in ('cycle','stage','request_sha256','answer','answer_sha256')} for x in decisions],
            stop={k:stop.get(k) for k in ('state','reason','at')},
            provider_usage=session_usage(run,ledger),recovery=recovery,lab_db_save='UNVERIFIED')

    def evidence_source(self,state,sid):
        """Single Store snapshot; local only, deliberately excludes credentials/config."""
        cfg=state['hlt_project_bindings'][sid]
        run=state.get('runs',{}).get(cfg.get('run_id'),{})
        journal=state.get('hlt_sessions',{}).get(sid,{})
        decisions=state.get('hlt_decisions',{}).get(sid,{})
        ticks=journal.get('ticks',[])
        return dict(scope=self.hlt.SCOPE,session=sid,deadline=cfg.get('deadline'),revoked=cfg.get('revoked'),
            runtime={k:run.get(k) for k in ('state','phase','error','requests','input_tokens',
                'output_tokens','usage_missing','hlt_provider_attempts','hlt_terminal','hlt_memory_capture')},
            mutation_intents=len(ticks),mutation_receipts=sum(t.get('result') is not None for t in ticks),
            authenticated_http_requests=None,
            fixed_computation_receipts=sum((t.get('result') or {}).get('stage')=='FIXED_COMPUTATION' for t in ticks),
            ticks=[{k:t.get(k) for k in ('seq','request_sha256','result')} for t in ticks],
            decisions=[{k:x.get(k) for k in ('cycle','stage','request_sha256','answer','answer_sha256')}
                for x in decisions.get('decisions',[])],
            stop={k:state.get('hlt_stop_observations',{}).get(sid,{}).get(k) for k in ('state','reason','at')})

    def evidence_ledger(self):
        try:
            with self.o.ledger_lock:
                _,rows=self.o.ledger._rows()
                return rows
        except Exception:
            return {}

    def evidence(self,session=None):
        """Live local projection, not an immutable saved snapshot."""
        state=self.o.store.read();ledger=self.evidence_ledger();out=[]
        for sid,cfg in state.get('hlt_project_bindings',{}).items():
            if session is not None and sid!=session:continue
            item=self.evidence_source(state,sid)
            run=state.get('runs',{}).get(cfg.get('run_id'),{})
            item['provider_usage']=session_usage(run,ledger)
            out.append(item)
        return out

    def evidence_eligible(self,state,sid):
        cfg=state.get('hlt_project_bindings',{}).get(sid)
        if not isinstance(cfg,dict):return False
        run=state.get('runs',{}).get(cfg.get('run_id'),{})
        # An expired but unrevoked/incomplete session alone is not a terminal result.
        return bool(run and sid in state.get('hlt_sessions',{})
            and (cfg.get('revoked') is True or run.get('hlt_terminal'))
            and run.get('state') in ('completed','stopped','needs_review','budget_reached','interrupted')
            and cfg.get('run_id') not in getattr(self.o.scheduler,'jobs',{})
            and sid not in self.probes and not any(t.is_alive() for t in self.stop_threads))

    def verified_evidence(self,state,sid):
        record=state.get('hlt_evidence_snapshots',{}).get(sid)
        if record is None:return None
        h=self.hlt
        h.require(type(record) is dict and set(record)=={'payload','sha256'}
            and type(record['payload']) is dict and record['payload'].get('schema')==1
            and record['payload'].get('classification')=='LOCAL_ONLY'
            and record['payload'].get('evidence',{}).get('session')==sid
            and h.digest(record['payload'])==record['sha256'],'HLT_EVIDENCE_CHANGED')
        return record

    def capture_evidence(self,sid,state=None):
        """One immutable snapshot of a quiescent terminal/stopped run, no authority or replay."""
        h=self.hlt;store=self.o.store
        if state is None:state=store.read()
        existing=self.verified_evidence(state,sid)
        if existing is not None:
            self.evidence_failures.discard(sid)
            return existing
        h.require(self.evidence_eligible(state,sid),'HLT_EVIDENCE_NOT_FINAL')
        source=self.evidence_source(state,sid)
        cfg=state['hlt_project_bindings'][sid]
        usage=session_usage(state['runs'][cfg['run_id']],self.evidence_ledger())
        terminal=source['runtime']['hlt_terminal']
        # A successful remote receipt is distinct from local run state and DB persistence.
        exact=bool(isinstance(terminal,dict) and terminal.get('state')=='COMPLETE'
            and source['ticks'] and source['ticks'][-1]['result'] is not None
            and source['ticks'][-1]['result'].get('state')=='COMPLETE'
            and source['mutation_intents']==source['mutation_receipts'])
        payload=dict(schema=1,classification='LOCAL_ONLY',captured_at=int(time.time()),
            outcome='COMPLETE_RECEIPT_RECORDED' if exact else 'STOPPED_OR_PARTIAL',
            lab_db_save='UNVERIFIED',source_sha256=h.digest(source),
            evidence=dict(source,provider_usage=usage))
        h.require(len(h.canonical(payload))<=1024*1024,'HLT_EVIDENCE_SIZE')
        record=dict(payload=payload,sha256=h.digest(payload))
        def action(fresh):
            h.require(self.evidence_eligible(fresh,sid),'HLT_EVIDENCE_NOT_FINAL')
            h.require(h.digest(self.evidence_source(fresh,sid))==payload['source_sha256'],'HLT_EVIDENCE_STALE')
            rows=fresh.setdefault('hlt_evidence_snapshots',{})
            old=self.verified_evidence(fresh,sid)
            if old is not None:return old
            h.require(len(rows)<16,'HLT_EVIDENCE_LIMIT')
            rows[sid]=record
            return record
        saved=store.change(action)
        readback=self.verified_evidence(store.read(),sid)
        h.require(readback==saved,'HLT_EVIDENCE_READBACK')
        self.evidence_failures.discard(sid)
        return readback

    def auto_capture_evidence(self,state):
        # One bounded new capture per regular scan. Never retry a failed write in a loop.
        if self.closing or self.o.scheduler.updating:return
        for sid in state.get('hlt_project_bindings',{}):
            if sid in self.evidence_failures or sid in state.get('hlt_evidence_snapshots',{}):continue
            if not self.evidence_eligible(state,sid):continue
            try:self.capture_evidence(sid,state)
            except Exception:self.evidence_failures.add(sid)
            break

    def evidence_status(self,state,sid):
        try:
            rec=self.verified_evidence(state,sid)
            if sid in self.evidence_failures:return 'NEEDS_REVIEW / 証拠保存・読戻し要確認'
            if rec is not None:
                return ('SAVED / 元記録は保存時点から変化' if
                    self.hlt.digest(self.evidence_source(state,sid))!=rec['payload']['source_sha256'] else 'SAVED / SHA256照合済み')
        except Exception:return 'NEEDS_REVIEW / 証拠照合不一致'
        if sid in self.evidence_failures:return 'NEEDS_REVIEW / 証拠保存失敗'
        return '未確定 / 実行終了・停止後に保存'

    def evidence_window(self):
        import tkinter as tk
        from tkinter import ttk
        from tkinter import messagebox
        d=tk.Toplevel(self.o.root);d.title('保存済み証拠（暗号化ローカル専用）');d.geometry('700x480')
        footer=ttk.Frame(d);footer.pack(side='bottom',fill='x')
        ttk.Button(footer,text='閉じる',command=d.destroy).pack(side='right',padx=6,pady=6)
        state=self.o.store.read();ids=self.evidence_ids(state)
        chooser=ttk.Combobox(d,values=ids,state='readonly');chooser.pack(fill='x',padx=6,pady=4)
        if ids:
            # Prefer latest executed v2, not a newer unexecuted setup.
            executed=[i for i,sid in enumerate(ids) if sid.startswith('v2:')
                and state.get('hlt_v2_execution_launches',{}).get(sid[3:],{}).get('run_id')]
            chooser.current(executed[-1] if executed else len(ids)-1)
        info=tk.StringVar(value='実行を選択してください。公開・AI送信なし。')
        label=ttk.Label(d,textvariable=info,wraplength=650);label.pack(fill='x',padx=6)
        scroll=ttk.Scrollbar(d);scroll.pack(side='right',fill='y')
        text=tk.Text(d,wrap='word',yscrollcommand=scroll.set);text.pack(fill='both',expand=True)
        scroll.configure(command=text.yview)
        def refresh():
            try:
                if not 0<=chooser.current()<len(ids):return
                sid=ids[chooser.current()]
                fresh=self.o.store.read()
                is_v2=sid.startswith('v2:')
                save_btn.configure(state='disabled' if is_v2 else 'normal')
                publish_btn.configure(state='disabled' if is_v2 else 'normal')
                if is_v2:
                    value=self.v2_evidence_view(fresh,sid)
                    info.set('v2 保存記録の読取照合 / ローカル専用 / 新規権限なし'
                        if value['classification']=='LOCAL_ONLY_VERIFIED_PROJECTION'
                        else 'v2 未確定 / 保存状態を確認')
                else:
                    info.set(self.evidence_status(fresh,sid))
                    rec=self.verified_evidence(fresh,sid)
                    value=rec if rec is not None else {'classification':'LOCAL_ONLY_UNFINALIZED','evidence':self.evidence(sid)}
                text.configure(state='normal');text.delete('1.0','end')
                text.insert('1.0',json.dumps(value,ensure_ascii=False,indent=2));text.configure(state='disabled')
            except Exception:
                save_btn.configure(state='disabled');publish_btn.configure(state='disabled')
                info.set('NEEDS_REVIEW / 証拠読み取り失敗')
                text.configure(state='normal');text.delete('1.0','end');text.configure(state='disabled')
        def save():
            if not 0<=chooser.current()<len(ids):return
            sid=ids[chooser.current()]
            if sid.startswith('v2:'):return
            try:self.capture_evidence(sid)
            except Exception:self.evidence_failures.add(sid)
            refresh()
        def publish():
            try:
                o=self.o;h=self.hlt
                h.require(not(self.closing or self.busy() or self.active() or o.scheduler.jobs or o.busy or o.lab_open or o.scheduler.updating),'HLT_BUSY')
                h.require(0<=chooser.current()<len(ids),'HLT_REPORT_SELECTION')
                sid=ids[chooser.current()]
                h.require(not sid.startswith('v2:'),'HLT_REPORT_SELECTION')
                record=self.verified_evidence(o.store.read(),sid)
                h.require(record is not None and sid not in self.evidence_failures,'HLT_EVIDENCE_NOT_FINAL')
                path,content=public_report_file(h,record)
                config=o.hlt_report_config()
                generation=self.setup_generation
                # Display the exact bytes and destination before any external request.
                if not messagebox.askyesno('公開用集計のGitHub保存',
                    '公開リポジトリ: '+PUBLIC_REPORT_TARGET[0]+'/'+PUBLIC_REPORT_TARGET[1]+
                    '\nブランチ: '+PUBLIC_REPORT_TARGET[2]+'\n新規ファイル: '+path+
                    '\n以下の公開用集計のみを1回保存します。秘密・生回答・私有証拠は送信しません。\n\n'+content,parent=d):return
                h.require(d.winfo_exists() and not(self.closing or self.busy() or self.active() or o.scheduler.jobs or o.busy or o.lab_open or o.scheduler.updating),'HLT_BUSY')
                h.require(0<=chooser.current()<len(ids) and ids[chooser.current()]==sid,'HLT_REPORT_SELECTION')
                h.require(self.setup_generation==generation and o.hlt_report_config()==config
                    and self.verified_evidence(o.store.read(),sid)==record,'HLT_REPORT_STALE')
                self.report_cancel.clear();results=queue.Queue();info.set('公開用集計を保存・読戻し確認中…')
                def worker():
                    import asyncio
                    try:
                        receipt=asyncio.run(publish_public_evidence(h,record,config,approved_path=path,
                            approved_content=content,allowed=lambda:not self.report_cancel.is_set()))
                        results.put(receipt['state'])
                    except Exception:results.put('NEEDS_REVIEW')
                self.report_worker=threading.Thread(target=worker,daemon=False)
                self.report_worker.start()
                def done():
                    if not d.winfo_exists():return
                    try:value=results.get_nowait()
                    except queue.Empty:d.after(100,done);return
                    info.set('GitHub公開集計：'+value+(' / 再投稿なし' if value=='NEEDS_REVIEW' else ' / 読戻し一致'))
                d.after(100,done)
            except Exception:
                if d.winfo_exists():info.set('公開前提・保存証拠・GitHub設定を確認してください。送信・自動再試行なし。')
        save_btn=ttk.Button(footer,text='証拠を確定・照合',command=save)
        save_btn.pack(side='left',padx=6,pady=6)
        ttk.Button(footer,text='表示更新',command=refresh).pack(side='left',padx=6,pady=6)
        publish_btn=ttk.Button(footer,text='公開集計をGitHubへ',command=publish)
        publish_btn.pack(side='left',padx=6,pady=6)
        self.evidence_controls=(chooser,text,save_btn,publish_btn)
        chooser.bind('<<ComboboxSelected>>',lambda _:refresh())
        refresh()

    def _identity(self,roles):
        return self.hlt.provider_identity(self.o.vault,self.o.deepseek_key,roles)

    def poll(self,*,force=False):
        h=self.hlt;o=self.o
        changed=False
        # Drain asynchronous results on every GUI event tick. Only the
        # discovery/display scan is throttled; runtime authority is unchanged.
        while True:
            try:kind,sid,value=self.results.get_nowait()
            except queue.Empty:break
            changed=True
            if kind=='probe':
                self.probes.pop(sid,None)
                if self.closing or o.scheduler.updating:continue
                if getattr(o,'busy',False) or getattr(o,'lab_open',False) or self.pending_setup is not None:
                    self.next_probe[sid]=time.monotonic()+2
                    continue
                if value=='HLT_TRANSPORT_UNCERTAIN':
                    self.next_probe[sid]=time.monotonic()+2
                    continue
                if type(value) is not dict:
                    self.blocked[sid]='接続要確認 / 自動再送なし'
                    continue
                binding=self.runs[sid].binding
                try:
                    h.require(value['authorized'] is True and value['state'] in
                        ('WAITING','RUNNING','NEED_DECISION','SAVED','COMPLETE','STOPPED'),'HLT_REMOTE_AUTHORITY')
                    h.require(binding.active(int(time.time())),'HLT_AUTHORITY')
                    self.runs[sid].submit()
                    self.attempted.add(sid)
                except Exception:
                    self.blocked[sid]='保存状態・権限・接続相手を要確認'
            elif kind=='stop':
                self.stop_notice=value if value in ('STOPPED','UNKNOWN') else 'UNKNOWN'
        now=time.monotonic()
        if not force and not changed and now<self.next_scan:return self.status
        # No persistent decrypted Store cache. One fresh snapshot per scan,
        # regardless of number of past trials or whether the GUI is open.
        interval=.25 if (self.probes or getattr(o.scheduler,'jobs',{})) else 1.0
        self.next_scan=now+interval
        try:state=o.store.read()
        except Exception:
            self.status='保存記録を要確認 / 自動再実行なし'
            raise
        if not self.closing and self.pending_setup is None and not o.scheduler.updating and not o.busy and not o.lab_open:
            for sid,cfg in state.get('hlt_project_bindings',{}).items():
                saved=state.get('runs',{}).get(cfg.get('run_id'),{})
                if saved.get('hlt_terminal'):
                    continue
                if (sid in self.attempted or sid in self.blocked or sid in self.probes or cfg.get('revoked') or
                        not cfg.get('issued',0)<=int(time.time())<cfg.get('deadline',0) or
                        time.monotonic()<self.next_probe.get(sid,0)):
                    continue
                if any(r[0].project==cfg.get('project') for r in o.scheduler.jobs.values()):
                    continue
                try:
                    binding=h.SavedProjectBinding(o.store,cfg['project'],sid)
                    catalog=o.catalog or state.get('hlt_catalogs',{}).get(sid,[])
                    svc=self.runs.get(sid)
                    if svc is None:
                        svc=h.BoundRun(binding,o.scheduler,o.ledger,o.ledger_lock,
                            vault=o.vault,catalog=catalog,deepseek_key=o.deepseek_key,
                            current_identity=self._identity,notify=lambda k,d:o.events.put((k,d)))
                        self.runs[sid]=svc
                    h.require(svc.authorized(),'HLT_PROVIDER_AUTHORITY')
                    def probe(sid=sid,svc=svc):
                        try:
                            c=h.Client(svc.binding.pairing(),allowed=lambda op:op=='status' and svc.authorized(),
                                record_intent=lambda *_:False,record_receipt=lambda *_:False)
                            value=c.call('status')
                        except h.HLTError as exc:value=str(exc)
                        except Exception:value='HLT_LOCAL_ERROR'
                        self.results.put(('probe',sid,value))
                    t=threading.Thread(target=probe,daemon=True)
                    self.probes[sid]=t;t.start()
                except Exception:
                    self.blocked[sid]='認証・保存記録を要確認 / 再許可なし'
        self.auto_capture_evidence(state)
        rows=self.snapshot(state)
        self.status=self.current_summary(rows)
        if self.evidence_failures:self.status+=' / 証拠保存要確認'
        if self.window is not None and self.window.winfo_exists():
            info=self.describe(rows)
            if self.info.get()!=info:self.info.set(info)
            if hasattr(self,'current_info') and self.current_info.get()!=self.status:
                self.current_info.set(self.status)
            self.sync_launch_summary(rows)
        return self.status

    def sync_launch_summary(self,rows):
        rid=getattr(self,'settings_launch_run',None)
        if not rid:return
        row=next((r for r in rows if r.get('run_id')==rid),None)
        if row is None:return
        if not row['scheduled'] and row['runtime'] in ('completed','stopped','needs_review','budget_reached','interrupted'):
            self.settings_summary.set('実行終了 / '+str(row['runtime'])+
                ' / 理由: '+str(row.get('reason') or '要確認')+
                ' / 相手側停止: '+str(row['remote_stop'])+' / 保存履歴を確認')
            # Retain selected identity while final peer-stop evidence settles.
            if row['remote_stop']=='STOPPED':self.settings_launch_run=None

    def current_summary(self,rows):
        scheduled=[r for r in rows if r['scheduled']]
        waiting=[r for r in rows if r['authority']=='ACTIVE_WINDOW' and not r['terminal']
            and r['runtime'] not in ('stopped','completed','needs_review') and not r['blocked']]
        selected=scheduled or waiting
        if not rows:
            result='接続未設定 / 研究・2026ロック中'
        elif not selected:
            result='現在実行なし / 保存履歴 %d件 / 研究ロック中'%len(rows)
        else:
            r=sorted(selected,key=lambda x:(str(x['deadline']),str(x['session'])))[0]
            result='%s %d件 / %s / 通信 %s/%s / AI %s/%s'%(
                '実行管理中' if scheduled else '接続候補（権限要照合）',len(selected),r['runtime'],
                r['ticks'],r['max_ticks'],r['requests'],r['max_decisions'])
        if self.stop_notice:result+=' / 停止通知 '+self.stop_notice
        return result

    def describe(self,rows=None):
        if rows is None:rows=self.snapshot()
        if not rows:return '接続未設定。Labで有限実行を承認し、暗号化された接続情報を選択してください。'
        return '\n\n'.join('実行 {session} / 保存ランタイム: {runtime} / 終端: {terminal}'
            '\nローカル許可期限: {authority}（実行認可とは別） / 相手側停止: {remote_stop}'
            '\n通信: {ticks}/{max_ticks}  AI: {requests}/{max_decisions}'
            '  API報告トークン: {tokens}/{token_limit}'
            '\n人工サイクル: {cycles}/2  理由: {reason} / 要確認: {blocked}'
            '\n研究・2026: ロック中'.format(**r) for r in rows)

    def stop_v2_local(self,state):
        """Revoke v2 consent independently of pin/root/provider readiness.
        Current installed UI has no v2 execution transport/key after setup.
        Never claim remote stop from local cancellation.
        """
        o=self.o
        jobs=self.v2_job_ids()
        # Stop any queued or active v2 worker even if the saved consent
        # cannot be written. No generic chat job is affected.
        for rid in jobs:
            o.scheduler.stop(rid)
        rows=state.get('hlt_v2_execution_consents',{})
        if not any(isinstance(cfg,dict) and cfg.get('revoked') is not True for cfg in rows.values()):
            return
        def revoke(fresh):
            for sid,cfg in fresh.get('hlt_v2_execution_consents',{}).items():
                if isinstance(cfg,dict):
                    cfg['revoked']=True
                    j=fresh.get('hlt_v2_sessions',{}).get(sid)
                    if isinstance(j,dict) and j.get('schema')==2:
                        j['stop_latched']=True
        try:
            o.store.change(revoke)
            self.stop_notice='UNKNOWN'
        except Exception:
            self.stop_notice='UNKNOWN'
            for sid in rows:self.blocked['v2:'+sid]='取消保存要確認'

    def stop_all(self):
        # Local revocation happens before network I/O; no remote success is inferred.
        self.cancel_setup()
        self.report_cancel.set()
        h=self.hlt
        state=self.o.store.read()
        self.stop_v2_local(state)
        for sid,cfg in state.get('hlt_project_bindings',{}).items():
            if cfg.get('revoked'):continue
            try:
                svc=self.runs.get(sid)
                binding=svc.binding if svc else h.SavedProjectBinding(self.o.store,cfg['project'],sid)
                if svc:svc.stop_local()
                else:binding.revoke()
                def send(sid=sid,binding=binding):
                    try:value=h.send_signed_stop(binding)
                    except Exception:value='UNKNOWN'
                    self.results.put(('stop',sid,value))
                t=threading.Thread(target=send,daemon=False)
                self.stop_threads.append(t);t.start()
            except Exception:
                self.blocked[sid]='取消保存要確認'
                if sid in self.runs and self.runs[sid].control:
                    self.runs[sid].control.stop.set()

    def shutdown(self):
        # Normal close preserves finite grants and all checkpoints.
        self.closing=True
        self.cancel_setup()
        self.report_cancel.set()
        for svc in self.runs.values():
            if svc.runtime is not None:self.o.scheduler.stop(svc.runtime.id)
        for rid in self.v2_job_ids():self.o.scheduler.stop(rid)

    def settings(self):
        import tkinter as tk
        from tkinter import ttk,messagebox,filedialog
        o=self.o;h=self.hlt
        if self.window is not None and self.window.winfo_exists():
            self.window.lift();return
        d=tk.Toplevel(o.root);self.window=d
        d.title('Trading Lab ローカル連携');d.geometry('640x480');d.minsize(480,360)
        # Reserve required actions first. Content may shrink and scroll, never push footer away.
        footer=ttk.Frame(d,padding=6);footer.pack(side='bottom',fill='x')
        for column in range(2):footer.columnconfigure(column,weight=1,uniform='controls')
        self.current_info=tk.StringVar(value='現在の実行状態を確認中')
        current=ttk.Label(d,textvariable=self.current_info,wraplength=600,justify='left',padding=6)
        current.pack(fill='x')
        state=o.store.read();ids=list(state.get('projects',{}))
        rows=self.snapshot(state);self.current_info.set(self.current_summary(rows))
        chooser=ttk.Combobox(d,values=[state['projects'][p].get('name',p) for p in ids],state='readonly')
        chooser.pack(fill='x',padx=8)
        if ids:chooser.current(0)
        selected_v2={}
        summary=tk.StringVar(value='Labで「接続ファイル場所コピー」→ v2接続を選択。契約と実行同意は別です。')
        self.settings_summary=summary;self.settings_launch_run=None
        status=ttk.Label(d,textvariable=summary,wraplength=600,justify='left',padding=6)
        status.pack(fill='x')
        tabs=ttk.Notebook(d);tabs.pack(fill='both',expand=True,padx=6,pady=4)
        prep=ttk.Frame(tabs);history=ttk.Frame(tabs)
        tabs.add(prep,text='接続準備');tabs.add(history,text='保存履歴')
        def scroll_text(frame):
            scroll=ttk.Scrollbar(frame);scroll.pack(side='right',fill='y')
            widget=tk.Text(frame,wrap='word',height=3,yscrollcommand=scroll.set,state='disabled')
            widget.pack(fill='both',expand=True);scroll.configure(command=widget.yview)
            return widget
        def render(widget,value):
            widget.configure(state='normal');widget.delete('1.0','end');widget.insert('1.0',value)
            widget.configure(state='disabled')
        prep_text=scroll_text(prep);history_text=scroll_text(history)
        self.info=tk.StringVar(value=self.describe(rows))
        render(history_text,self.info.get())
        self.info.trace_add('write',lambda *_:render(history_text,self.info.get()))
        def diagnose():
            try:
                from app.deepseek_provider import MODELS
                selected=0<=chooser.current()<len(ids)
                fresh=o.store.read()
                project_ok=selected and bool(fresh.get('projects',{}).get(ids[chooser.current()],{}).get('root'))
                catalog=bool(o.catalog);model=catalog and 0<=o.model.current()<len(o.catalog)
                dm=o.dsmodel.get() or o.book.chats.get(o.cid,{}).get('settings',{}).get('dsmodel','')
                checks=[('対象プロジェクト',project_ok),('GPTモデル一覧',catalog),
                    ('GPTモデル選択',model),('DeepSeek認証設定',bool(o.deepseek_key)),('DeepSeekモデル選択',dm in MODELS),
                    ('別処理なし',not(self.active() or self.busy() or o.scheduler.jobs or o.busy or o.scheduler.updating or o.lab_open))]
                lines=[name+'：'+('設定あり' if ok else '要確認') for name,ok in checks]
                lines+=['GPT/DeepSeekの実認証・Lab接続先・有限許可：接続設定時に照合',
                        '接続情報：Lab側で保存した v1 または v2 の暗号化ファイルを選択',
                        'AI送信：別途明示承認（この診断では送信・許可作成なし）']
                if project_ok and hasattr(o,'hlt_v2_readiness'):
                    v2=o.hlt_v2_readiness(ids[chooser.current()])
                    labels={
                        'PROVIDER_HARD_TOKEN_BOUND_UNPROVEN':'実AIの送信前トークン総量保証が未証明',
                        'INSTALLED_EXECUTION_GRANT_UNAVAILABLE':'v2 実行には別途有限許可が必要',
                        'NO_CONFIRMED_LOCAL_CONTRACT':'保存済み契約なし',
                        'CONTROL_STATE_NEEDS_REVIEW':'契約記録の確認が必要',
                        'STRICT_ACCOUNTING_NEEDS_REVIEW':'予算記録の確認が必要'}
                    lines+=['','新通信 v2：契約確認後、報告値方式の明示承認で有限実行を選択できます。',
                            '保存済み契約：'+str(v2['local_confirmed_contracts'])+'件（現在の接続は未確認）']
                    lines+=['・'+labels.get(code,'要確認') for code in v2['blockers']]
                    lines+=['実行許可・AI送信・予算方針の変更は行いません。']
                render(prep_text,'\n'.join(lines))
            except Exception:render(prep_text,setup_diagnostic('HLT_LOCAL_ERROR'))
        def project_changed(_):
            self.cancel_setup()
            self.settings_launch_run=None
            selected_v2.clear()
            button.configure(state='normal',text='接続ファイルを選択')
            summary.set('対象を変更しました。接続ファイルを選択してください。')
            diagnose()
        chooser.bind('<<ComboboxSelected>>',project_changed)
        def resized(event):
            if event.widget==d:
                for widget in (current,status):widget.configure(wraplength=max(100,event.width-20))
        d.bind('<Configure>',resized)
        diagnose()
        def setup():
            if self.closing or self.active() or self.busy() or o.scheduler.jobs or o.busy or o.scheduler.updating or o.lab_open:
                raise h.HLTError('HLT_BUSY')
            h.require(0<=chooser.current()<len(ids),'HLT_PROJECT')
            project=ids[chooser.current()]
            root=o.store.read().get('projects',{}).get(project,{}).get('root')
            h.require(isinstance(root,str) and bool(root),'HLT_PROJECT_MISSING')
            generation=self.begin_setup()
            try:
                resume=bool(selected_v2)
                expected_contract=None
                if resume:
                    h.require(selected_v2['project']==project and selected_v2['root']==root,'HLT_SETUP_STALE')
                    filename=selected_v2['filename']
                    expected_contract=selected_v2['contract']
                else:
                    filename=filedialog.askopenfilename(parent=d,title='Labの「接続ファイル場所コピー」で取得したパスを貼り付け',
                        filetypes=[('新通信 v2','hlt_v2_pairing.dpapi'),('既存通信 v1','hlt_pairing.dpapi')])
                if not filename or not self.setup_current(generation):
                    self.finish_setup(generation);summary.set('接続ファイル選択を取消しました。');return
                if Path(filename).name=='hlt_v2_pairing.dpapi':
                    # Control-plane setup is explicitly approved, independent
                    # of AI model configuration and execution authority.
                    exchange,mode=o.hlt_v2_prepare_control(filename,project,
                        expected_contract=expected_contract)
                    if not resume and not messagebox.askyesno('v2 通信契約の確認',
                            '対象プロジェクトとの通信契約だけを認証・保存します。AI送信・研究実行・新規実行許可は行いません。続行しますか？',parent=d):
                        self.finish_setup(generation);summary.set('通信契約の確認を取消しました。');return
                    h.require(self.setup_current(generation) and d.winfo_exists()
                        and 0<=chooser.current()<len(ids) and ids[chooser.current()]==project,'HLT_SETUP_STALE')
                    def current():
                        return (self.setup_current(generation) and not self.active() and not o.scheduler.jobs
                            and not o.scheduler.updating and not o.busy and not o.lab_open)
                    h.require(current(),'HLT_BUSY')
                    response=queue.Queue()
                    def check_control():
                        try:
                            result=exchange(approved=True,allowed=current)
                            if resume:
                                check_peer=o.hlt_v2_prepare_peer_check(filename,project,expected_contract)
                                check_peer(allowed=current)
                            response.put(result)
                        except Exception as exc:response.put(setup_diagnostic(exc))
                    self.setup_worker=threading.Thread(target=check_control,daemon=True)
                    self.setup_worker.start()
                    button.configure(state='disabled')
                    summary.set('v2 通信契約を確認中…')
                    def control_ready():
                        if not d.winfo_exists():
                            self.finish_setup(generation);return
                        if not self.setup_current(generation):
                            summary.set('契約確認を取消しました。実行許可なし。')
                            button.configure(state='normal');return
                        try:result=response.get_nowait()
                        except queue.Empty:
                            d.after(100,control_ready);return
                        if type(result) is not dict or result.get('state')!='CONTROL_CONFIRMED':
                            self.finish_setup(generation);button.configure(state='normal')
                            summary.set(result if isinstance(result,str) else 'v2 契約状態を要確認。実行許可なし。')
                            return
                        if not resume:
                            selected_v2.update(filename=filename,project=project,root=root,
                                contract=result['contract_sha256'])
                            self.finish_setup(generation);button.configure(state='normal',text='実行準備を確認')
                            summary.set('v2 契約認証完了。Lab側で実行同意を承認し、ここで「実行準備を確認」を押してください。ファイル再選択不要。')
                            diagnose();return
                        summary.set('v2 契約・Lab実行許可を確認。AI実行はまだ未承認。')
                        try:
                            h.require(self.setup_current(generation) and 0<=chooser.current()<len(ids)
                                and ids[chooser.current()]==project,'HLT_SETUP_STALE')
                            h.require(bool(o.catalog),'HLT_GPT_CATALOG')
                            h.require(0<=o.model.current()<len(o.catalog),'HLT_GPT_MODEL')
                            h.require(bool(o.deepseek_key),'HLT_DEEPSEEK_AUTH')
                            gm=o.catalog[o.model.current()]['slug']
                            dm=o.dsmodel.get() or o.book.chats.get(o.cid,{}).get('settings',{}).get('dsmodel','')
                            roles={stage:dict(provider='DeepSeek',model=dm) if stage in ('CRITIQUE','REASSESS')
                                else dict(provider='GPT',model=gm) for stage in h.STAGES}
                            launch=o.hlt_v2_prepare_reported_run(filename,project,roles,
                                expected_contract=expected_contract)
                            msg=('対象: '+state['projects'][project].get('name',project)+
                                '\nGPT: '+gm+' / DeepSeek: '+dm+
                                '\n固定人工課題のみ。過去の会話・私有成果・市場・2026データ・実売買は対象外。'+
                                '\n最大30分、2サイクル、40変異要求、AI判断10回。'+
                                '\nAPI報告トークン30,000は停止基準です。最後の1応答で超える場合があります。'+
                                '\n厳密上限・Work総使用量・実請求額の保証ではありません。DeepSeekは有料APIです。'+
                                '\n上限到達後は回答を保存し、次のAI送信・研究処理を停止します。'+
                                '\nこの1回の有限実行を開始しますか？')
                            if not messagebox.askyesno('v2 報告値方式・有限実行の承認',msg,parent=d):
                                self.finish_setup(generation);button.configure(state='normal')
                                summary.set('通信契約のみ保存。AI実行は承認されませんでした。');return
                            h.require(d.winfo_exists() and self.setup_current(generation)
                                and 0<=chooser.current()<len(ids) and ids[chooser.current()]==project
                                and 0<=o.model.current()<len(o.catalog)
                                and o.catalog[o.model.current()]['slug']==gm
                                and (o.dsmodel.get() or o.book.chats.get(o.cid,{}).get('settings',{}).get('dsmodel',''))==dm,
                                'HLT_SETUP_STALE')
                            cancel=self.begin_v2_start(generation)
                            started=queue.Queue()
                            def run_host():
                                try:started.put((True,launch(approved=True,allowed=lambda:not cancel.is_set() and not self.closing)))
                                except Exception as exc:started.put((False,setup_diagnostic(exc)))
                            self.setup_worker=threading.Thread(target=run_host,daemon=True)
                            self.setup_worker.start()
                            summary.set('有限実行の準備中…')
                            def launch_ready():
                                if not d.winfo_exists():return
                                try:ok,rid=started.get_nowait()
                                except queue.Empty:d.after(100,launch_ready);return
                                self.finish_v2_start(generation,cancel)
                                success=ok and isinstance(rid,str) and bool(rid) and not cancel.is_set()
                                if success:
                                    self.settings_launch_run=rid
                                    selected_v2.clear()
                                    button.configure(state='normal',text='接続ファイルを選択')
                                else:button.configure(state='normal')
                                summary.set('有限実行を開始しました。途中の個別操作は不要です。'
                                    if success else (rid if not ok
                                    else '開始不可または停止。保存履歴を確認してください。自動再試行なし。'))
                            d.after(100,launch_ready)
                        except Exception as exc:
                            self.cancel_setup();button.configure(state='normal')
                            summary.set(setup_diagnostic(exc))
                    d.after(100,control_ready);return
                h.require(bool(o.catalog),'HLT_GPT_CATALOG: 認証確認・更新でGPTモデル一覧を取得してください')
                h.require(0<=o.model.current()<len(o.catalog),'HLT_GPT_MODEL: GPTモデルを選択してください')
                h.require(bool(o.deepseek_key),'HLT_DEEPSEEK_AUTH: DeepSeek接続設定を確認してください')
                pairing=import_protected_pairing(h,filename)
            except Exception:
                self.finish_setup(generation);raise
            try:
                h.require(pairing.session_id not in o.store.read().get('hlt_project_bindings',{}),'HLT_SETUP_ALREADY_BOUND')
                gm=o.catalog[o.model.current()]['slug']
                dm=o.dsmodel.get() or o.book.chats.get(o.cid,{}).get('settings',{}).get('dsmodel','')
                from app.deepseek_provider import MODELS
                h.require(dm in MODELS,'HLT_DEEPSEEK_MODEL')
                roles={stage:dict(provider='DeepSeek',model=dm) if stage in ('CRITIQUE','REASSESS')
                    else dict(provider='GPT',model=gm) for stage in h.STAGES}
                identity=self._identity(roles)
                self.setup_recheck(generation,project,root,roles,identity)
            except Exception:
                self.finish_setup(generation);raise
            # Safe metadata query only: no calculation, context or AI request.
            response=queue.Queue()
            def check():
                try:
                    c=h.Client(pairing,allowed=lambda op:op=='status',
                        record_intent=lambda *_:False,record_receipt=lambda *_:False)
                    response.put(c.call('status'))
                except h.HLTError as exc:response.put(str(exc))
                except Exception:response.put('HLT_LOCAL_ERROR')
            self.setup_worker=threading.Thread(target=check,daemon=True)
            try:self.setup_worker.start()
            except Exception:
                self.finish_setup(generation);raise
            summary.set('接続相手と有限権限を確認中…')
            button.configure(state='disabled')
            def ready():
                if not d.winfo_exists():
                    self.finish_setup(generation);return
                if not self.setup_current(generation):
                    summary.set('設定を取消しました。新規許可なし。')
                    button.configure(state='normal');return
                try:remote=response.get_nowait()
                except queue.Empty:
                    if d.winfo_exists():d.after(100,ready)
                    return
                try:
                    self.setup_recheck(generation,project,root,roles,identity)
                    h.require(0<=chooser.current()<len(ids) and ids[chooser.current()]==project,'HLT_SETUP_STALE')
                    now=int(time.time())
                    if isinstance(remote,str):raise h.HLTError(remote)
                    h.require(type(remote) is dict and remote['authorized'] is True
                        and remote['next_seq']==1 and remote['last_receipt'] is None
                        and type(remote['expires']) is int and now<remote['expires']<=now+1800
                        and remote['max_ticks']==40,'HLT_REMOTE_AUTHORITY')
                    msg=('プロジェクト: '+state['projects'][project].get('name',project)+
                        '\n計画・改訂・評価: GPT '+gm+'\n批評・再評価: DeepSeek '+dm+
                        '\n既知の人工課題（4分・6分セッションの5分足境界比較）を計画・批評・計算・評価します。新規研究テーマ探索ではありません。'
                        '\n固定人工contextのみを上記AIへ送信します。過去の会話・私有成果・市場・2026は送信しません。'
                        '\n相手側期限まで最大30分、40変異要求、AI判断10回、API報告トークン30,000。Work総利用量・実請求額の上限ではありません。DeepSeekは有料APIです。'
                        '\n途中の個別操作なし。停止で永続取消します。この範囲を許可しますか？')
                    if not messagebox.askyesno('初回のAI送信・有限予算の承認',msg,parent=d):
                        summary.set('AI送信を承認しませんでした。新規許可なし。');return
                    h.require(d.winfo_exists() and 0<=chooser.current()<len(ids) and ids[chooser.current()]==project,'HLT_SETUP_STALE')
                    catalog=self.setup_recheck(generation,project,root,roles,identity)
                    now=int(time.time());h.require(now<remote['expires'],'HLT_AUTHORITY')
                    binding=h.SavedProjectBinding.provision(o.store,project,pairing,issued=now,
                        deadline=remote['expires'],max_ticks=40,max_decisions=10,tokens=30000,
                        roles=roles,approved=True,provider_identity=identity,catalog=catalog,expected_root=root)
                    summary.set('設定保存済み。有効な同一設定で自動接続します。')
                    self.finish_setup(generation)
                    self.poll(force=True)
                except Exception as exc:
                    if d.winfo_exists():summary.set(setup_diagnostic(exc))
                finally:
                    self.finish_setup(generation)
                    if d.winfo_exists():button.configure(state='normal')
            d.after(100,ready)
        def setup_safe():
            self.settings_launch_run=None
            try:setup()
            except Exception as exc:summary.set(setup_diagnostic(exc))
        def close_settings():
            self.cancel_setup()
            d.destroy()
        button=ttk.Button(footer,text='接続ファイルを選択',command=setup_safe)
        controls=(button,ttk.Button(footer,text='連携を停止・許可取消',command=lambda:o.safe(self.stop_all)),
            ttk.Button(footer,text='保存済み証拠',command=lambda:o.safe(self.evidence_window)),
            ttk.Button(footer,text='接続準備を確認',command=diagnose),
            ttk.Button(footer,text='閉じる',command=close_settings))
        for i,control in enumerate(controls):
            control.grid(row=i//2,column=i%2,sticky='ew',padx=3,pady=2)
        self.settings_controls=controls
        d.protocol('WM_DELETE_WINDOW',close_settings)
