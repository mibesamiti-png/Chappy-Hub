"""Japanese foundation UI, preserving the verified SIWC login and GitHub bridge."""
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from dev_siwc_desktop import App as BaseApp
from app.foundation_conversations import ConversationBook, display_text, readable_details, readable_message
from app.foundation_store import Store, vault_lock, LocalKnowledge, LocalFailure, LocalPolicy
from app.foundation_runtime import Budget, Control, Runtime, Scheduler, recover_runs, local_run_memory
from app.foundation_projects import Workspace, LocalTools, register_project
from app.foundation_python import detect_python, trusted_smoke, inspect_libraries, create_venv
from app.siwc_desktop_core import account_key, live_turn, ensure_session
from app.siwc_login import Session
from app.siwc_protocol import ProtocolError
from app import foundation_update

ROOT=Path(__file__).resolve().parent.parent

class FoundationApp(BaseApp):
    def __init__(self,root,vault,history_vault):
        self.store=Store(history_vault)
        recover_runs(self.store)
        self.scheduler=Scheduler(notify=lambda kind,data:self.events.put((kind,data)))
        self.streams={};self.update_release=None;self.run_view=None
        super().__init__(root,vault,history_vault)
        root.title('Chappy Hub 基盤開発版')
        root.geometry('1180x820')
        self.count.configure(state='normal',values=('1','3','10','30','100'))
        self.early_done.set(True)
        self.stopbutton.configure(command=self.stop_current,text='この会話を停止')
        self.search=tk.StringVar()
        search=ttk.Entry(self.sessions.master,textvariable=self.search);search.pack(fill='x',before=self.sessions)
        self.search.trace_add('write',lambda *_:self.reload_sessions() if self.book else None)
        self.search_entry=search
        ttk.Button(self.new.master,text='会話の管理・設定',command=self.chat_actions).pack(fill='x')
        actions=ttk.Frame(root,padding=6);actions.pack(fill='x')
        for text,cmd in [('プロジェクト',self.projects_dialog),('実行状況・利用量',self.runs_dialog),
                         ('一時停止／再開',self.pause_current),('全タスク停止',self.stop_all),
                         ('コードをコピー',self.copy_code),('開発版の更新',self.updates_dialog)]:
            ttk.Button(actions,text=text,command=cmd).pack(side='left',padx=3)
        self.controls=[w for w in self.controls if w is not self.sessions and w is not self.prompt]
        self.model.bind('<<ComboboxSelected>>',self.save_model)
        self.scheduler.set_limit(int(self.store.read().get('concurrency',1)))
        self.root.after(1000,self.auto_check)
        self.root.after(5000,self.save_draft_tick)

    def save_draft(self):
        if self.book and self.cid and self.cid in self.book.chats:
            cid=self.cid;content=self.prompt.get('1.0','end-1c')
            self.store.save_draft(self.book.key,cid,content)

    def save_draft_tick(self):
        self.safe(self.save_draft)
        self.root.after(5000,self.save_draft_tick)

    def restore_draft(self):
        self.prompt.delete('1.0','end')
        if self.book and self.cid:self.prompt.insert('1.0',self.store.read().get('drafts',{}).get(self.book.key,{}).get(self.cid,''))

    def safe(self,fn):
        try:return fn()
        except (ProtocolError,ValueError,OSError,KeyError) as e:messagebox.showerror('操作を停止',str(e),parent=self.root)

    def start(self,fn):
        if self.scheduler.jobs:
            messagebox.showinfo('実行中','認証変更・固定テストは全タスク停止後に行ってください');return
        # Serialize account changes with renewal and history writes.
        def protected():
            with vault_lock(self.vault):fn()
        super().start(protected)

    def restore_local(self):
        def restore():
            state=self.vault.load()
            if state.get('session'):
                self.book=ConversationBook(self.history_vault,account_key(Session(**state['session'])))
                self.reload_sessions();self.status.set('会話を復元しました。「認証確認・更新」で接続してください')
            else:self.status.set('ChatGPTにログインしてください')
        self.safe(restore)

    def poll(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=='error':
                    self.status.set(data);messagebox.showerror('停止・エラー',data)
                elif kind=='account':
                    session,self.catalog=data
                    self.book=ConversationBook(self.history_vault,account_key(session))
                    self.model['values']=[m['display_name'] for m in self.catalog]
                    if self.catalog:self.model.current(0)
                    self.reload_sessions();self.status.set('認証済み・送信可能')
                elif kind=='approval':
                    name,args,event,answer,control=data
                    answer.append(not control.stop.is_set() and self.approve_dialog(name,args));event.set()
                elif kind=='idle':
                    self.busy=False
                    for w in self.controls:w.configure(state='normal')
                    self.model.configure(state='readonly');self.count.configure(state='normal')
                elif kind=='history':
                    self.streams.pop(data,None)
                    if data==self.cid:self.render()
                elif kind=='delta':
                    cid,delta=data;self.streams[cid]=self.streams.get(cid,'')+delta
                    if cid==self.cid:self.render()
                elif kind=='release':
                    self.update_release=data
                    self.status.set('開発版の更新確認が完了しました')
                    cfg=self.store.read().get('update_settings',{})
                    if cfg.get('automatic') and data[1]['revision']>data[0] and not self.scheduler.jobs and not self.busy:
                        self.install_update(automatic=True)
                elif kind=='run':
                    if self.run_view and self.run_view.winfo_exists():self.refresh_runs()
                    self.status.set(f'実行中 {len(self.scheduler.active)}／待機 {len(self.scheduler.pending)}')
                elif kind=='status':self.status.set(data)
        except queue.Empty:pass
        self.root.after(100,self.poll)

    def fit_dialog(self,window,width,height):
        # Leave space for taskbar and decorations; expanding panes must yield to controls.
        width=min(width,max(320,window.winfo_screenwidth()-64))
        height=min(height,max(240,window.winfo_screenheight()-110))
        window.geometry(f"{width}x{height}+24+24")

    def approve_dialog(self,name,args):
        # All local file reads explicitly authorize sending that result to the selected AI.
        previous=self.root.grab_current()
        d=tk.Toplevel(self.root);d.title('操作の承認：'+name);self.fit_dialog(d,900,680);d.transient(previous or self.root);d.grab_set()
        ttk.Label(d,text=name,font=('TkDefaultFont',12,'bold')).pack(anchor='w',padx=10,pady=(8,2))
        ttk.Label(d,text='送信・対象・変更内容を確認してください。読み取り結果は選択したAIへ送信されます。').pack(anchor='w',padx=10)
        tabs=ttk.Notebook(d);tabs.pack(fill='both',expand=True,padx=8,pady=6)
        raw=json.dumps(args,ensure_ascii=False,indent=2)
        for label,content,font in [('読みやすい表示',readable_details(args),('TkDefaultFont',11)),('生データ（JSON）',raw,('Consolas',10))]:
            frame=ttk.Frame(tabs);tabs.add(frame,text=label)
            scroll=ttk.Scrollbar(frame);scroll.pack(side='right',fill='y')
            text=tk.Text(frame,wrap='word',font=font,yscrollcommand=scroll.set);text.pack(fill='both',expand=True)
            scroll.configure(command=text.yview);text.insert('1.0',content);text.configure(state='disabled')
        result=[False]
        def accept():result[0]=True;d.destroy()
        def copy_raw():
            self.root.clipboard_clear();self.root.clipboard_append(raw)
        bar=ttk.Frame(d);bar.pack(fill='x',pady=8,before=tabs)
        ttk.Button(bar,text='生JSONをコピー',command=copy_raw).pack(side='left',padx=8)
        ttk.Button(bar,text='拒否',command=d.destroy).pack(side='right',padx=8)
        ttk.Button(bar,text='この操作を承認',command=accept).pack(side='right')
        try:self.root.wait_window(d)
        finally:
            if previous and previous.winfo_exists():previous.grab_set()
        return result[0]

    def reload_sessions(self):
        if not self.book:return
        self.save_draft()
        chats=self.book.visible(self.search.get())
        self.sessions.configure(state='normal');self.sessions.delete(0,'end');self.ids=list(chats)
        for cid,c in chats.items():self.sessions.insert('end',(c.get('group','')+' / ' if c.get('group') else '')+c['name'])
        selected=self.book.selected()
        self.cid=selected if selected in chats else next(iter(chats),None)
        if self.cid:self.sessions.selection_set(self.ids.index(self.cid))
        self.restore_model();self.restore_draft();self.render()

    def select_session(self,event=None):
        selection=self.sessions.curselection()
        if selection:
            self.save_draft();self.cid=self.ids[selection[0]];self.book.select(self.cid);self.restore_model();self.restore_draft();self.render()

    def restore_model(self):
        if not self.book or not self.cid:return
        slug=self.book.chats[self.cid].get('settings',{}).get('model')
        budget=self.book.chats[self.cid].get('settings',{}).get('budget',{})
        self.count.set(str(budget.get('turns',3)));self.early_done.set(budget.get('early_done',True))
        for i,m in enumerate(self.catalog):
            if m['slug']==slug:self.model.current(i);break

    def save_model(self,event=None):
        if self.book and self.cid and self.model.current()>=0:
            settings=self.book.chats[self.cid].get('settings',{})
            settings['model']=self.catalog[self.model.current()]['slug']
            self.book.update(self.cid,settings=settings)

    def render(self):
        self.transcript.configure(state='normal');self.transcript.delete('1.0','end')
        self.transcript.tag_configure('code',font=('Consolas',10),background='#eef0f4')
        if self.book and self.cid:
            for msg in self.book.history(self.cid):
                text=readable_message(display_text(msg['content']) if msg['role']=='assistant' else msg['content'])
                self.transcript.insert('end',{'user':'あなた','assistant':'AI'}.get(msg['role'],msg['role'])+'\n')
                for i,part in enumerate(re.split(r'```[^\n]*\n|```',text)):
                    self.transcript.insert('end',part,('code',) if i%2 else ())
                self.transcript.insert('end','\n\n')
            if self.cid in self.streams:self.transcript.insert('end','AI（受信中・未確定）\n'+display_text(self.streams[self.cid]))
        self.transcript.configure(state='disabled');self.transcript.see('end')

    def copy_code(self):
        if not self.book or not self.cid:return
        blocks=[]
        for m in self.book.history(self.cid):blocks.extend(re.findall(r'```[^\n]*\n(.*?)```',m['content'],re.S))
        if not blocks:messagebox.showinfo('コード','コードブロックがありません');return
        n=simpledialog.askinteger('コードをコピー',f'コピーする番号（1～{len(blocks)}、末尾が最新）',initialvalue=len(blocks),minvalue=1,maxvalue=len(blocks))
        if n:self.root.clipboard_clear();self.root.clipboard_append(blocks[n-1])

    def chat_actions(self):
        if not self.book:return
        d=tk.Toplevel(self.root);d.title('会話の管理');d.geometry('760x680')
        cid=self.cid
        if not cid:return
        c=self.book.chats[cid];settings=c.get('settings',{})
        fields={}
        for key,label,value in [('name','会話名',c['name']),('group','フォルダ・グループ',c.get('group','')),
            ('project','プロジェクトID（下の一覧からコピー）',settings.get('project',''))]:
            ttk.Label(d,text=label).pack(anchor='w');v=tk.StringVar(value=value);fields[key]=v;ttk.Entry(d,textvariable=v).pack(fill='x')
        projects=self.store.read().get('projects',{})
        listing=tk.Text(d,height=3);listing.pack(fill='x');listing.insert('1.0','\n'.join(pid+' : '+p['name'] for pid,p in projects.items()))
        ttk.Label(d,text='会話の開発指示').pack(anchor='w');instructions=tk.Text(d,height=5);instructions.pack(fill='x');instructions.insert('1.0',settings.get('instructions',''))
        ttk.Label(d,text='実行予算・終了条件（JSON）').pack(anchor='w');budget=tk.Text(d,height=11);budget.pack(fill='both',expand=True)
        budget.insert('1.0',json.dumps(settings.get('budget',asdict(Budget())),ensure_ascii=False,indent=2))
        def save():
            b=Budget(**json.loads(budget.get('1.0','end')));b.validate()
            settings.update(instructions=instructions.get('1.0','end').strip(),project=fields['project'].get().strip(),budget=asdict(b))
            self.book.update(cid,name=fields['name'].get(),group=fields['group'].get(),settings=settings);self.reload_sessions();d.destroy()
        bar=ttk.Frame(d);bar.pack(fill='x')
        ttk.Button(bar,text='保存',command=lambda:self.safe(save)).pack(side='left')
        ttk.Button(bar,text='複製',command=lambda:self.safe(lambda:(self.book.duplicate(cid),self.reload_sessions(),d.destroy()))).pack(side='left')
        def delete():
            if messagebox.askyesno('会話を削除','ごみ箱へ移動します。後で復元できますか？'):
                if self.current_run(cid):raise ProtocolError('実行中の会話は削除できません')
                self.book.update(cid,deleted=True);self.reload_sessions();d.destroy()
        ttk.Button(bar,text='ごみ箱へ',command=lambda:self.safe(delete)).pack(side='left')
        ttk.Button(bar,text='ごみ箱・復元',command=self.restore_deleted).pack(side='left')
        ttk.Button(bar,text='履歴をエクスポート',command=lambda:self.export_json(c,'conversation.json')).pack(side='left')
        def checkpoint():
            text=simpledialog.askstring('コンテキスト引き継ぎ','重要な指示・完了状況・成果パス・未完了項目を記入。元履歴は保持されます。',parent=d)
            if text:self.book.checkpoint(cid,text)
        ttk.Button(d,text='履歴を保持してコンテキスト引き継ぎ',command=lambda:self.safe(checkpoint)).pack(fill='x')

    def restore_deleted(self):
        deleted={k:v for k,v in self.book.chats.items() if v.get('deleted')}
        d=tk.Toplevel(self.root);d.title('ごみ箱');box=tk.Listbox(d,width=60);box.pack(fill='both',expand=True)
        ids=list(deleted)
        for c in deleted.values():box.insert('end',c['name'])
        def restore():
            if box.curselection():self.book.update(ids[box.curselection()[0]],deleted=False);self.reload_sessions();d.destroy()
        ttk.Button(d,text='選択した会話を復元',command=lambda:self.safe(restore)).pack()

    def export_json(self,data,name):
        path=filedialog.asksaveasfilename(initialfile=name,defaultextension='.json',filetypes=[('JSON','*.json')])
        if path:Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

    def current_run(self,cid=None):
        return next((r for r,_,_ in self.scheduler.jobs.values() if r.cid==(cid or self.cid)),None)

    def stop_current(self):
        r=self.current_run()
        if r:self.scheduler.stop(r.id)
        self.stop.set()

    def pause_current(self):
        r=self.current_run()
        if r:self.scheduler.pause(r.id)

    def stop_all(self):self.scheduler.stop();self.stop.set()

    def send_prompt(self):
        self.safe(self._send_prompt)

    def _send_prompt(self,run_id=None):
        if self.busy or not self.book or not self.cid or self.model.current()<0:raise ProtocolError('認証確認・会話・モデルを確認してください')
        if self.current_run():raise ProtocolError('この会話は実行中です')
        prompt=self.prompt.get('1.0','end').strip()
        if not prompt:return
        cid=self.cid;book=self.book;catalog=list(self.catalog);model=catalog[self.model.current()]['slug']
        settings=book.chats[cid].get('settings',{})
        b=Budget(**settings.get('budget',{}));b.turns=int(self.count.get());b.early_done=bool(self.early_done.get());b.validate()
        pid=settings.get('project','');project=self.store.read().get('projects',{}).get(pid)
        if pid and not project:raise ProtocolError('プロジェクトが見つかりません')
        local=None;root=None
        if project:
            root=project['root'];local=LocalTools(Workspace(root,self.store,pid),project['permissions'],registered=True)
        github=None;write_base=None
        if self.enabled.get():
            parts=self.repo.get().strip().split('/');files=list((ROOT/'.github-mcp-probe').rglob('github-mcp-server.exe'))
            if len(parts)!=2 or len(files)!=1 or not self.token:raise ProtocolError('GitHubリポジトリ・トークン・MCPを確認してください')
            github=(str(files[0].resolve()),parts[0],parts[1],'refs/heads/'+self.branch.get().strip(),self.token)
            if self.write_enabled.get():
                if not self.branch.get().strip().startswith('chappy-work/'):raise ProtocolError('書き込みは chappy-work/* のみです')
                write_base=self.writebase.get().strip()
                # Until a multi-resource lock is implemented, serialize all GitHub writes.
                if self.scheduler.jobs:raise ProtocolError('GitHub書き込みは他タスク終了後に開始してください')
                if not root:root=str(ROOT/'.github-write-resource')
        if any(getattr(r,'github_write',False) for r,_,_ in self.scheduler.jobs.values()):raise ProtocolError('GitHub書き込みタスクの終了を待ってください')
        self.save_model()
        settings=book.chats[cid].get('settings',{})
        settings['budget']=asdict(b);book.update(cid,settings=settings)
        if not messagebox.askyesno('実行予算',f'最大{b.turns}ターン／{b.requests}リクエスト／{b.seconds}秒。\nAPI報告トークン上限 {b.tokens}（実行中1リクエスト分の超過はあり得ます）。\nファイル送信・変更は個別承認。AI生成Pythonの実行は無効です。'):return
        control=Control();runtime=Runtime(self.store,cid,pid,b,control,lambda k,v:self.events.put((k,v)),run_id)
        runtime.github_write=bool(write_base)
        if run_id and (runtime.data.get('model')!=model or runtime.data.get('project')!=pid):raise ProtocolError('再開時は同じモデルとプロジェクトを選択してください')
        b=runtime.budget
        runtime.data['prompt']=prompt;runtime.data['model']=model;runtime.save()
        def approve(name,args):
            event=threading.Event();answer=[];self.events.put(('approval',(name,args,event,answer,control)))
            while not event.wait(.1):
                if control.stop.is_set():return False
            return bool(answer and answer[0]) and not control.stop.is_set()
        def execute(current,r):
            context=book.context(cid)
            if project and project.get('instructions'):context=[{'role':'developer','content':project['instructions']}]+context
            def before_request():
                if local:local.assert_current()
                r.before_request()
            return asyncio.run(live_turn(self.vault,context,current,model,catalog,github,approve,control.stop.is_set,write_base,
                local_tools=local,before_request=before_request,on_response=r.on_response,
                on_delta=lambda delta:self.events.put(('delta',(cid,delta))),on_tool=r.on_tool,write_store=self.store))
        def commit(current,answer):book.commit(cid,current,answer);self.events.put(('history',cid))
        objective=None
        if b.objective_path:
            if not project:raise ProtocolError('ファイル完了条件にはプロジェクトが必要です')
            import hashlib
            workspace=Workspace(project['root'],self.store,pid)
            workspace.path(b.objective_path)
            def objective():
                try:return hashlib.sha256(workspace.read(b.objective_path).encode()).hexdigest()==b.objective_sha256
                except (OSError,ProtocolError):return False
        self.streams.pop(cid,None)
        self.scheduler.submit(runtime,lambda:runtime.run(prompt,execute,commit,objective),root)

    def memory_evidence_projection(self,state,run):
        link=getattr(self,"hlt_link",None)
        if link and run["conversation"].startswith("hlt:"):
            return link.hlt.local_memory_projection(state,run)
        return {}

    def memory_knowledge_facts(self,state,project,run_id):
        link=getattr(self,"hlt_link",None)
        if not link:return []
        return link.hlt.local_knowledge_facts(state,project,run_id)

    def memory_capture_knowledge(self,project,run_id):
        link=getattr(self,"hlt_link",None)
        if not link:raise ProtocolError('知識の取得元がありません')
        return link.hlt.capture_local_knowledge(self.store,project,run_id)

    def runs_dialog(self):
        if self.run_view and self.run_view.winfo_exists():self.run_view.lift();return
        d=tk.Toplevel(self.root);d.title('実行状況・API利用量');d.geometry('920x650');self.run_view=d
        bar=ttk.Frame(d);bar.pack(fill='x');ttk.Label(bar,text='同時実行数（API上限の保証値ではありません）').pack(side='left')
        value=tk.StringVar(value=str(self.scheduler.limit));ttk.Spinbox(bar,from_=1,to=8,textvariable=value,width=4).pack(side='left')
        def change():
            n=int(value.get());self.scheduler.set_limit(n);self.store.change(lambda s:s.__setitem__('concurrency',n))
        ttk.Button(bar,text='適用',command=lambda:self.safe(change)).pack(side='left')
        self.runs_text=tk.Text(d,wrap='word');self.runs_text.pack(fill='both',expand=True)
        ttk.Button(d,text='履歴・最終結果を保存',command=lambda:self.export_json(self.store.read().get('runs',{}),'runs.json')).pack(side='left')
        def resume():
            rid=simpledialog.askstring('再開','再開する実行ID。未確定の通信・ツール操作は再送しません。',parent=d)
            runs=self.store.read().get('runs',{})
            if rid in runs:
                if runs[rid].get('conversation','').startswith('hlt-v2:') or runs[rid].get('memory_policy_only') or runs[rid].get('provider') in ('Debug','Joint','DeepSeek','Batch'):
                    raise ProtocolError('この実行の自動再開は未対応です。保存済み成果を確認してください')
                self.cid=runs[rid]['conversation'];self.book.select(self.cid);self.reload_sessions()
                self.prompt.delete('1.0','end');self.prompt.insert('1.0',runs[rid].get('prompt','続けてください'))
                self._send_prompt(rid)
        ttk.Button(d,text='保存地点から再開',command=lambda:self.safe(resume)).pack(side='left');self.refresh_runs()
        def limits():
            old=self.store.read().get('usage_limits',dict(daily_requests=0,daily_tokens=0,project_requests=0,project_tokens=0))
            value=simpledialog.askstring('日別・プロジェクト別の共有上限','0は共有上限なし。実行ごとの有限予算は引き続き必要です。\nJSON:',initialvalue=json.dumps(old),parent=d)
            if value:
                new=json.loads(value)
                if set(new)!=set(old) or not all(type(v)is int and 0<=v<=100000000 for v in new.values()):raise ProtocolError('上限の設定値が不正です')
                self.store.change(lambda s:s.__setitem__('usage_limits',new))
        ttk.Button(d,text='共有利用上限',command=lambda:self.safe(limits)).pack(side='left')
        def memory_view():
            rid=simpledialog.askstring('短期メモリ（閲覧のみ）','実行IDを指定してください',parent=d)
            if not rid:return
            r=self.store.read().get('runs',{}).get(rid)
            if not r:raise ProtocolError('実行が見つかりません')
            link=getattr(self,"hlt_link",None)
            value=local_run_memory(self.store,rid,project=r['project'],conversation=r['conversation'],
                evidence_projector=self.memory_evidence_projection)
            w=tk.Toplevel(d);w.title('保存済み短期メモリ・外部送信なし');w.geometry('780x560')
            view=tk.Text(w,wrap='word');view.pack(fill='both',expand=True)
            view.insert('1.0',json.dumps(value,ensure_ascii=False,indent=2))
            view.configure(state='disabled')
        ttk.Button(d,text='短期メモリ',command=lambda:self.safe(memory_view)).pack(side='left')
        def knowledge_view():
            link=getattr(self,"hlt_link",None)
            if not link:raise ProtocolError('知識の取得元がありません')
            snapshot=self.store.read()
            projects=snapshot.get('projects',{})
            if not projects:raise ProtocolError('登録済みプロジェクトがありません')
            w=tk.Toplevel(d);w.title('長期メモリ・ローカルのみ');w.geometry('900x620')
            bar=ttk.Frame(w);bar.pack(fill='x')
            ttk.Label(bar,text='対象プロジェクト').pack(side='left')
            ids=list(projects)
            picker=ttk.Combobox(bar,state='readonly',values=[projects[p].get('name',p)+' / '+p for p in ids],width=44)
            picker.pack(side='left',fill='x',expand=True);picker.current(0)
            text=tk.Text(w,wrap='word');text.pack(fill='both',expand=True)
            def selected():
                i=picker.current()
                if i<0:raise ProtocolError('プロジェクトを選択してください')
                return ids[i]
            def refresh():
                rows=LocalKnowledge(self.store,selected()).inspect(self.memory_knowledge_facts)
                text.configure(state='normal');text.delete('1.0','end')
                text.insert('1.0',json.dumps(rows,ensure_ascii=False,indent=2))
                text.configure(state='disabled')
            def capture():
                p=selected()
                rid=simpledialog.askstring('保存済み人工結果を記憶','完了したHLT実行ID（外部送信なし）',parent=w)
                if not rid:return
                if not messagebox.askyesno('ローカル保存','固定人工実測値7項目を選択したプロジェクトに記憶します。AI送信・再実行・許可付与は行いません。',parent=w):return
                self.memory_capture_knowledge(p,rid)
                refresh()
            def disable():
                p=selected();kb=LocalKnowledge(self.store,p)
                key=simpledialog.askstring('知識の無効化','知識ID（元の証拠と履歴は保持）',parent=w)
                if not key:return
                row=next((x for x in kb.inspect(self.memory_knowledge_facts) if x['id']==key),None)
                if not row or row['history'][-1]['status']!='ACTIVE':
                    raise ProtocolError('有効な知識が見つかりません')
                if messagebox.askyesno('無効化','この知識を無効化しますか？',parent=w):
                    kb.disable(key,row['history'][-1]['sha256']);refresh()
            ttk.Button(bar,text='表示更新',command=lambda:self.safe(refresh)).pack(side='left')
            footer=ttk.Frame(w);footer.pack(fill='x')
            ttk.Button(footer,text='人工結果を記憶',command=lambda:self.safe(capture)).pack(side='left')
            ttk.Button(footer,text='無効化',command=lambda:self.safe(disable)).pack(side='left')
            picker.bind('<<ComboboxSelected>>',lambda _:self.safe(refresh))
            refresh()
        ttk.Button(d,text='長期メモリ',command=lambda:self.safe(knowledge_view)).pack(side='left')
        ttk.Button(d,text='記憶管理',command=lambda:self.safe(self.memory_manager_dialog)).pack(side='left')



    def submit_policy_memory_request(self, *, scope, prompt, review_source=None):
        """Explicit one-shot text request; answer stays in local run history."""
        from copy import deepcopy
        from app.foundation_store import owner_policy_packet
        from app.foundation_projects import validate_root
        if (self.busy or self.scheduler.jobs or self.scheduler.updating or getattr(self,'lab_open',False)
                or not self.book or self.book.key!=scope['account'] or self.cid!=scope['conversation']):
            raise ProtocolError('実行中または会話が変更されました')
        if type(prompt) is not str or not prompt.strip() or len(prompt)>30000:
            raise ProtocolError('作業指示を入力してください')
        scope=deepcopy(scope);cid=scope['conversation'];pid=scope['project']
        state=self.store.read()
        settings=state['books'][scope['account']][cid]['settings']
        provider=settings.get('provider','GPT')
        if provider not in ('GPT','DeepSeek'):raise ProtocolError('GPTまたはDeepSeekの会話を選択してください')
        owner_policy_packet(self.store,provider=provider,**scope)
        review_scope=None;adapter=None;initial_evidence=None
        if review_source is not None:
            from app.foundation_store import model_review_prompt,select_memory_for_source
            if type(review_source) is not dict or set(review_source)!={'run_id','result_sha256','fields'}:
                raise ProtocolError('MEMORY_MODEL_REVIEW_SCOPE')
            link=getattr(self,'hlt_link',None)
            if link is None:raise ProtocolError('知識の取得元がありません')
            adapter=self.memory_knowledge_facts
            review_scope={'account':scope['account'],'project':pid,'conversation':cid,**deepcopy(review_source)}
            prompt=model_review_prompt(prompt,review_scope['fields'])
            view=select_memory_for_source(self.store,adapter,**review_scope)
            if view['unknown']:raise ProtocolError('MEMORY_REVIEW_EVIDENCE_UNAVAILABLE')
            initial_evidence={x['id']:x['revision'] for x in view['evidence']}
        root=str(validate_root(state['projects'][pid]['root']))
        catalog=list(self.catalog)
        client=None
        if provider=='GPT':
            index=self.model.current()
            if not 0<=index<len(catalog):raise ProtocolError('GPTモデルを選択してください')
            model=catalog[index]['slug']
        else:
            from app.deepseek_provider import DeepSeekClient,MODELS
            if not getattr(self,'deepseek_key',None) or not getattr(self,'ledger',None):
                raise ProtocolError('DeepSeek接続設定を確認してください')
            model=self.dsmodel.get()
            if model not in MODELS:raise ProtocolError('DeepSeekモデルを選択してください')
            client=DeepSeekClient(self.deepseek_key)
        budget=Budget(**settings.get('budget',{}));budget.validate()
        budget.turns=1;budget.requests=1;budget.early_done=False
        budget.objective_path='';budget.objective_sha256='';budget.end_text=''
        control=Control()
        runtime=Runtime(self.store,cid,pid,budget,control,lambda k,v:self.events.put((k,v)))
        runtime.data.update(provider=provider,model=model,prompt=prompt,memory_policy_only=True,
                            memory_policy_scope=scope)
        if review_scope is not None:runtime.data['memory_review_scope']=review_scope
        runtime.save()
        def approved(detail):
            event=threading.Event();answer=[]
            self.events.put(('approval',('方針記憶 / '+provider,{'provider':provider,'model':model,
                'paid':provider=='DeepSeek','maximum_requests':1,'budget':asdict(budget),
                'request':detail},event,answer,control)))
            while not event.wait(.1):
                if control.stop.is_set():return False
            if not answer or not answer[0] or control.stop.is_set():return False
            if review_scope is not None:
                view=select_memory_for_source(self.store,adapter,**review_scope)
                if view['unknown'] or {x['id']:x['revision'] for x in view['evidence']}!=initial_evidence:
                    raise ProtocolError('MEMORY_REVIEW_EVIDENCE_CHANGED')
            return not control.stop.is_set()
        def request(current,r):
            # Do not include conversation history, project instructions, files
            # or local evidence. Both adapters validate scope again at dispatch.
            if provider=='GPT':
                return asyncio.run(live_turn(self.vault,[],current,model,catalog,None,
                    lambda *_:False,control.stop.is_set,before_request=r.before_request,
                    on_response=r.on_response,approve_request=approved,
                    memory_scope=scope,memory_runtime=r,structured_answer=review_scope is not None))
            from app.deepseek_provider import owner_policy_turn
            return asyncio.run(owner_policy_turn(client,self.vault,r,self.ledger,self.ledger_lock,
                scope=scope,current_key=lambda:self.deepseek_key,history=[],prompt=current,model=model,
                approve_request=approved,stopped=control.stop.is_set))
        def execute(current,r):
            answer=request(current,r)
            if review_scope is not None:
                from app.foundation_store import review_model_text
                r.data['memory_review']=review_model_text(self.store,adapter,scope=review_scope,
                    answer=answer,stopped=control.stop.is_set)
                r.save()
            return answer
        def work():
            runtime.run(prompt,execute,lambda *_:None,
                objective=lambda: not control.stop.is_set() and (review_scope is None or
                    runtime.data.get('memory_review',{}).get('status')=='TYPED_VALUES_MATCH'),
                checkpoint_stop=control.stop.is_set)
            if review_scope is not None and runtime.data['state']=='budget_reached':
                runtime.state('needs_review')
        # No ordinary chat history: subsequent requests cannot silently
        # retransmit the memory-assisted answer. No automatic revision send.
        self.scheduler.submit(runtime,work,root)
        return runtime.id

    def memory_manager_dialog(self):
        """Optional local management. No polling, egress or execution control."""
        if not self.book or not self.cid:raise ProtocolError('会話を選択してください')
        account=self.book.key;cid=self.cid
        state=self.store.read()
        chat=state.get('books',{}).get(account,{}).get(cid,{})
        project=chat.get('settings',{}).get('project')
        if chat.get('deleted') or project not in state.get('projects',{}):
            raise ProtocolError('会話の設定でプロジェクトを選択してください')
        def scope():
            if not self.book or self.book.key!=account or self.cid!=cid:
                raise ProtocolError('会話が変更されました。記憶管理を開き直してください')
            s=self.store.read()
            c=s.get('books',{}).get(account,{}).get(cid,{})
            if c.get('deleted') or c.get('settings',{}).get('project')!=project or project not in s.get('projects',{}):
                raise ProtocolError('プロジェクトが変更されました')
            return s
        def editable():
            scope()
            if self.busy or self.scheduler.jobs or self.scheduler.updating:
                raise ProtocolError('記憶の変更は実行停止後に行ってください')
        w=tk.Toplevel(self.root);w.title('記憶管理（ローカル）');w.geometry('850x620')
        ttk.Label(w,text='対象：'+state['projects'][project].get('name',project)+
            ' / '+chat.get('name',cid),padding=8).pack(anchor='w')
        ttk.Label(w,text='保存・無効化のみ。AIへの送信許可や実行権限は付与しません。',padding=4).pack(anchor='w')
        tabs=ttk.Notebook(w);tabs.pack(fill='both',expand=True,padx=8,pady=6)
        pf=ttk.Frame(tabs);ff=ttk.Frame(tabs);tabs.add(pf,text='開発方針');tabs.add(ff,text='失敗記録')
        policy=LocalPolicy(self.store,account,project)
        table=ttk.Treeview(pf,columns=('key','origin','value','status','revision'),show='headings',height=9)
        for col,label,width in [('key','項目',150),('origin','出所',120),('value','設定',180),('status','状態',80),('revision','履歴',60)]:
            table.heading(col,text=label);table.column(col,width=width)
        table.pack(fill='both',expand=True)
        keys=list(LocalPolicy.OPTIONS)
        labels={'development_priority':'開発優先','verification_style':'検証方針','optimization_style':'最適化方針'}
        values={'COMPLETE_FIRST':'完成優先','EXPLORE_FIRST':'探索優先','EVIDENCE_FIRST':'証拠重視',
                'EXPLORATORY':'探索的検証','MEASURE_FIRST':'測定優先','DEFER_UNTIL_NEEDED':'必要になるまで保留'}
        origins={'OWNER_SELECTION':'ユーザー','INFERRED_SUGGESTION':'AIの推測'}
        chooser=ttk.Combobox(pf,state='readonly',values=[labels[k] for k in keys]);chooser.pack(fill='x')
        chooser.current(0)
        choice=ttk.Combobox(pf,state='readonly');choice.pack(fill='x')
        def change_key(_=None):
            choice['values']=[values[v] for v in LocalPolicy.OPTIONS[keys[chooser.current()]]]
            choice.current(0)
        chooser.bind('<<ComboboxSelected>>',change_key);change_key()
        pdetail=tk.Text(pf,height=7,wrap='word',state='disabled');pdetail.pack(fill='both',expand=True)
        prows={}
        def show_text(widget,data):
            widget.configure(state='normal');widget.delete('1.0','end')
            widget.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2));widget.configure(state='disabled')
        def refresh_policy():
            scope();table.delete(*table.get_children());prows.clear()
            for row in policy.inspect():
                last=row['history'][-1];iid=last['origin']+':'+last['key'];prows[iid]=row
                table.insert('','end',iid=iid,values=(labels[last['key']],origins[last['origin']],
                    values[last['value']],last['status'],last['revision']))
            show_text(pdetail,{})
        def policy_detail(_=None):
            scope();selection=table.selection()
            show_text(pdetail,prows[selection[0]] if selection else {})
        table.bind('<<TreeviewSelect>>',lambda e:self.safe(lambda:policy_detail(e)))
        def set_owner():
            editable();i=chooser.current();j=choice.current()
            if i<0 or j<0:raise ProtocolError('方針を選択してください')
            key=keys[i];value=LocalPolicy.OPTIONS[key][j]
            row=prows.get('OWNER_SELECTION:'+key);expected=row['history'][-1]['sha256'] if row else None
            if messagebox.askyesno('方針保存',labels[key]+'：'+values[value]+' をユーザー方針として保存しますか？',parent=w):
                editable();policy.record_owner_selection(key,value,expected_revision=expected);refresh_policy()
        def disable_policy():
            editable();selection=table.selection()
            if len(selection)!=1:raise ProtocolError('無効化する方針を選択してください')
            last=prows[selection[0]]['history'][-1]
            if last['status']!='ACTIVE':raise ProtocolError('既に無効です')
            if messagebox.askyesno('方針の無効化','履歴を保持して無効化しますか？',parent=w):
                editable();policy.disable(last['key'],last['origin'],expected_revision=last['sha256']);refresh_policy()
        bar=ttk.Frame(pf);bar.pack(fill='x')
        for label,cmd in [('ユーザー方針を保存',set_owner),('選択を無効化',disable_policy),('表示更新',refresh_policy)]:
            ttk.Button(bar,text=label,command=lambda cmd=cmd:self.safe(cmd)).pack(side='left')
        def send_selected_policy(verify=False):
            editable();selection=table.selection()
            if not selection:raise ProtocolError('送信候補のユーザー方針を選択してください')
            revisions={}
            for iid in selection:
                row=prows[iid]['history'][-1]
                if row['origin']!='OWNER_SELECTION' or row['status']!='ACTIVE':
                    raise ProtocolError('有効なユーザー方針のみ選択できます')
                revisions[row['key']]=row['sha256']
            prompt=simpledialog.askstring('方針を使う単発AI回答',
                '新しい作業指示を入力してください。会話履歴・ファイル・失敗記録は送信しません。\n回答は実行状況に保存します。',parent=w)
            if not prompt:return
            editable();source=None
            if verify:
                from app.foundation_store import MODEL_REVIEW_FIELDS
                link=getattr(self,'hlt_link',None)
                if not link:raise ProtocolError('知識の取得元がありません')
                groups={}
                for row in LocalKnowledge(self.store,project).inspect(self.memory_knowledge_facts):
                    fact=row['history'][-1]['fact']
                    if row['verification']=='RECEIPT_BOUND' and fact['field'] in MODEL_REVIEW_FIELDS:
                        groups.setdefault((fact['run_id'],fact['result_sha256']),set()).add(fact['field'])
                options=sorted(groups)
                if not options:raise ProtocolError('照合可能な人工実測記憶がありません')
                if len(options)>20:raise ProtocolError('候補が20件を超えています。長期メモリで整理してください')
                listing='\n'.join(str(i+1)+': '+r[:12]+' / '+h[:12]+' / '+str(len(groups[(r,h)]))+'項目'
                                  for i,(r,h) in enumerate(options))
                index=simpledialog.askinteger('照合する人工結果','選択した結果だけをローカルで照合します。\n'+listing,
                    minvalue=1,maxvalue=len(options),parent=w)
                if index is None:return
                r,h=options[index-1]
                source={'run_id':r,'result_sha256':h,'fields':sorted(groups[(r,h)])}
            editable()
            rid=self.submit_policy_memory_request(scope={'account':account,'project':project,
                'conversation':cid,'revisions':revisions},prompt=prompt,review_source=source)
            messagebox.showinfo('実行登録','送信内容の確認後、最大1回実行します。実行ID：'+rid,parent=w)
        ttk.Button(bar,text='選択方針で単発AI回答',command=lambda:self.safe(send_selected_policy)).pack(side='left')
        ttk.Button(bar,text='単発AI回答＋数値照合',command=lambda:self.safe(lambda:send_selected_policy(True))).pack(side='left')
        flist=ttk.Treeview(ff,columns=('field','wrong','actual','unit','verification'),show='headings',height=8)
        for col,label,width in [('field','項目',180),('wrong','誤答',70),('actual','実測',70),('unit','単位',110),('verification','証拠状態',240)]:
            flist.heading(col,text=label);flist.column(col,width=width)
        flist.pack(fill='both',expand=True)
        fdetail=tk.Text(ff,height=10,wrap='word',state='disabled');fdetail.pack(fill='both',expand=True)
        failures=LocalFailure(self.store,project);frows={}
        def refresh_failures():
            scope();flist.delete(*flist.get_children());frows.clear()
            link=getattr(self,'hlt_link',None)
            adapter=self.memory_knowledge_facts
            for row in failures.inspect(adapter):
                e=row['record']['event'];fact=e['observed'];iid=row['id'];frows[iid]=row
                flist.insert('','end',iid=iid,values=(fact['field'],e['asserted_value'],fact['value'],fact['unit'],row['verification']))
            show_text(fdetail,{})
        def failure_detail(_=None):
            scope();selection=flist.selection()
            show_text(fdetail,frows[selection[0]] if selection else {})
        flist.bind('<<TreeviewSelect>>',lambda e:self.safe(lambda:failure_detail(e)))
        def disable_failure():
            editable();selection=flist.selection()
            if len(selection)!=1:raise ProtocolError('無効化する失敗記録を選択してください')
            row=frows[selection[0]]
            if row['record']['disabled'] is not None:raise ProtocolError('既に無効です')
            if messagebox.askyesno('失敗記録の無効化','元の証拠を保持して無効化しますか？',parent=w):
                editable();failures.disable(row['id'],row['record']['event_sha256']);refresh_failures()
        bar=ttk.Frame(ff);bar.pack(fill='x')
        ttk.Button(bar,text='選択を無効化',command=lambda:self.safe(disable_failure)).pack(side='left')
        ttk.Button(bar,text='表示更新',command=lambda:self.safe(refresh_failures)).pack(side='left')
        ttk.Button(w,text='閉じる',command=w.destroy).pack(anchor='e',padx=8,pady=6)
        refresh_policy();refresh_failures()
        return w

    def refresh_runs(self):
        runs=self.store.read().get('runs',{})
        totals={}
        for r in runs.values():
            key=r['day']+' / '+(r.get('project') or '会話')
            t=totals.setdefault(key,{'requests':0,'input_tokens':0,'output_tokens':0,'tools':0,'seconds':0,'usage_missing':0})
            for k in t:t[k]+=r.get(k,0)
        text='ChatGPTプランの残量：取得不可。表示はこのアプリが取得した利用量です。\n\n'
        state=self.store.read()
        text+=json.dumps({'実行開始日ごとの集計':totals,'日別API利用量':state.get('usage_daily',{}),
                         '日別プロジェクトAPI利用量':state.get('usage_project_daily',{}),'実行':runs,
                         '固定Pythonテスト':state.get('python_tests',[])},ensure_ascii=False,indent=2)
        self.runs_text.configure(state='normal');self.runs_text.delete('1.0','end');self.runs_text.insert('1.0',text);self.runs_text.configure(state='disabled')

    def projects_dialog(self):
        d=tk.Toplevel(self.root);d.title('ローカルプロジェクト');d.geometry('900x700')
        box=tk.Listbox(d,height=5);box.pack(fill='x');ids=[]
        form=tk.Text(d,height=12);form.pack(fill='both',expand=True)
        def reload():
            ids[:]=list(self.store.read().get('projects',{}));box.delete(0,'end')
            for p in self.store.read().get('projects',{}).values():box.insert('end',p['name']+' / '+p['root'])
        def select(_=None):
            if box.curselection():form.delete('1.0','end');form.insert('1.0',json.dumps(self.store.read()['projects'][ids[box.curselection()[0]]],ensure_ascii=False,indent=2))
        box.bind('<<ListboxSelect>>',select)
        def add(create=False):
            parent=filedialog.askdirectory(title='新規作成先の親フォルダ' if create else '既存プロジェクトフォルダ')
            if not parent:return
            root=parent
            if create:
                name=simpledialog.askstring('新規プロジェクト','新しいフォルダ名')
                if not name or '/' in name or '\\' in name or ':' in name or name in ('.','..'):raise ProtocolError('フォルダ名が不正です')
                root=str(Path(parent)/name)
            register_project(self.store,root,Path(root).name,create);reload()
        def current():
            if not box.curselection():raise ProtocolError('プロジェクトを選択してください')
            pid=ids[box.curselection()[0]];return pid,self.store.read()['projects'][pid]
        def save():
            if self.scheduler.jobs:raise ProtocolError('設定変更はタスク停止後に行ってください')
            pid,p=current();new=json.loads(form.get('1.0','end'))
            if set(new)!=set(p) or new['root']!=p['root']:raise ProtocolError('登録先・項目名は変更できません')
            if not isinstance(new['permissions'],dict) or set(new['permissions'])!={'send_files','write'} or not all(type(v)is bool for v in new['permissions'].values()):raise ProtocolError('権限はtrue/falseで指定してください')
            if new['provider']!='openai':raise ProtocolError('この版はOpenAIのみ対応しています')
            if new['permissions']!=p['permissions'] and not messagebox.askyesno('権限変更','ファイルの外部送信・変更権限を設定します。操作ごとの承認も必要です。'):return
            self.store.change(lambda s:s['projects'].__setitem__(pid,new));reload()
        bar=ttk.Frame(d);bar.pack(fill='x')
        for label,cmd in [('既存を登録',lambda:add()),('新規フォルダ',lambda:add(True)),('設定を保存',save)]:
            ttk.Button(bar,text=label,command=lambda cmd=cmd:self.safe(cmd)).pack(side='left')
        ttk.Label(d,text='権限は初期状態で無効。AI生成プログラムの実行には別途隔離バックエンドが必要です。').pack(anchor='w')
        filebar=ttk.Frame(d);filebar.pack(fill='x');name=tk.StringVar();ttk.Entry(filebar,textvariable=name).pack(side='left',fill='x',expand=True)
        output=tk.Text(d,height=10);output.pack(fill='both',expand=True)
        def operation(op):
            if self.scheduler.jobs:raise ProtocolError('ファイル管理はタスク停止後に行ってください')
            pid,p=current();w=Workspace(p['root'],self.store,pid)
            result=None
            if op=='list':result='\n'.join(w.listing(name.get()))
            elif op=='read':result=w.read(name.get())
            elif op=='write':result='バックアップID: '+w.write(name.get(),output.get('1.0','end-1c'),self.approve_dialog)
            elif op=='mkdir':w.mkdir(name.get(),self.approve_dialog);result='作成しました'
            elif op=='undo':w.undo(name.get(),self.approve_dialog);result='復元しました'
            output.delete('1.0','end');output.insert('1.0',result or '')
        for label,op in [('一覧・検索','list'),('読込','read'),('作成・上書き','write'),('フォルダ作成','mkdir'),('IDで取り消し','undo')]:
            ttk.Button(filebar,text=label,command=lambda op=op:self.safe(lambda:operation(op))).pack(side='left')
        def smoke():
            _,p=current();python=p.get('python') or detect_python()[0]
            if not messagebox.askyesno('固定Pythonテスト',f'{python}\n固定の合計計算だけを実行します。プロジェクトコードは実行しません。'):return
            def work():
                result=trusted_smoke(python,lambda *_:True,self.stop)
                self.store.change(lambda s:s.setdefault('python_tests',[]).append(result))
                self.events.put(('status',f'固定Pythonテスト終了：exit={result["exit_code"]}、結果は利用履歴に保存'))
            self.start(work)
        ttk.Button(d,text='Python検出・固定テスト',command=lambda:self.safe(smoke)).pack(side='left')
        ttk.Button(d,text='Python候補',command=lambda:messagebox.showinfo('Python','\n'.join(detect_python()))).pack(side='left')
        def environment(venv=False):
            pid,p=current();python=p.get('python') or detect_python()[0]
            label='新規.venvを作成します（pipなし）。既存環境は上書きしません。' if venv else 'ライブラリのメタデータだけを読み取ります。'
            if not self.approve_dialog('PYTHON ENVIRONMENT',{'python':python,'project':p['root'],'action':label}):return
            def work():
                result=create_venv(python,p['root'],lambda *_:True,self.stop) if venv else inspect_libraries(python,lambda *_:True,self.stop)
                self.store.change(lambda s:s.setdefault('python_tests',[]).append(result))
                if venv and result['exit_code']==0:
                    exe=Path(p['root'])/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
                    self.store.change(lambda s:s['projects'][pid].__setitem__('python',str(exe)))
                self.events.put(('status','Python環境操作が終了しました。実行状況画面で結果を確認してください'))
            self.start(work)
        ttk.Button(d,text='ライブラリ確認',command=lambda:self.safe(environment)).pack(side='left')
        ttk.Button(d,text='新規venv（pipなし）',command=lambda:self.safe(lambda:environment(True))).pack(side='left')
        reload()

    def auto_check(self):
        cfg=self.store.read().get('update_settings',{})
        interval=max(1,int(cfg.get('minutes',60)))*60
        import time
        now=time.time()
        if cfg.get('automatic') and now-cfg.get('last_check',0)>=interval and not self.busy and not self.scheduler.jobs:
            self.store.change(lambda s:s.setdefault('update_settings',{}).__setitem__('last_check',now));self.check_updates()
        self.root.after(10000,self.auto_check)

    def check_updates(self):
        def work():
            try:self.events.put(('release',foundation_update.check(ROOT)))
            except Exception:self.events.put(('status','開発版の更新を確認できません。現在の版を利用できます'))
        threading.Thread(target=work,daemon=True).start()

    def updates_dialog(self):
        d=tk.Toplevel(self.root);d.title('開発版の自動更新');d.geometry('680x460')
        cfg=self.store.read().get('update_settings',{});automatic=tk.BooleanVar(value=cfg.get('automatic',False));minutes=tk.StringVar(value=str(cfg.get('minutes',60)))
        ttk.Label(d,text='公開版と分離した開発版チャンネル\n'+foundation_update.CHANNEL).pack()
        ttk.Checkbutton(d,text='自動更新を有効化（タスクがない時に再起動）',variable=automatic).pack(anchor='w')
        ttk.Label(d,text='更新確認間隔（分）').pack(anchor='w');ttk.Entry(d,textvariable=minutes).pack(fill='x')
        def save():
            n=int(minutes.get())
            if not 1<=n<=10080:raise ProtocolError('確認間隔は1～10080分です')
            self.store.change(lambda s:s.__setitem__('update_settings',{'automatic':automatic.get(),'minutes':n,'last_check':0}));d.destroy()
        ttk.Button(d,text='設定を保存',command=lambda:self.safe(save)).pack()
        info=tk.Text(d,height=8);info.pack(fill='both',expand=True)
        if self.update_release:
            old,m=self.update_release;info.insert('1.0',f'現在: {old} / 最新: {m["revision"]}\n'+m.get('notes',''))
        else:
            p=ROOT/foundation_update.VERSION;info.insert('1.0','現在: '+(p.read_text().strip() if p.exists() else '0')+' / 最新: 未確認')
        ttk.Button(d,text='最新版を確認',command=lambda:(self.check_updates(),d.destroy())).pack(side='left')
        ttk.Button(d,text='更新して再起動',command=lambda:self.safe(self.install_update)).pack(side='left')

    def install_update(self,automatic=False):
        if self.scheduler.jobs or self.busy:raise ProtocolError('実行中は更新できません')
        if not self.update_release:raise ProtocolError('先に最新版を確認してください')
        old,m=self.update_release
        if m['revision']<=old:messagebox.showinfo('更新','最新版です');return
        if not automatic and not messagebox.askyesno('更新して再起動',m.get('notes','')+'\nバックアップ・整合性検証後に更新して再起動します。'):return
        self.scheduler.updating=True
        self.save_draft()
        try:
            flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
            subprocess.Popen([sys.executable,str(ROOT/'foundation_update_helper.py'),'--manifest-hash',m['manifest_hash']],cwd=ROOT,**flags)
        except Exception:self.scheduler.updating=False;raise
        self.root.destroy()

    def close(self):
        if self.scheduler.jobs or self.busy:
            self.stop_all();messagebox.showinfo('停止中','停止を要求しました。通信終了後、もう一度閉じてください');return
        self.safe(self.save_draft);self.token=None;self.root.destroy()
