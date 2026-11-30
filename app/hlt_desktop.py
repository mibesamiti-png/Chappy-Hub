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
        self.setup_worker=None


    def busy(self):
        return (bool(self.probes) or self.pending_setup is not None or
                (self.setup_worker is not None and self.setup_worker.is_alive()) or
                any(t.is_alive() for t in self.stop_threads))

    def begin_setup(self):
        self.hlt.require(not self.closing and not self.busy(),'HLT_BUSY')
        self.setup_generation+=1
        self.pending_setup=self.setup_generation
        return self.pending_setup

    def cancel_setup(self):
        self.setup_generation+=1
        self.pending_setup=None

    def setup_current(self,generation):
        return not self.closing and self.pending_setup==generation

    def finish_setup(self,generation):
        if self.pending_setup==generation:self.pending_setup=None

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

    def active(self):
        return any(r.runtime is not None and r.runtime.id in self.o.scheduler.jobs for r in self.runs.values())

    def snapshot(self,state=None):
        # Redacted local GUI view; never return the pairing key/config record.
        # Reuse the current scan snapshot only for display, not authorization.
        if state is None:state=self.o.store.read()
        rows=[]
        for sid,cfg in state.get('hlt_project_bindings',{}).items():
            run=state.get('runs',{}).get(cfg.get('run_id'),{})
            ticks=state.get('hlt_sessions',{}).get(sid,{}).get('ticks',[])
            last=ticks[-1].get('result') if ticks else None
            stop=state.get('hlt_stop_observations',{}).get(sid,{})
            rows.append(dict(session=sid,project=cfg.get('project'),deadline=cfg.get('deadline'),
                state=self.blocked.get(sid) or ('取消済み' if cfg.get('revoked') else
                    ('期限外' if time.time()>=cfg.get('deadline',0) else run.get('state','接続待ち'))),
                ticks=len(ticks),max_ticks=cfg.get('max_ticks'),requests=run.get('requests',0),
                max_decisions=cfg.get('max_decisions'),tokens=run.get('input_tokens',0)+run.get('output_tokens',0),
                token_limit=cfg.get('tokens'),cycles=(last or {}).get('completed_cycles'),
                reason=run.get('error') or (last or {}).get('reason'),remote_stop=stop.get('state','未要求')))
        return rows

    def evidence(self):
        """Read only this synthetic link's saved facts; exclude all auth/config."""
        state=self.o.store.read();out=[]
        ledger_rows={}
        try:
            with self.o.ledger_lock:
                _,ledger_rows=self.o.ledger._rows()
        except Exception:
            # Legacy or unreadable ledger: show unavailable, not fabricated zeros.
            pass
        for sid,cfg in state.get('hlt_project_bindings',{}).items():
            run=state.get('runs',{}).get(cfg.get('run_id'),{})
            journal=state.get('hlt_sessions',{}).get(sid,{})
            decisions=state.get('hlt_decisions',{}).get(sid,{})
            out.append(dict(scope=self.hlt.SCOPE,session=sid,deadline=cfg.get('deadline'),revoked=cfg.get('revoked'),
                runtime={k:run.get(k) for k in ('state','phase','error','requests','input_tokens',
                    'output_tokens','usage_missing','hlt_provider_attempts','hlt_terminal')},
                provider_usage=session_usage(run,ledger_rows),
                mutation_intents=len(journal.get('ticks',[])),
                mutation_receipts=sum(t.get('result') is not None for t in journal.get('ticks',[])),
                authenticated_http_requests=None, # peer journal, not Hub tick count
                fixed_computation_receipts=sum((t.get('result') or {}).get('stage')=='FIXED_COMPUTATION' for t in journal.get('ticks',[])),
                ticks=[{k:t.get(k) for k in ('seq','request_sha256','result')} for t in journal.get('ticks',[])],
                decisions=[{k:d.get(k) for k in ('cycle','stage','request_sha256','answer','answer_sha256')}
                    for d in decisions.get('decisions',[])],
                stop={k:state.get('hlt_stop_observations',{}).get(sid,{}).get(k) for k in ('state','reason','at')}))
        return out

    def evidence_window(self):
        import tkinter as tk
        d=tk.Toplevel(self.o.root);d.title('HLT saved evidence');d.geometry('1000x700')
        text=tk.Text(d,wrap='word');text.pack(fill='both',expand=True)
        text.insert('1.0',json.dumps(self.evidence(),ensure_ascii=False,indent=2));text.configure(state='disabled')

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
                self.status='停止通知: '+value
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
        rows=self.snapshot(state)
        if rows:
            r=rows[-1]
            self.status='%s / 通信 %s/%s / AI %s/%s / 人工サイクル %s/2' % (
                r['state'],r['ticks'],r['max_ticks'],r['requests'],r['max_decisions'],
                r['cycles'] if r['cycles'] is not None else '—')
        if self.window is not None and self.window.winfo_exists():
            info=self.describe(rows)
            if self.info.get()!=info:self.info.set(info)
        return self.status

    def describe(self,rows=None):
        if rows is None:rows=self.snapshot()
        if not rows:return '接続未設定。初回だけLab側で有限実行を承認し、暗号化された接続情報を選択してください。'
        return '\n\n'.join('状態: {state}\n通信: {ticks}/{max_ticks}  AI: {requests}/{max_decisions}'
            '  API報告トークン: {tokens}/{token_limit}（Work総利用量ではありません）\n人工サイクル: {cycles}/2  理由: {reason}'
            '\n相手側の永続停止: {remote_stop}\n研究・2026: ロック中'.format(**r) for r in rows)

    def stop_all(self):
        # Local revocation happens before network I/O; no remote success is inferred.
        self.cancel_setup()
        h=self.hlt
        for sid,cfg in self.o.store.read().get('hlt_project_bindings',{}).items():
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
        for svc in self.runs.values():
            if svc.runtime is not None:self.o.scheduler.stop(svc.runtime.id)

    def settings(self):
        import tkinter as tk
        from tkinter import ttk,messagebox,filedialog
        o=self.o;h=self.hlt
        if self.window is not None and self.window.winfo_exists():
            self.window.lift();return
        d=tk.Toplevel(o.root);self.window=d
        d.title('Trading Lab ローカル連携');d.geometry('700x480')
        self.info=tk.StringVar(value=self.describe())
        ttk.Label(d,textvariable=self.info,wraplength=650,justify='left',padding=12).pack(fill='both',expand=True)
        state=o.store.read();ids=list(state.get('projects',{}))
        chooser=ttk.Combobox(d,values=[state['projects'][p].get('name',p) for p in ids],state='readonly')
        chooser.pack(fill='x',padx=12)
        if ids:chooser.current(0)
        summary=tk.StringVar(value='初回設定: 接続情報の選択とAI送信の明示承認。通常運転の操作は不要です。')
        ttk.Label(d,textvariable=summary,wraplength=650,padding=12).pack()
        def setup():
            if self.closing or self.active() or self.busy() or o.scheduler.jobs or o.busy or o.scheduler.updating or o.lab_open:
                raise h.HLTError('HLT_BUSY')
            h.require(0<=chooser.current()<len(ids),'HLT_PROJECT')
            h.require(bool(o.catalog),'HLT_GPT_CATALOG: 認証確認・更新でGPTモデル一覧を取得してください')
            h.require(0<=o.model.current()<len(o.catalog),'HLT_GPT_MODEL: GPTモデルを選択してください')
            h.require(bool(o.deepseek_key),'HLT_DEEPSEEK_AUTH: DeepSeek接続設定を確認してください')
            project=ids[chooser.current()]
            root=o.store.read().get('projects',{}).get(project,{}).get('root')
            h.require(isinstance(root,str) and bool(root),'HLT_PROJECT_MISSING')
            generation=self.begin_setup()
            try:
                filename=filedialog.askopenfilename(parent=d,title='Lab側で保存した hlt_pairing.dpapi',
                    filetypes=[('暗号化された接続情報','hlt_pairing.dpapi')])
                if not filename or not self.setup_current(generation):
                    self.finish_setup(generation);return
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
                except Exception:response.put(None)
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
                    if not messagebox.askyesno('初回のAI送信・有限予算の承認',msg,parent=d):return
                    h.require(d.winfo_exists() and 0<=chooser.current()<len(ids) and ids[chooser.current()]==project,'HLT_SETUP_STALE')
                    catalog=self.setup_recheck(generation,project,root,roles,identity)
                    now=int(time.time());h.require(now<remote['expires'],'HLT_AUTHORITY')
                    binding=h.SavedProjectBinding.provision(o.store,project,pairing,issued=now,
                        deadline=remote['expires'],max_ticks=40,max_decisions=10,tokens=30000,
                        roles=roles,approved=True,provider_identity=identity,catalog=catalog,expected_root=root)
                    summary.set('設定保存済み。有効な同一設定で自動接続します。')
                    self.finish_setup(generation)
                    self.poll(force=True)
                except Exception:
                    if d.winfo_exists():summary.set('接続・権限・保存の照合に失敗。上限や許可は再作成しません。')
                finally:
                    self.finish_setup(generation)
                    if d.winfo_exists():button.configure(state='normal')
            d.after(100,ready)
        button=ttk.Button(d,text='初回接続を設定',command=lambda:o.safe(setup));button.pack(side='left',padx=12,pady=10)
        ttk.Button(d,text='連携を停止・許可取消',command=self.stop_all).pack(side='left',padx=6)
        ttk.Button(d,text='保存済み証拠',command=self.evidence_window).pack(side='left',padx=6)
        def close_settings():
            self.cancel_setup()
            d.destroy()
        ttk.Button(d,text='閉じる',command=close_settings).pack(side='right',padx=12)
        d.protocol('WM_DELETE_WINDOW',close_settings)
