"""Unified candidate entry: foundation scheduler + isolated DeepSeek conversations + collaboration workspace."""
import asyncio
import os
import subprocess
import sys
import time
import json
import threading
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from dataclasses import asdict
from app.foundation_ui import FoundationApp,ROOT
from app.foundation_conversations import readable_details,readable_message
from app.github_project_write_tools import valid_github_token
from app.foundation_runtime import Budget,Control,Runtime
from app.foundation_projects import Workspace,LocalTools
from app.siwc_protocol import ProtocolError
from app.deepseek_provider import DeepSeekClient,DeepSeekError,DeepSeekProvider,MODELS,EFFORTS,normalize_key,request_body,answer_text,local_turn,github_turn
from app.collaboration_ledger import Ledger,ReviewArchive
from app.ai_collaboration import Participant,run_shared_review,stage_tools,LIVE_FIXTURE_TASK,LiveFixtureTools,live_fixture_result,run_job_batch
from app.siwc_desktop_core import live_turn
from app.gpt_collaboration_provider import GPTProvider
from app import integrated_update
from app.collaboration_chats import LabChats
from dev_siwc_live_probe import WindowsVault

def chat_provider(chat):
    # Legacy GPT conversations have no provider attribute. Unknown providers
    # must never silently route to GPT.
    value=chat.get("settings",{}).get("provider","GPT")
    return ("共同" if value=="Joint" else value) if value in ("GPT","DeepSeek","Joint") else "未対応"

def visible_integrated_chats(book,query="",provider="すべて"):
    return {cid:c for cid,c in book.visible(query).items()
            if provider=="すべて" or chat_provider(c)==provider}

class IntegratedApp(FoundationApp):
    def __init__(self,root,vault,history_vault,original_vault=None):
        self.original_vault=original_vault or history_vault
        self.lab_open=False
        self.integrated_checking=False
        self.integrated_release=None
        self.integrated_result=None
        self.deepseek_key=None
        self.batch_window=None
        self.research_window=None
        self.ctl_window=None
        self.ctl_active=threading.Event()
        self.ctl_stop=threading.Event()
        super().__init__(root,vault,history_vault)
        root.title("Chappy Hub — 統合開発候補")
        self.keyvault=self._vault("deepseek-lab-key.dpapi")
        self.githubvault=self._vault("integrated-github.dpapi")
        self.tokenbutton.configure(text="GitHubトークン設定")
        ttk.Label(self.repoentry.master,text="リポジトリ：").pack(side="left",before=self.repoentry)
        ttk.Label(self.branchentry.master,text="ブランチ：").pack(side="left",before=self.branchentry)
        self.repo.trace_add("write",self.restore_github_token)
        self.restore_github_token()
        self.restore_github_target()
        self.usagevault=self._vault("collaboration-usage.dpapi")
        self.reviewvault=self._vault("collaboration-reviews.dpapi")
        self.chatvault=self._vault("collaboration-chats.dpapi")
        self.ledger=Ledger(self.usagevault)
        self.ledger_lock=threading.RLock()
        # Put provider-specific controls at the same location, not in separate toolbars.
        top=self.model.master
        self.model_anchor=top.pack_slaves()[top.pack_slaves().index(self.model)+1]
        self.dsmodel=ttk.Combobox(top,values=MODELS,state="readonly",width=20)
        self.dseffort=ttk.Combobox(top,values=EFFORTS,state="readonly",width=6)
        self.dsmodel.bind("<<ComboboxSelected>>",self.save_model)
        self.dseffort.bind("<<ComboboxSelected>>",self.save_model)
        left=self.sessions.master
        self.provider_filter=ttk.Combobox(left,values=("すべて","GPT","DeepSeek","共同"),state="readonly",width=14)
        self.provider_filter.set("すべて")
        self.provider_filter.pack(fill="x",before=self.search_entry,pady=(0,4))
        self.provider_filter.bind("<<ComboboxSelected>>",lambda _:self.safe(self.reload_sessions))
        self.new.configure(text="＋ GPT会話",command=lambda:self.safe(self.new_session))
        self.new_ds=ttk.Button(left,text="＋ DeepSeek会話",command=lambda:self.safe(self.new_deepseek))
        self.new_ds.pack(fill="x",after=self.new,pady=(0,4))
        self.new_joint=ttk.Button(left,text="＋ AI共同対話",command=lambda:self.safe(self.new_joint_session))
        self.new_joint.pack(fill="x",after=self.new_ds,pady=(0,4))
        self.controls.extend([self.new_ds,self.new_joint])
        bar=ttk.Frame(root,padding=(8,3));bar.pack(fill="x",before=left.master)
        self.provider_label=tk.StringVar(value="会話：未選択")
        ttk.Label(bar,textvariable=self.provider_label,width=22).pack(side="left",padx=3)
        ttk.Button(bar,text="DeepSeek接続設定",command=self.deepseek_settings).pack(side="left",padx=3)
        ttk.Button(bar,text="旧Lab・履歴",command=lambda:self.safe(self.open_lab)).pack(side="left",padx=3)
        ttk.Button(bar,text="利用量（分離表示）",command=lambda:self.safe(self.usage_window)).pack(side="left",padx=3)
        ttk.Button(bar,text="隔離Python・デバッグ",command=lambda:self.safe(self.sandbox_dialog)).pack(side="left",padx=3)
        ttk.Button(bar,text="共同開発の実機検証",command=lambda:self.safe(self.prepare_live_fixture)).pack(side="left",padx=3)
        ttk.Button(bar,text="GitHubジョブ列",command=lambda:self.safe(self.batch_dialog)).pack(side="left",padx=3)
        researchbar=ttk.Frame(root,padding=(8,2));researchbar.pack(fill="x",before=left.master)
        ttk.Button(researchbar,text="研究・開発の進捗",command=lambda:self.safe(self.research_dashboard_dialog)).pack(side="left")
        ttk.Button(researchbar,text="連続開発の実機受入",command=lambda:self.safe(self.prepare_development_acceptance)).pack(side="left",padx=4)
        ttk.Button(researchbar,text="隔離Python実機受入",command=lambda:self.safe(lambda:self.prepare_development_acceptance(docker_test=True))).pack(side="left",padx=4)
        self.capability_label=tk.StringVar(value="")
        ttk.Label(root,textvariable=self.capability_label,padding=(8,2)).pack(fill="x",before=left.master)
        self.restore_key()
        self.restore_model()
        self.update_launch_check_failed=False
        root.after_idle(self.record_launch_evidence)

    def restore_github_target(self):
        from app.foundation_interfaces import integrated_target_config
        cfg=self.store.read().get("integrated_github_target")
        if cfg is None:return
        try:
            target=integrated_target_config(cfg["repository"],cfg["branch"],cfg["base"])
            self.repo.set(target["repository"]);self.branch.set(target["branch"]);self.writebase.set(target["base"])
            # Target is a preference, never an authorization to send or write.
            self.enabled.set(False);self.write_enabled.set(False)
        except (ProtocolError,ValueError,TypeError,KeyError,AttributeError):
            self.status.set("保存済みGitHub対象を復元できませんでした")

    def save_github_target(self):
        from app.foundation_interfaces import integrated_target_config
        target=integrated_target_config(self.repo.get().strip(),self.branch.get().strip(),self.writebase.get().strip())
        self.store.change(lambda s:s.update(integrated_github_target=target))

    def record_launch_evidence(self):
        from app.foundation_interfaces import measure_update_launch
        try:
            receipt=measure_update_launch(self.store,ROOT,int(time.time()))
            if receipt:
                self.status.set("更新後のローカル照合："+("一致" if receipt["state"]=="MATCHED_AT_GUI_LAUNCH" else "要確認・自動再試行なし"))
        except Exception:
            self.update_launch_check_failed=True
            self.status.set("更新後の照合記録を確認できません。自動更新停止")

    def _vault(self,name):
        v=WindowsVault();v.path=self.vault.path.parent/name;return v

    def restore_github_token(self,*_):
        # Credentials are scoped to the exact user-selected repository.
        self.token=None
        repo=self.repo.get().strip()
        try:
            if self.githubvault.path.exists():
                state=self.githubvault.load()
                value=state.get("github_tokens",{}).get(repo)
                if valid_github_token(value):self.token=value
            self.tokenbutton.configure(text="GitHubトークン設定（入力済）" if self.token else "GitHubトークン設定")
        except (ProtocolError,ValueError,TypeError,AttributeError):
            self.tokenbutton.configure(text="GitHubトークン設定（復元失敗）")
            # Never replace a broken credential vault.
    def set_token(self):
        from app.github_mcp_bridge import GitHubReadBridge
        def configure():
            repo=self.repo.get().strip();parts=repo.split("/")
            if len(parts)!=2:raise ProtocolError("先にリポジトリを入力してください")
            GitHubReadBridge(*parts,"refs/heads/main")
            d=tk.Toplevel(self.root);d.title("GitHubトークン設定");d.geometry("680x240");d.transient(self.root);d.grab_set()
            ttk.Label(d,text="対象："+repo).pack(anchor="w",padx=8,pady=6)
            ttk.Label(d,text="トークンはAIに送信しません。保存する場合のみWindows DPAPIで暗号化します。").pack(anchor="w",padx=8)
            value=tk.StringVar();entry=ttk.Entry(d,textvariable=value,show="*");entry.pack(fill="x",padx=8,pady=8);entry.focus_set()
            ttk.Label(d,text="現在："+("入力済み" if self.token else "未入力")).pack(anchor="w",padx=8)
            def change(mode):
                if self.repo.get().strip()!=repo:raise ProtocolError("接続先が変更されました")
                token=value.get().strip() if mode!="forget" else None
                if mode!="forget" and not valid_github_token(token):raise ProtocolError("トークンの形式が不正です")
                state=self.githubvault.load()
                tokens=state.setdefault("github_tokens",{})
                if not isinstance(tokens,dict):raise ProtocolError("暗号化記録の形式が不正です")
                if mode=="remember":tokens[repo]=token
                else:tokens.pop(repo,None)
                self.githubvault.save(state)
                self.token=token;self.tokenbutton.configure(text="GitHubトークン設定（入力済）" if token else "GitHubトークン設定")
                value.set("");d.destroy()
            bar=ttk.Frame(d);bar.pack(fill="x",padx=8,pady=8)
            for label,mode in (("この起動中だけ使用","session"),("暗号化して保存","remember"),("保存済み・入力済みを削除","forget")):
                ttk.Button(bar,text=label,command=lambda m=mode:self.safe(lambda:change(m))).pack(side="left",padx=3)
            ttk.Button(bar,text="キャンセル",command=d.destroy).pack(side="right")
        self.safe(configure)

    def restore_key(self):
        try:
            if self.keyvault.path.exists():
                value=self.keyvault.load().get("deepseek_key")
                self.deepseek_key=normalize_key(value) if value else None
        except (ProtocolError,DeepSeekError):
            self.deepseek_key=None;self.status.set("DeepSeekキー復元失敗。上書きしていません")

    def deepseek_settings(self):
        if self.busy or self.scheduler.jobs or self.lab_open:
            messagebox.showinfo("接続設定","実行終了後に設定してください");return
        d=tk.Toplevel(self.root);d.title("DeepSeek接続設定");d.geometry("660x180");d.transient(self.root);d.grab_set()
        ttk.Label(d,text="APIキー（マスク表示・DPAPI保存は任意）").pack(anchor="w",padx=12,pady=8)
        entry=ttk.Entry(d,show="*");entry.pack(fill="x",padx=12)
        if self.deepseek_key:entry.insert(0,self.deepseek_key)
        def paste():
            try:value=normalize_key(d.clipboard_get())
            except (tk.TclError,DeepSeekError):messagebox.showerror("入力","有効なキーをコピーしてください",parent=d);return
            entry.delete(0,"end");entry.insert(0,value)
        def apply(save):
            try:
                value=normalize_key(entry.get())
                if save:
                    if not messagebox.askyesno("保存","WindowsユーザーのDPAPIで暗号化保存しますか？",parent=d):return
                    s=self.keyvault.load();s["deepseek_key"]=value;self.keyvault.save(s)
                self.deepseek_key=value;d.destroy();self.status.set("DeepSeekキー設定済み")
            except (ProtocolError,DeepSeekError) as e:messagebox.showerror("設定",str(e),parent=d)
        row=ttk.Frame(d);row.pack(fill="x",padx=12,pady=8)
        ttk.Button(row,text="貼り付け",command=paste).pack(side="left")
        ttk.Button(row,text="今回のみ使用",command=lambda:apply(False)).pack(side="left",padx=4)
        ttk.Button(row,text="暗号化保存",command=lambda:apply(True)).pack(side="left",padx=4)

    def provider(self):
        if not self.book or not self.cid or self.cid not in self.book.chats:return None
        return chat_provider(self.book.chats[self.cid])

    def reload_sessions(self):
        if not self.book:return
        self.save_draft()
        chats=visible_integrated_chats(self.book,self.search.get(),self.provider_filter.get())
        self.sessions.configure(state="normal");self.sessions.delete(0,"end");self.ids=list(chats)
        for c in chats.values():
            label="["+chat_provider(c)+"] "
            if c.get("group"):label+=c["group"]+" / "
            self.sessions.insert("end",label+c["name"])
        selected=self.book.selected()
        self.cid=selected if selected in chats else next(iter(chats),None)
        if self.cid:
            self.book.select(self.cid)
            idx=self.ids.index(self.cid);self.sessions.selection_set(idx);self.sessions.see(idx)
        self.restore_model();self.restore_draft();self.render()

    def select_session(self,event=None):
        selection=self.sessions.curselection()
        if selection and self.ids[selection[0]]!=self.cid:
            super().select_session(event)

    def _create_conversation(self,provider):
        if self.busy or self.lab_open:raise ProtocolError("実行中です")
        if not self.book:raise ProtocolError("先にChatGPTの保存済みアカウントを復元・認証してください")
        label="共同" if provider=="Joint" else provider
        name=simpledialog.askstring(label+"会話","会話名",initialvalue=label+"会話",parent=self.root)
        if not name:return
        self.save_draft()
        if self.provider_filter.get() not in ("すべて",label):self.provider_filter.set(label)
        if self.search.get():self.search.set("")
        cid=self.book.create(name)
        settings={"provider":provider,"budget":asdict(Budget(turns=1,requests=12,early_done=False))}
        if provider=="DeepSeek":settings.update(model=MODELS[0],effort="none")
        elif provider=="Joint":
            settings.update(model=self.catalog[0]["slug"] if self.catalog else "",dsmodel=MODELS[0],effort="none",
                            budget=asdict(Budget(turns=3,requests=12,early_done=False)))
        elif self.catalog:settings["model"]=self.catalog[0]["slug"]
        self.book.update(cid,settings=settings)
        self.reload_sessions()

    def new_session(self):self._create_conversation("GPT")
    def new_deepseek(self):self._create_conversation("DeepSeek")
    def new_joint_session(self):self._create_conversation("Joint")

    def _sync_model_controls(self):
        p=self.provider()
        self.provider_label.set("会話："+(p or "未選択"))
        self.capability_label.set({
            "GPT":"GPT：プロジェクト・GitHub操作対応（個別承認）",
            "DeepSeek":"DeepSeek：ローカル・GitHub操作対応（推論none・個別承認）。",
            "共同":"GPT＋DeepSeek：共同対話・3工程の共同開発。各送信・操作を承認。",
            "未対応":"未対応のプロバイダです。送信できません。",
            None:"会話を選択するか、新規会話を作成してください。"
        }[p])
        for w in (self.model,self.dsmodel,self.dseffort):
            w.pack_forget()
        widgets=(self.model,) if p=="GPT" else (self.dsmodel,self.dseffort) if p=="DeepSeek" else (self.model,self.dsmodel,self.dseffort) if p=="共同" else ()
        for w in widgets:
            w.pack(side="left",padx=4,before=self.model_anchor)
            w.configure(state="disabled" if self.busy else "readonly")
        self.send.configure(state="normal" if not self.busy and p in ("GPT","DeepSeek","共同") else "disabled")

    def restore_model(self):
        if not hasattr(self,"dsmodel"):return super().restore_model()
        p=self.provider()
        if p:
            super().restore_model()
            settings=self.book.chats[self.cid].get("settings",{})
            if p=="DeepSeek":
                self.dsmodel.set(settings.get("model",MODELS[0]))
                self.dseffort.set(settings.get("effort","none"))
            elif p in ("GPT","共同") and self.catalog:
                idx=next((i for i,m in enumerate(self.catalog) if m["slug"]==settings.get("model")),0)
                self.model.current(idx)
            if p=="共同":
                self.dsmodel.set(settings.get("dsmodel",MODELS[0]))
                self.dseffort.set(settings.get("effort","none"))
        self._sync_model_controls()

    def save_model(self,event=None):
        p=self.provider()
        if not p or self.busy:return
        if p=="GPT":
            if event is None or event.widget is self.model:return super().save_model(event)
            return
        if p=="共同":
            settings=self.book.chats[self.cid].get("settings",{})
            if self.model.current()>=0:settings["model"]=self.catalog[self.model.current()]["slug"]
            settings.update(dsmodel=self.dsmodel.get(),effort=self.dseffort.get())
            self.book.update(self.cid,settings=settings);return
        if p!="DeepSeek" or (event is not None and event.widget not in (self.dsmodel,self.dseffort)):return
        settings=self.book.chats[self.cid].get("settings",{})
        settings.update(model=self.dsmodel.get(),effort=self.dseffort.get())
        self.book.update(self.cid,settings=settings)

    def poll(self):
        was_busy=self.busy
        super().poll()
        if was_busy!=self.busy:self._sync_model_controls()
        result=self.integrated_result
        if result is not None:
            self.integrated_result=None;self.integrated_checking=False
            if isinstance(result,tuple):
                self.integrated_release=result
                old,m=result
                self.status.set(f"統合版：現在 {old} / 最新 {m['revision']}")
                self.refresh_update_view()
                if (self.store.read().get("integrated_update_settings",{}).get("automatic") and
                    m["revision"]>old and self.update_idle()):
                    self.safe(lambda:self.install_update(automatic=True))
            else:
                self.status.set("統合版の更新確認に失敗。現在の版を利用できます")
                self.refresh_update_view()

    def start(self,fn):
        if self.lab_open:raise ProtocolError("共同対話を閉じてください")
        super().start(fn)
        self._sync_model_controls()

    def _send_prompt(self,run_id=None):
        if self.lab_open:raise ProtocolError("共同対話画面を閉じてください")
        p=self.provider()
        if p not in ("GPT","DeepSeek","共同"):raise ProtocolError("対応する会話を選択してください")
        if p=="共同":return self.send_joint(run_id)
        if p=="GPT":
            if run_id:
                r=self.store.read().get("runs",{}).get(run_id,{})
                if r.get("provider","GPT")!="GPT":raise ProtocolError("実行プロバイダが一致しません")
            return super()._send_prompt(run_id)
        if self.busy or self.current_run():raise ProtocolError("この会話は実行中です")
        if run_id:raise ProtocolError("この候補ではDeepSeek実行の再開は未対応です。履歴を確認し、新規実行してください")
        if not self.deepseek_key:raise ProtocolError("DeepSeek接続設定でAPIキーを設定してください")
        cid=self.cid;book=self.book;settings=book.chats[cid].get("settings",{})
        pid=settings.get("project","")
        project=self.store.read().get("projects",{}).get(pid)
        if pid and not project:raise ProtocolError("プロジェクトが見つかりません")
        local=None;root=None
        if project:
            if not project["permissions"].get("send_files"):raise ProtocolError("プロジェクトの外部送信権限を確認してください")
            root=project["root"];local=LocalTools(Workspace(root,self.store,pid),project["permissions"])
        github=None;write_base=None
        if self.write_enabled.get() and not self.enabled.get():
            raise ProtocolError("GitHub書き込みにはGitHub連携を有効にしてください")
        if self.enabled.get():
            parts=self.repo.get().strip().split("/")
            files=list((ROOT/".github-mcp-probe").rglob("github-mcp-server.exe"))
            if len(parts)!=2 or len(files)!=1 or not self.token:
                raise ProtocolError("GitHubリポジトリ・トークン・MCPを確認してください")
            branch=self.branch.get().strip()
            github=(str(files[0].resolve()),parts[0],parts[1],"refs/heads/"+branch,self.token)
            # Reuse the existing bridge validators before queuing any job.
            from app.github_mcp_bridge import GitHubReadBridge
            GitHubReadBridge(parts[0],parts[1],github[3])
            if self.write_enabled.get():
                from app.github_project_write_tools import ProjectWriteTools
                write_base=self.writebase.get().strip()
                ProjectWriteTools(parts[0],parts[1],branch,write_base)
                if self.scheduler.jobs:raise ProtocolError("GitHub書き込みは他タスク終了後に開始してください")
                if not root:root=str(ROOT/".github-write-resource")
        if any(getattr(r,"github_write",False) for r,_,_ in self.scheduler.jobs.values()):
            raise ProtocolError("GitHub書き込みタスクの終了を待ってください")
        prompt=self.prompt.get("1.0","end").strip()
        if not prompt:return
        self.save_model();settings=book.chats[cid].get("settings",{})
        model=settings["model"];effort=settings.get("effort","none")
        b=Budget(**settings.get("budget",{}));b.turns=int(self.count.get());b.early_done=bool(self.early_done.get());b.validate()
        if (local or github) and effort!="none":raise ProtocolError("ツール操作は現在、推論強度 none のみ対応です")
        if b.objective_path and not local:raise ProtocolError("ファイル完了条件にはプロジェクトが必要です")
        objective=None
        if b.objective_path:
            import hashlib
            local.workspace.path(b.objective_path)
            def objective():
                try:return hashlib.sha256(local.workspace.read(b.objective_path).encode()).hexdigest()==b.objective_sha256
                except (OSError,ProtocolError,UnicodeError):return False
        if not messagebox.askyesno("DeepSeek実行",f"有料API。最大{b.turns}ターン／{b.requests}リクエスト／{b.seconds}秒。\n出力上限：テキスト1024／プロジェクト4096トークン/回。ツール操作は1ターン最大3回。各送信とファイル・GitHub操作を確認します。トークン上限は進行中の要求分だけ超過する場合があります。"):return
        client=DeepSeekClient(self.deepseek_key);control=Control()
        runtime=Runtime(self.store,cid,pid,b,control,lambda k,v:self.events.put(("run" if k=="run" else k,v)))
        runtime.github_write=write_base is not None
        runtime.data.update(provider="DeepSeek",model=model,prompt=prompt);runtime.save()
        settings["budget"]=asdict(b);book.update(cid,settings=settings)
        def approve(name,args):
            event=threading.Event();answer=[]
            self.events.put(("approval",("DeepSeek / "+name,args,event,answer,control)))
            while not event.wait(.1):
                if control.stop.is_set():return False
            return bool(answer and answer[0]) and not control.stop.is_set()
        def execute(current,r):
            context=book.context(cid)
            if project and project.get("instructions"):
                context=[{"role":"system","content":project["instructions"]}]+context
            context=[{"role":"system" if m["role"]=="developer" else m["role"],"content":m["content"]} for m in context]
            if b.early_done:context.insert(0,{"role":"system","content":"作業が完了した場合は回答の末尾を [DONE] としてください。"})
            def send(body):
                r.check()
                if not approve("API送信（有料）",body):raise ProtocolError("送信を停止しました")
                r.before_request()
                rid=None
                try:
                    with self.ledger_lock:rid=self.ledger.begin("DeepSeek",model)
                    response=client._call("/responses",body,stopped=control.stop.is_set,
                        on_delta=lambda delta:self.events.put(("delta",(cid,delta))))
                    r.on_response(response)
                    with self.ledger_lock:self.ledger.record(rid,response)
                    return response
                finally:
                    if rid is not None:
                        with self.ledger_lock:self.ledger.finish_unknown(rid)
            def approve_local(name,args):
                r.check()
                allowed=approve(name,{"project":project["name"],"root":root,"operation":args})
                if allowed:r.check()
                return allowed
            def approve_remote(name,args):
                r.check()
                allowed=approve("GitHub / "+name,args)
                if allowed:r.check()
                return allowed
            try:
                if github:
                    return asyncio.run(github_turn(context,current,model,local,send,approve_local,
                        github,write_base,approve_github=approve_remote,on_tool=r.on_tool,stopped=control.stop.is_set))
                if local:
                    return local_turn(context,current,model,local,send,approve_local,
                        on_tool=r.on_tool,stopped=control.stop.is_set)
                return answer_text(send(request_body(context,current,model,effort,1024)))
            except (DeepSeekError,UnicodeError) as e:
                raise ProtocolError(str(e) if isinstance(e,DeepSeekError) else "UTF-8ファイルのみ対応しています") from None
        def commit(current,answer):
            book.commit(cid,current,answer);self.events.put(("history",cid))
        self.streams.pop(cid,None)
        self.scheduler.submit(runtime,lambda:runtime.run(prompt,execute,commit,objective),root)


    def research_dashboard_dialog(self):
        from app.foundation_interfaces import research_dashboard,parse_external_progress
        from tkinter import filedialog
        from pathlib import Path
        if self.research_window and self.research_window.winfo_exists():self.research_window.lift();return
        d=tk.Toplevel(self.root);self.research_window=d;d.title("研究・開発の進捗");d.geometry("1100x730")
        selection=tk.StringVar();project_ids=[];snapshot=[None];external=[None]
        bar=ttk.Frame(d,padding=8);bar.pack(fill="x")
        ttk.Label(bar,text="対象プロジェクト：").pack(side="left")
        chooser=ttk.Combobox(bar,textvariable=selection,state="readonly",width=42);chooser.pack(side="left",fill="x",expand=True)
        tabs=ttk.Notebook(d);tabs.pack(fill="both",expand=True,padx=8,pady=6)
        overview=ttk.Frame(tabs);tabs.add(overview,text="Hubの実行・成果")
        ext=ttk.Frame(tabs);tabs.add(ext,text="外部ソフト（未独立検証）")
        summary=ttk.Label(overview,text="",justify="left");summary.pack(anchor="w",padx=8,pady=6)
        def table(parent,columns,headers,widths):
            frame=ttk.Frame(parent);frame.pack(fill="both",expand=True)
            tree=ttk.Treeview(frame,columns=columns,show="headings",height=9,selectmode="browse")
            for col,header,width in zip(columns,headers,widths):
                tree.heading(col,text=header);tree.column(col,width=width,minwidth=50,stretch=True)
            y=ttk.Scrollbar(frame,orient="vertical",command=tree.yview);x=ttk.Scrollbar(frame,orient="horizontal",command=tree.xview)
            tree.configure(yscrollcommand=y.set,xscrollcommand=x.set)
            y.pack(side="right",fill="y");x.pack(side="bottom",fill="x");tree.pack(fill="both",expand=True)
            return tree
        runs=table(overview,("day","provider","plan","state","stage","jobs","requests"),
                   ("開始日","担当","指示ID","状態","工程数","測定PASS","API数"),(95,70,200,120,75,95,65))
        ttk.Label(overview,text="選択した実行の成果・測定記録（保存時点）").pack(anchor="w",pady=(6,0))
        detail=table(overview,("id","path","kind","status","hash"),("ジョブ","成果ファイル","判定方式","記録上の判定","記録SHA256"),(90,200,120,115,240))
        detail_info=ttk.Label(overview,text="",wraplength=1000,justify="left");detail_info.pack(anchor="w",pady=4)
        ttk.Label(ext,text="外部JSONは表示のみ。内容の正しさはHubで検証していません。自動実行・状態DBへの反映なし。").pack(anchor="w",padx=8,pady=8)
        ext_summary=ttk.Label(ext,text="未読み込み");ext_summary.pack(anchor="w",padx=8)
        ext_tree=table(ext,("id","label","state"),("項目ID","研究項目","外部報告状態"),(150,500,140))
        evidence=tk.Text(ext,height=6,wrap="word",state="disabled");evidence.pack(fill="x",padx=8,pady=6)
        labels={"queued":"待機","running":"実行中","paused":"一時停止","completed":"実行終了","stopped":"停止",
                "interrupted":"中断","needs_review":"要確認","budget_reached":"予算到達","unknown":"不明",
                "pending":"未着手","failed":"失敗報告","blocked":"保留"}
        def clear_tree(tree):
            for item in tree.get_children():tree.delete(item)
        def show_detail(_=None):
            clear_tree(detail);detail_info.configure(text="")
            if not snapshot[0] or not runs.selection():return
            row=next((x for x in snapshot[0]["runs"] if x["id"]==runs.selection()[0]),None)
            if row is None:return
            for job in row["jobs"]:
                detail.insert("","end",values=(job["id"],job["path"],job["kind"],job["status"],job["recorded_sha256"] or "—"))
            detail_info.configure(text="実行ID："+row["id"]+" / 保存状態："+row["phase"]+" / GitHub報告："+row["report_status"]+
                (" / エラー："+row["error"] if row["error"] else ""))
        def refresh():
            state=self.store.read()
            old=project_ids[chooser.current()] if 0<=chooser.current()<len(project_ids) else None
            project_ids[:]=list(state.get("projects",{}))
            if any(not r.get("project") for r in state.get("runs",{}).values()):project_ids.append("")
            for r in state.get("runs",{}).values():
                pid=r.get("project") or ""
                if pid not in project_ids:project_ids.append(pid)
            chooser.configure(values=[state.get("projects",{}).get(pid,{}).get("name","未割当" if not pid else "登録なし")+" / "+pid for pid in project_ids])
            if not project_ids:
                selection.set("");snapshot[0]=None;summary.configure(text="登録済みプロジェクト・実行履歴がありません");clear_tree(runs);clear_tree(detail);detail_info.configure(text="");return
            chooser.current(project_ids.index(old) if old in project_ids else 0)
            selected=chooser.current();pid=project_ids[selected]
            data=research_dashboard(state,pid);snapshot[0]=data;tot=data["totals"]
            summary.configure(text="実行 "+str(tot["runs"])+" 件 / 稼働中 "+str(tot["active"])+" / 要確認 "+str(tot["review"])+
                " / 実行終了 "+str(tot["completed_runs"])+"\n成果判定（履歴） PASS "+str(tot["passed"])+" / 未検証 "+str(tot["failed"])+
                " / 未測定 "+str(tot["unmeasured"])+" / 全 "+str(tot["jobs"])+
                "\nAPI "+str(tot["requests"])+" 回 / 入力 "+str(tot["input_tokens"])+" / 出力 "+str(tot["output_tokens"])+
                " トークン / 利用量不明 "+str(tot["usage_missing"])+" 件\n保存時点の結果。研究全体の完了率・現在のファイル状態ではありません。")
            previous=runs.selection();clear_tree(runs)
            for row in data["runs"]:
                jobs=row["jobs"];passed=sum(j["status"]=="PASS" for j in jobs)
                runs.insert("","end",iid=row["id"],values=(row["day"],row["provider"],row["plan_id"],labels.get(row["state"],row["state"]),
                    str(row["turns"])+"/"+str(row["turn_limit"]),str(passed)+"/"+str(len(jobs)) if jobs else "対象外",row["requests"]))
            if previous and runs.exists(previous[0]):runs.selection_set(previous[0])
            elif runs.get_children():runs.selection_set(runs.get_children()[0])
            show_detail()
        def show_external(_=None):
            evidence.configure(state="normal");evidence.delete("1.0","end")
            if external[0] and ext_tree.selection():
                row=next((x for x in external[0]["items"] if x["id"]==ext_tree.selection()[0]),None)
                if row:evidence.insert("1.0",row["evidence"] or "証拠説明なし")
            evidence.configure(state="disabled")
        def display_external(data):
            external[0]=data
            clear_tree(ext_tree)
            for row in data["items"]:ext_tree.insert("","end",iid=row["id"],values=(row["id"],row["label"],labels.get(row["state"],row["state"])))
            ext_summary.configure(text=data["source"]+" / "+data["project"]+" / revision "+data["revision"]+
                " / "+str(len(data["items"]))+"件（外部報告・未独立検証）")
            show_external();tabs.select(ext)
        ctl_messages=[];ctl_active=threading.Event()
        def show_report(data,title):
            report=tk.Toplevel(d);report.title(title);report.geometry("860x640")
            raw=json.dumps(data,ensure_ascii=False,indent=2)
            tabs_report=ttk.Notebook(report);tabs_report.pack(fill="both",expand=True)
            for name,body in (("読みやすい表示",readable_details(data)),("生JSON",raw)):
                frame=ttk.Frame(tabs_report);tabs_report.add(frame,text=name)
                scroll=ttk.Scrollbar(frame);scroll.pack(side="right",fill="y")
                area=tk.Text(frame,wrap="word",yscrollcommand=scroll.set);area.pack(fill="both",expand=True)
                scroll.configure(command=area.yview);area.insert("1.0",body);area.configure(state="disabled")
            def copy():
                self.root.clipboard_clear();self.root.clipboard_append(raw)
            ttk.Button(report,text="JSONコピー",command=copy).pack()
        def acceptance_reports():
            from app.foundation_interfaces import development_acceptance_overview
            with self.ledger_lock:rows=self.usagevault.load().get("requests",{})
            show_report(development_acceptance_overview(self.store.read(),rows),"連続開発受入・利用量照合")
        ttk.Button(overview,text="連続開発受入の保存証拠・利用量照合",command=lambda:self.safe(acceptance_reports)).pack(anchor="w",padx=8,pady=4)
        def saved_cycles():
            from app.foundation_interfaces import ctl_saved_cycle_reports
            show_report(ctl_saved_cycle_reports(self.store.read(),running=self.ctl_active.is_set()),"Hubの自律試験記録")
        def fetch_ctl(preflight=False,verified=False,startup=False):
            from app.github_project_write_tools import (fetch_trading_lab_progress,fetch_trading_lab_preflight,
                fetch_trading_lab_verified_history,fetch_trading_lab_startup_history)
            if ctl_active.is_set():return
            if self.repo.get().strip()!="mibesamiti-png/Chappy-Trading-Lab" or not self.enabled.get() or not self.token:
                raise ProtocolError("GitHub連携で Chappy-Trading-Lab を選択し、読取トークンを設定してください")
            token=self.token
            if not self.approve_dialog("CTL-001起動時報告の取得" if startup else "人工計算の期待値照合" if verified else "Trading Lab接続準備確認" if preflight else "Trading Labの人工試験履歴を読む",{"repository":"mibesamiti-png/Chappy-Trading-Lab","pull_request":47,
                "note":"認証・固定PR・キュー・リース・人工通信を読み取り確認。実行許可とは別。命令投稿・研究実行・AI送信なし。" if preflight else "固定PRのコメントを1回取得して表示。命令投稿・研究実行・AI送信なし。"}):return
            ctl_active.set();ext_summary.configure(text="Trading Lab 接続準備確認中" if preflight else "PR #47 読み取り中")
            def work():
                try:ctl_messages.append(("startup" if startup else "verified" if verified else "ok",
                    (fetch_trading_lab_startup_history if startup else fetch_trading_lab_verified_history if verified else fetch_trading_lab_preflight if preflight else fetch_trading_lab_progress)(token)))
                except Exception as e:ctl_messages.append(("error",str(e) if isinstance(e,ProtocolError) else "Trading Lab読取エラー"))
            threading.Thread(target=work,daemon=True).start()
        def poll_ctl():
            if not d.winfo_exists():return
            while ctl_messages:
                kind,data=ctl_messages.pop(0);ctl_active.clear()
                if kind=="ok":display_external(data)
                elif kind=="verified":
                    ext_summary.configure(text="人工応答の期待値一致 "+str(data["verified_replies"])+"/12（送信主体は未証明）")
                    show_report(data,"人工通信の期待値照合")
                elif kind=="startup":
                    ext_summary.configure(text="CTL-001：研究ロック中 / Runner起動時報告 "+str(len(data["reports"]))+" 件")
                    show_report(data,"CTL-001 起動時報告・残存阻害要因")
                else:ext_summary.configure(text=data+"（以前の表示は最新ではありません）")
            for button in (ctl_button,ctl_preflight_button,ctl_verified_button,ctl_startup_button):button.configure(state="disabled" if ctl_active.is_set() else "normal")
            d.after(150,poll_ctl)
        def load_external():
            filename=filedialog.askopenfilename(parent=d,filetypes=[("進捗JSON","*.json")])
            if not filename:return
            p=Path(filename)
            with p.open("rb") as stream:raw=stream.read(65537)
            if len(raw)>65536:raise ProtocolError("外部進捗は64KiB以下です")
            try:data=parse_external_progress(raw.decode("utf-8"))
            except UnicodeError:raise ProtocolError("外部進捗はUTF-8 JSONを指定してください") from None
            display_external(data)
        def copy_snapshot():
            if snapshot[0]:
                self.root.clipboard_clear();self.root.clipboard_append(json.dumps(snapshot[0],ensure_ascii=False,indent=2))
        ttk.Button(bar,text="更新",command=lambda:self.safe(refresh)).pack(side="left",padx=4)
        ttk.Button(bar,text="Hub進捗JSONコピー",command=copy_snapshot).pack(side="left")
        ttk.Button(ext,text="外部進捗JSONを開く",command=lambda:self.safe(load_external)).pack(anchor="w",padx=8,pady=4)
        ctl_button=ttk.Button(ext,text="Trading Lab人工試験履歴（PR #47）を取得",command=lambda:self.safe(fetch_ctl));ctl_button.pack(anchor="w",padx=8,pady=4)
        ctl_preflight_button=ttk.Button(ext,text="Trading Lab接続準備・停止条件を確認",command=lambda:self.safe(lambda:fetch_ctl(True)));ctl_preflight_button.pack(anchor="w",padx=8,pady=4)
        ctl_verified_button=ttk.Button(ext,text="人工試験結果を独立照合（読取専用）",command=lambda:self.safe(lambda:fetch_ctl(verified=True)));ctl_verified_button.pack(anchor="w",padx=8,pady=4)
        ctl_startup_button=ttk.Button(ext,text="CTL-001起動時報告・研究開始条件",command=lambda:self.safe(lambda:fetch_ctl(startup=True)));ctl_startup_button.pack(anchor="w",padx=8,pady=4)
        ttk.Button(ext,text="Hub自律試験の保存済み記録",command=lambda:self.safe(saved_cycles)).pack(anchor="w",padx=8,pady=4)
        ttk.Button(ext,text="Trading Lab人工試験を制御",command=lambda:self.safe(self.ctl_controller_dialog)).pack(anchor="w",padx=8,pady=4)
        chooser.bind("<<ComboboxSelected>>",lambda _:self.safe(refresh))
        runs.bind("<<TreeviewSelect>>",show_detail);ext_tree.bind("<<TreeviewSelect>>",show_external)
        refresh();poll_ctl()

    def ctl_controller_dialog(self):
        from tkinter import filedialog
        from app.github_project_write_tools import prepare_trading_lab_controller
        from app.foundation_interfaces import ctl_run_session,ctl_run_cycles,local_folder
        from uuid import uuid4
        if self.ctl_window and self.ctl_window.winfo_exists():self.ctl_window.lift();return
        if self.busy or self.scheduler.jobs or self.lab_open or self.ctl_active.is_set():raise ProtocolError("全タスク終了後に開いてください")
        if self.repo.get().strip()!="mibesamiti-png/Chappy-Trading-Lab" or not self.enabled.get() or not self.token:
            raise ProtocolError("GitHub連携で Chappy-Trading-Lab と認証トークンを設定してください")
        token=self.token
        d=tk.Toplevel(self.root);self.ctl_window=d;d.title("Trading Lab — 人工試験連続制御");d.geometry("850x640");d.transient(self.research_window or self.root);d.grab_set()
        folder=tk.StringVar(value=self.store.read().get("ctl_runner_folder",""))
        status=tk.StringVar(value="未準備")
        exclusive=tk.BooleanVar(value=False);session=[None];events=[]
        proposed_sessions=set()
        ttk.Label(d,text="人工試験専用 / 固定PR #47 / 単発4件・10分、自律最大8件・20分 / 市場・封印データ禁止").pack(anchor="w",padx=10,pady=8)
        ttk.Label(d,text="Trading LabのSTART_GUI.pywがあるフォルダ（自動待受ON、READY発行済み）").pack(anchor="w",padx=10)
        row=ttk.Frame(d);row.pack(fill="x",padx=10)
        entry=ttk.Entry(row,textvariable=folder);entry.pack(side="left",fill="x",expand=True)
        def browse():
            path=filedialog.askdirectory(parent=d,title="Trading Lab本体のフォルダ")
            if path:folder.set(path)
        browsebutton=ttk.Button(row,text="選択",command=browse);browsebutton.pack(side="left")
        check=ttk.Checkbutton(d,text="他のAI・ChatGPTからの命令投稿を停止し、このHubを唯一の制御主体にする",variable=exclusive);check.pack(anchor="w",padx=10,pady=6)
        ttk.Label(d,textvariable=status,wraplength=800).pack(anchor="w",padx=10)
        progress=ttk.Progressbar(d,maximum=4,mode="determinate");progress.pack(fill="x",padx=10,pady=5)
        log=tk.Text(d,wrap="word",state="disabled",font=("TkDefaultFont",11));log.pack(fill="both",expand=True,padx=10,pady=5)
        def append(body):
            log.configure(state="normal");log.insert("end",body+"\n\n");log.configure(state="disabled");log.see("end")
        def current():
            return self.enabled.get() and self.repo.get().strip()=="mibesamiti-png/Chappy-Trading-Lab" and self.token==token
        def invalidate(*_):
            if not self.ctl_active.is_set():session[0]=None;status.set("対象変更：準備し直してください")
        folder.trace_add("write",invalidate)
        def prepare():
            if self.ctl_active.is_set():return
            if not current():raise ProtocolError("接続先が変更されました")
            root=local_folder(folder.get().strip())
            if not self.approve_dialog("人工試験の準備（読み取りのみ）",{"repository":"mibesamiti-png/Chappy-Trading-Lab","pull_request":47,"runner_folder":str(root),"note":"現在の許可・READY・キュー・リースを読む。命令投稿なし。"}):return
            self.store.change(lambda s:s.update(ctl_runner_folder=str(root)))
            session[0]=None;self.ctl_stop.clear();self.ctl_active.set();status.set("準備確認中")
            def worker():
                try:events.append(("prepared",prepare_trading_lab_controller(token,root,live=True,stopped=self.ctl_stop.is_set)))
                except Exception as e:events.append(("error",str(e) if isinstance(e,(ValueError,ProtocolError)) else type(e).__name__))
            threading.Thread(target=worker,daemon=True).start()
        def propose():
            ctl=session[0]
            if not ctl or self.ctl_active.is_set() or not current():raise ProtocolError("先に接続・計画準備を実行してください")
            if ctl.record["session_id"] in proposed_sessions:raise ProtocolError("このセッションのAI提案は実行済みです。自動再試行しません")
            if not 0<=self.model.current()<len(self.catalog):raise ProtocolError("GPT認証・モデル取得が必要です")
            prompt=ctl.proposal_prompt();catalog=list(self.catalog);model=catalog[self.model.current()]["slug"]
            if any(r.get("ctl_proposal_session")==ctl.record["session_id"] for r in self.store.read().get("runs",{}).values()):
                raise ProtocolError("このセッションのAI提案記録があります。重複送信しません")
            if not self.approve_dialog("GPTに人工試験の次計画を提案させる",{"model":model,"input":prompt,
                "note":"GPTへ検証済み人工結果と固定操作仕様だけを1回送信。命令投稿なし、実行は別承認。共有API予算を使用。"}):return
            proposed_sessions.add(ctl.record["session_id"]);self.ctl_active.set();status.set("GPT計画生成中")
            control=Control()
            control.stop=self.ctl_stop
            budget=Budget(turns=1,requests=1,tools=1,seconds=180,tokens=16000,interval=0,early_done=False)
            # The text-only provider receives no tool definitions. Budget's
            # existing positive minimum does not enable a tool.
            try:
                runtime=Runtime(self.store,"ctl-proposal:"+uuid4().hex,"",budget,control)
                runtime.data.update(provider="GPT",ctl_proposal_session=ctl.record["session_id"],prompt=prompt);runtime.save()
            except Exception:self.ctl_active.clear();raise
            def worker():
                rid=None
                try:
                    def before():
                        nonlocal rid
                        runtime.before_request()
                        with self.ledger_lock:rid=self.ledger.begin("GPT",model)
                    def report(response):
                        nonlocal rid
                        runtime.on_response(response)
                        with self.ledger_lock:self.ledger.record(rid,response)
                        rid=None
                    provider=GPTProvider(self.vault,catalog,before_request=before,on_response=report)
                    output=[]
                    def execute(_,rt):
                        answer=asyncio.run(provider.complete([],prompt,model,stopped=self.ctl_stop.is_set,on_delta=lambda _:None))
                        if self.ctl_stop.is_set() or rt.data["usage_missing"]:raise ProtocolError("停止または利用量不明")
                        return answer
                    def commit(_,answer):
                        preview=ctl.apply_proposal(answer)
                        runtime.data["ctl_proposal"]=preview;output.append(preview)
                    runtime.run(prompt,execute,commit,objective=lambda:bool(output))
                    events.append(("proposed",output[0]))
                except Exception as e:
                    events.append(("error",str(e) if isinstance(e,(ProtocolError,ValueError)) else type(e).__name__))
                finally:
                    if rid is not None:
                        with self.ledger_lock:self.ledger.finish_unknown(rid)
            threading.Thread(target=worker,daemon=True).start()
        def start():
            ctl=session[0]
            if not ctl or self.ctl_active.is_set() or not exclusive.get() or not current():raise ProtocolError("計画準備・単一制御主体の確認が必要です")
            preview=ctl.preview()
            if not self.approve_dialog("固定人工4ジョブを一括承認",preview):return
            if not current() or not exclusive.get():raise ProtocolError("承認条件が変更されました")
            ctl.start(preview["plan"]["plan_sha256"],exclusive_confirmed=True)
            session[0]=None;self.ctl_active.set();status.set("連続実行中")
            def worker():
                try:events.append(("done",ctl_run_session(ctl,notify=lambda x:events.append(("tick",x)),wait=self.ctl_stop.wait,stopped=self.ctl_stop.is_set)))
                except Exception as e:events.append(("error",str(e) if isinstance(e,(ValueError,ProtocolError)) else type(e).__name__))
            threading.Thread(target=worker,daemon=True).start()
        def start_cycles():
            ctl=session[0]
            if not ctl or not ctl.prior_evidence or ctl.proposal is not None or self.ctl_active.is_set() or not current() or not exclusive.get():
                raise ProtocolError("新規READY・過去人工結果・単一制御主体の確認が必要です")
            if not 0<=self.model.current()<len(self.catalog):raise ProtocolError("GPT認証・モデル取得が必要です")
            model=self.catalog[self.model.current()]["slug"];catalog=list(self.catalog)
            count=min(2,4-ctl.batch)
            scope={"repository":"mibesamiti-png/Chappy-Trading-Lab","pull_request":47,"runner_folder":str(ctl.root),
                "model":model,"first_session":ctl.batch,"max_sessions":count,"max_commands":4*count,
                "max_ai_requests":count,"max_seconds":1200,"operations":ctl.record["operations"],
                "note":"各セッションの検証済み人工結果のみGPTに送信。固定操作の未実施4件を提案・検査して自動送信。新規READY・同じRunner許可・キューを毎回確認。未知操作・実市場・封印・任意コード禁止。失敗・取消・不確定通信で停止、再送なし。"}
            if not self.approve_dialog("限定自律人工試験を一括承認",scope):return
            if not current() or not exclusive.get():raise ProtocolError("承認条件が変更されました")
            from app.foundation_interfaces import CtlCycleHistory
            journal=CtlCycleHistory(self.store,uuid4().hex,scope,lambda:int(time.time()))
            self.ctl_active.set();session[0]=None;status.set("限定自律試験中");progress.configure(maximum=4*count,value=0)
            def worker():
                try:
                    def generate(target,prompt):
                        sid=target.record["session_id"]
                        if any(r.get("ctl_proposal_session")==sid for r in self.store.read().get("runs",{}).values()):
                            raise ProtocolError("このセッションのAI提案は記録済みです")
                        control=Control();control.stop=self.ctl_stop
                        rt=Runtime(self.store,"ctl-proposal:"+uuid4().hex,"",Budget(turns=1,requests=1,tools=1,
                            seconds=180,tokens=16000,interval=0,early_done=False),control)
                        rt.data.update(provider="GPT",ctl_proposal_session=sid,prompt=prompt,ctl_cycle_scope=scope);rt.save()
                        rid=None
                        def before():
                            nonlocal rid
                            target._local_gate();rt.before_request()
                            with self.ledger_lock:rid=self.ledger.begin("GPT",model)
                        def report(response):
                            nonlocal rid
                            rt.on_response(response)
                            with self.ledger_lock:self.ledger.record(rid,response)
                            rid=None
                        provider=GPTProvider(self.vault,catalog,before_request=before,on_response=report)
                        output=[]
                        def execute(_,runtime):
                            raw=asyncio.run(provider.complete([],prompt,model,stopped=self.ctl_stop.is_set,on_delta=lambda _:None))
                            if self.ctl_stop.is_set() or runtime.data["usage_missing"]:raise ProtocolError("停止または利用量不明")
                            return raw
                        def commit(_,raw):
                            from app.foundation_interfaces import ctl_validate_proposal
                            proposal,_=ctl_validate_proposal(raw,target.record,target.prior_evidence,target.now())
                            rt.data["ctl_proposal"]=proposal;output.append(raw)
                        try:
                            rt.run(prompt,execute,commit,objective=lambda:bool(output))
                            return output[0]
                        finally:
                            if rid is not None:
                                with self.ledger_lock:self.ledger.finish_unknown(rid)
                    def report_event(data):
                        journal.event(data)
                        events.append(("cycle_tick",data))
                    result=ctl_run_cycles(ctl,max_sessions=count,propose=generate,
                        prepare=lambda:prepare_trading_lab_controller(token,ctl.root,live=True,stopped=self.ctl_stop.is_set),
                        notify=report_event,wait=self.ctl_stop.wait,
                        stopped=self.ctl_stop.is_set,now=lambda:int(time.time()))
                    journal.finish(result)
                    self.store.change(lambda s:s.update(ctl_last_cycle=result))
                    events.append(("cycle_done",result))
                except Exception as e:
                    reason=str(e) if isinstance(e,(ProtocolError,ValueError)) else type(e).__name__
                    try:
                        if journal.data["state"]=="RUNNING":journal.fail(reason)
                    except Exception:reason+=" / 終了記録の保存失敗"
                    events.append(("error",reason))
            threading.Thread(target=worker,daemon=True).start()
        names={"AI_PLANNING":"GPT計画生成","PLAN_VALIDATED":"次計画の独立形式検証","WAIT_NEXT_READY":"次のREADY待ち",
               "SESSION_COMPLETE":"セッション全結果照合","POSTED":"命令送信・受領確認","WAIT_RESULT":"Runnerの結果待ち","WAIT_READY":"READY待ち","COMPLETE":"全4件の結果照合完了",
               "STOPPED":"停止","POST_UNCERTAIN":"送信結果不確定・再送禁止","CHECK_LIMIT":"確認上限で停止"}
        def poll():
            if not d.winfo_exists():return
            if self.ctl_active.is_set() and not current():self.ctl_stop.set()
            while events:
                kind,data=events.pop(0)
                if kind=="tick":
                    status.set(names.get(data["state"],data["state"]))
                    if data["state"]=="POSTED":append("命令 "+str(data["sent"])+"/4 送信・受領確認")
                    # Posted count is not result count; progress advances on verified completion only.
                elif kind=="cycle_tick":
                    status.set("セッション "+str(data["session"])+" / "+names.get(data["state"],data["state"]))
                    if data["state"]=="SESSION_COMPLETE":progress.configure(value=4*data["completed_sessions"])
                    if data["state"] in ("PLAN_VALIDATED","SESSION_COMPLETE","POSTED"):append(readable_details(data))
                elif kind=="cycle_done":
                    self.ctl_active.clear();status.set("自律試験終了："+names.get(data["state"],data["state"]));append(readable_details(data))
                elif kind=="prepared":
                    self.ctl_active.clear()
                    if self.ctl_stop.is_set() or not current():status.set("準備結果を破棄");continue
                    session[0]=data;append(readable_details(data.preview()));status.set("計画準備済み・一括承認待ち")
                elif kind=="proposed":
                    self.ctl_active.clear()
                    if self.ctl_stop.is_set() or not current():session[0]=None;status.set("提案結果を破棄");continue
                    append("AIの次計画（未承認）：\n"+readable_details(data));status.set("AI計画検証済み・一括承認待ち")
                elif kind=="done":
                    self.ctl_active.clear();status.set(names.get(data["state"],data["state"]))
                    if data["state"]=="COMPLETE":progress.configure(value=4)
                    append("終了："+readable_details(data))
                else:
                    self.ctl_active.clear();session[0]=None;status.set("停止・要確認");append(data)
            active=self.ctl_active.is_set()
            for w in (entry,browsebutton,check,preparebutton):w.configure(state="disabled" if active else "normal")
            startbutton.configure(state="normal" if session[0] and not active and exclusive.get() else "disabled")
            proposebutton.configure(state="normal" if session[0] and session[0].prior_evidence and session[0].record["session_id"] not in proposed_sessions and not active else "disabled")
            cyclebutton.configure(state="normal" if session[0] and session[0].prior_evidence and session[0].proposal is None and not active and exclusive.get() else "disabled")
            d.after(150,poll)
        def close():
            self.ctl_stop.set()
            if self.ctl_active.is_set():status.set("停止要求済み・通信終了待ち");return
            d.destroy()
        bar=ttk.Frame(d);bar.pack(fill="x",padx=10,pady=8)
        preparebutton=ttk.Button(bar,text="接続・計画準備",command=lambda:self.safe(prepare));preparebutton.pack(side="left")
        proposebutton=ttk.Button(bar,text="AIで次の計画を提案",command=lambda:self.safe(propose),state="disabled");proposebutton.pack(side="left")
        startbutton=ttk.Button(bar,text="一括承認して実行",command=lambda:self.safe(start),state="disabled");startbutton.pack(side="left")
        cyclebutton=ttk.Button(bar,text="限定自律（最大2サイクル）",command=lambda:self.safe(start_cycles),state="disabled");cyclebutton.pack(side="left")
        ttk.Button(bar,text="停止",command=self.ctl_stop.set).pack(side="left")
        ttk.Button(bar,text="閉じる",command=close).pack(side="right")
        d.protocol("WM_DELETE_WINDOW",close);poll()

    def prepare_development_acceptance(self,docker_test=False):
        from tkinter import filedialog
        from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET,DOCKER_ACCEPTANCE_TARGET,create_development_acceptance_project
        target=DOCKER_ACCEPTANCE_TARGET if docker_test else DEVELOPMENT_ACCEPTANCE_TARGET
        if self.busy or self.scheduler.jobs or self.lab_open or self.ctl_active.is_set() or (self.batch_window and self.batch_window.winfo_exists()):
            raise ProtocolError("全タスクとジョブ画面を終了してください")
        if not self.enabled.get() or self.repo.get().strip()!=DEVELOPMENT_ACCEPTANCE_TARGET["repository"] or not self.token or not self.catalog or not self.deepseek_key:
            raise ProtocolError("HubのGitHub読取認証・GPTモデル・DeepSeekキーが必要です")
        parent=filedialog.askdirectory(parent=self.root,title="専用人工試験フォルダの親フォルダ")
        if not parent:return
        if not self.approve_dialog("固定人工連続開発の準備",{"target":target,"note":"専用の空フォルダを登録し、固定GitHub指示書を取得。既存ファイル変更なし。AI実行は次の一括承認まで行わない。"}):return
        pid=create_development_acceptance_project(self.store,parent)
        self.batch_dialog(acceptance=pid,docker_test=docker_test)

    def batch_dialog(self,acceptance=None,docker_test=False):
        from app.github_project_write_tools import fetch_batch_plan,open_project_write_tools,ProjectWriteTools,fetch_development_acceptance_plan,fetch_docker_acceptance_plan
        from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET,DOCKER_ACCEPTANCE_TARGET,validate_docker_acceptance
        if docker_test and not acceptance:raise ProtocolError("専用人工フォルダが必要です")
        acceptance_target=DOCKER_ACCEPTANCE_TARGET if docker_test else DEVELOPMENT_ACCEPTANCE_TARGET
        from app.github_mcp_bridge import GitHubReadBridge
        from app.ai_collaboration import batch_history_status,batch_discovery_status,discovery_result_current
        if self.batch_window and self.batch_window.winfo_exists():self.batch_window.lift();return
        if self.busy or self.scheduler.jobs or self.lab_open:raise ProtocolError("全タスク終了後に開いてください")
        missing=[label for label,value in (("GitHub連携の有効チェック",self.enabled.get()),("GitHubトークン",self.token),
            ("GPTモデル取得",self.catalog),("DeepSeek APIキー",self.deepseek_key)) if not value]
        if missing:raise ProtocolError("不足している設定："+"、".join(missing))
        parts=self.repo.get().strip().split("/")
        if len(parts)!=2:raise ProtocolError("リポジトリを指定してください")
        owner,repo=parts;branch=DEVELOPMENT_ACCEPTANCE_TARGET["branch"] if acceptance else self.branch.get().strip();token=self.token
        if acceptance and owner+"/"+repo!=DEVELOPMENT_ACCEPTANCE_TARGET["repository"]:raise ProtocolError("受入試験の対象が違います")
        GitHubReadBridge(owner,repo,"refs/heads/"+branch)
        projects=self.store.read().get("projects",{})
        allowed={k:p for k,p in projects.items() if p["permissions"].get("send_files") and p["permissions"].get("write")}
        if acceptance:
            allowed={k:p for k,p in allowed.items() if k==acceptance and p.get("acceptance_fixture") is True}
        if not allowed:raise ProtocolError("外部送信・書込が許可された登録済みローカルプロジェクトが必要です")
        d=tk.Toplevel(self.root);self.batch_window=d;d.title("GitHub指示書・連続ジョブ");d.geometry("940x760");d.transient(self.root);d.grab_set()
        ttk.Label(d,text=owner+"/"+repo+" / "+branch).pack(anchor="w")
        ttk.Label(d,text="指示書JSONの相対パス").pack(anchor="w")
        path=tk.StringVar(value=acceptance_target["path"] if acceptance else "chappy-jobs.json");pathentry=ttk.Entry(d,textvariable=path);pathentry.pack(fill="x")
        pids=list(allowed);pidvar=ttk.Combobox(d,values=[allowed[k]["name"]+" / "+k for k in pids],state="readonly");pidvar.pack(fill="x");pidvar.current(0)
        modelbar=ttk.Frame(d);modelbar.pack(fill="x")
        gm=ttk.Combobox(modelbar,values=[m["display_name"] for m in self.catalog],state="readonly");gm.pack(side="left");gm.current(0)
        dm=ttk.Combobox(modelbar,values=MODELS,state="readonly");dm.pack(side="left");dm.current(0)
        scoped=tk.BooleanVar(value=False)
        scoped_check=ttk.Checkbutton(d,text="限定自動実行：指示書で指定したファイル操作とAPI送信を一括承認",variable=scoped);scoped_check.pack(anchor="w")
        if acceptance:
            scoped.set(True);scoped_check.configure(state="disabled");pathentry.configure(state="disabled");pidvar.configure(state="disabled")
        ttk.Label(d,text="v1は新規ハッシュ一致のみ。v2は明示パス・編集前SHA固定・独立測定。範囲外は停止。").pack(anchor="w")
        boundary=threading.Event();resume_data=[]
        from app.foundation_python import IsolatedPython,IsolationSession
        import shutil
        sandbox=self.store.read().get("sandbox_settings",{})
        docker=tk.StringVar(value=sandbox.get("docker",shutil.which("docker") or ""))
        image=tk.StringVar(value=sandbox.get("image",""))
        isolation=ttk.LabelFrame(d,text="Python実行判定を含む場合のみ（固定隔離検証を実行前に自動実施）")
        isolation.pack(fill="x")
        ttk.Entry(isolation,textvariable=docker).pack(fill="x")
        ttk.Entry(isolation,textvariable=image).pack(fill="x")
        publish=tk.BooleanVar(value=False)
        publish_check=ttk.Checkbutton(d,text="終了後にGitHubへ最小測定結果を報告（私有ログなし・別途承認）",variable=publish);publish_check.pack(anchor="w")
        if acceptance:publish_check.configure(state="disabled")
        tabs=ttk.Notebook(d);tabs.pack(fill="both",expand=True,pady=4)
        def pane(label,font):
            frame=ttk.Frame(tabs);tabs.add(frame,text=label)
            scroll=ttk.Scrollbar(frame);scroll.pack(side="right",fill="y")
            w=tk.Text(frame,wrap="word",font=font,yscrollcommand=scroll.set,state="disabled")
            w.pack(fill="both",expand=True);scroll.configure(command=w.yview);return w
        view=pane("指示書・測定結果",("TkDefaultFont",11))
        log=pane("AI会話・進捗",("TkDefaultFont",11))
        rawview=pane("生データ（JSON）",("Consolas",10))
        log.tag_configure("GPT",foreground="#185a9d",font=("TkDefaultFont",11,"bold"))
        log.tag_configure("DeepSeek",foreground="#6a3d9a",font=("TkDefaultFont",11,"bold"))
        log.tag_configure("system",foreground="#555555",font=("TkDefaultFont",10,"bold"))
        status=tk.StringVar(value="未取得");ttk.Label(d,textvariable=status).pack(anchor="w")
        progress=ttk.Progressbar(d,mode="determinate",maximum=1);progress.pack(fill="x",padx=4)
        loaded=[];messages=[];active=threading.Event();control=Control();shown=[{}];records=[]
        watcher={"enabled":False,"remaining":0,"due":0,"path":None,"project":None,"previous":None,
                 "repository":owner+"/"+repo,"branch":branch}
        loaded_project=[None]
        def connection_current():
            return (self.enabled.get() and self.repo.get().strip()==owner+"/"+repo and
                    (bool(acceptance) or self.branch.get().strip()==branch) and self.token==token)
        def watch_current():
            return discovery_result_current(watcher,path.get().strip(),selected_pid(),
                self.repo.get().strip(),self.branch.get().strip(),connection_current())
        def stop_all_batch():
            stop_watch("停止")
            control.stop.set()
        watch_status=tk.StringVar(value="追加指示の確認：OFF")
        ttk.Label(d,textvariable=watch_status).pack(anchor="w")
        def stop_watch(reason="OFF"):
            watcher["enabled"]=False
            watch_status.set("追加指示の確認："+reason)
        def selected_pid():
            idx=pidvar.current()
            if not 0<=idx<len(pids):raise ProtocolError("プロジェクトを選択してください")
            return pids[idx]
        def start_watch():
            if active.is_set() or self.scheduler.jobs or loaded:raise ProtocolError("実行終了後・未処理指示がない時に開始してください")
            if not connection_current():raise ProtocolError("接続設定が変わりました。画面を開き直してください")
            name=path.get().strip();pid=selected_pid()
            if not self.approve_dialog("追加指示の読取予約",{"repository":owner+"/"+repo,"branch":branch,"path":name,
                "project":allowed[pid]["root"],"interval_seconds":30,"max_checks":10,
                "note":"この画面を開いている間だけ固定パスを取得。新規指示を見つけたら停止。API実行・ファイル変更は行いません。"}):return
            watcher.update(enabled=True,remaining=10,due=time.monotonic(),path=name,project=pid,previous=None)
            watch_status.set("追加指示の確認：予約済み")
        def watch_tick():
            if not watcher["enabled"] or active.is_set() or self.scheduler.jobs or loaded:return
            if not watch_current():
                stop_watch("対象変更のため停止");return
            if watcher["remaining"]<=0:stop_watch("上限到達");return
            if time.monotonic()<watcher["due"]:return
            watcher["remaining"]-=1;name=watcher["path"];pid=watcher["project"];previous=watcher["previous"]
            active.set();watch_status.set("追加指示の取得中（残り "+str(watcher["remaining"])+" 回）")
            def work():
                try:
                    snap=fetch_batch_plan(token,owner,repo,branch,name)
                    check=batch_discovery_status(previous,snap,self.store.read().get("runs",{}),pid)
                    messages.append(("watch_result",(snap,check)))
                except Exception as e:messages.append(("watch_error",str(e) if isinstance(e,ProtocolError) else "追加指示取得エラー"))
            threading.Thread(target=work,daemon=True).start()
        def fill(w,content):
            w.configure(state="normal");w.delete("1.0","end");w.insert("1.0",content);w.configure(state="disabled")
        def show(data):
            shown[0]=data;fill(view,readable_details(data));update_raw()
        def update_raw():
            fill(rawview,json.dumps({"data":shown[0],"conversation":records},ensure_ascii=False,indent=2))
        def log_line(header,body,tag="system"):
            log.configure(state="normal");log.insert("end",header+"\n",tag)
            if body:log.insert("end",body+"\n")
            log.insert("end","\n");log.configure(state="disabled");log.see("end")
        def log_record(record):
            records.append(record)
            log_line(record["job"]+" / "+record["participant"]+" / "+record["role"],
                     readable_message(record["output"]),record["participant"])
            progress.configure(value=len(records));update_raw()
        def restore_history():
            stop_watch()
            runs=self.store.read().get("runs",{})
            saved=[(k,v) for k,v in runs.items() if v.get("provider")=="Batch"]
            if not saved:raise ProtocolError("保存済みジョブ履歴がありません")
            chooser=tk.Toplevel(d);chooser.title("保存済みジョブ履歴");chooser.geometry("720x300");chooser.transient(d);chooser.grab_set()
            listing=tk.Listbox(chooser);listing.pack(fill="both",expand=True)
            saved.reverse()
            for rid,run in saved:
                listing.insert("end",run.get("day","")+" / "+run.get("batch_plan",{}).get("id",rid)+" / "+run.get("state",""))
            def load():
                if not listing.curselection():return
                rid,run=saved[listing.curselection()[0]]
                records.clear();fill(log,"");progress.configure(maximum=max(1,run.get("budget",{}).get("turns",len(run.get("batch_records",[])))),value=0)
                for record in run.get("batch_records",[]):log_record(record)
                show(run.get("batch_summary") or {"run_id":rid,"state":run.get("state"),"results":run.get("batch_results",[])})
                stop_watch()
                loaded.clear();loaded_project[0]=None;resume_data.clear();status.set("保存済み履歴（読み取り専用）");tabs.select(1);chooser.destroy()
            def prepare_resume():
                from app.ai_collaboration import validate_batch_resume
                if not listing.curselection():return
                rid,run=saved[listing.curselection()[0]]
                snap=run.get("batch_snapshot",{});plan=snap.get("plan",{})
                if snap.get("repository")!=owner+"/"+repo or snap.get("branch")!=branch or run.get("project") not in pids:
                    raise ProtocolError("元のGitHub接続・プロジェクトを選択してください")
                project=allowed[run["project"]]
                if run.get("batch_root")!=project["root"]:raise ProtocolError("元のプロジェクトパスが異なります")
                validate_batch_resume(run,plan,Workspace(project["root"],self.store,run["project"]))
                models=run.get("batch_models",[])
                slugs=[m["slug"] for m in self.catalog]
                if len(models)!=2 or models[0] not in slugs or models[1] not in MODELS:raise ProtocolError("元のモデルが利用できません")
                gm.current(slugs.index(models[0]));dm.set(models[1]);pidvar.current(pids.index(run["project"]))
                stop_watch()
                scoped.set(True);publish.set(False);loaded[:]=[snap];loaded_project[0]=run["project"];resume_data[:]=[rid]
                show(snap);status.set("安全な境界から再開準備済み（新たな承認が必要）");tabs.select(0);chooser.destroy()
            ttk.Button(chooser,text="履歴を表示",command=load).pack(side="left")
            ttk.Button(chooser,text="v2の次ジョブから再開準備",command=lambda:self.safe(prepare_resume)).pack(side="left")
            try:d.wait_window(chooser)
            finally:
                if d.winfo_exists():d.grab_set()
        def poll():
            if not d.winfo_exists():return
            while messages:
                kind,data=messages.pop(0)
                if kind=="plan":
                    snap,pid,name=data;active.clear()
                    if control.stop.is_set() or not connection_current() or selected_pid()!=pid or path.get().strip()!=name:
                        status.set("取得結果を破棄：停止または対象変更");continue
                    data=snap;loaded_project[0]=pid
                    loaded[:]=[data];resume_data.clear();records.clear();fill(log,"");show(data);progress.configure(maximum=3*len(data["plan"]["jobs"]),value=0)
                    tabs.select(0);status.set("取得済み・指示を確認して開始");active.clear()
                elif kind=="watch_result":
                    snap,check=data;active.clear()
                    if not watcher["enabled"]:continue
                    if not watch_current():
                        stop_watch("取得中の対象変更：結果を破棄");continue
                    watcher["previous"]=snap
                    if check["status"]=="NEW":
                        stop_watch("新規指示を取得・承認待ち")
                        loaded[:]=[snap];loaded_project[0]=watcher["project"];resume_data.clear();records.clear();fill(log,"");show(snap)
                        progress.configure(maximum=3*len(snap["plan"]["jobs"]),value=0);tabs.select(0)
                        status.set("新規指示：確認して実行してください")
                    elif check["status"]=="ID_CONFLICT":
                        stop_watch("指示IDの内容変更を検出")
                        show({"snapshot":snap,"history_check":check});status.set("新しい指示IDが必要です")
                    elif watcher["remaining"]<=0:stop_watch("上限到達・新規なし")
                    else:
                        watcher["due"]=time.monotonic()+30
                        watch_status.set("追加指示の確認：既知の指示／残り "+str(watcher["remaining"])+" 回")
                elif kind=="watch_error":
                    active.clear()
                    if watcher["enabled"]:stop_watch("取得エラー");show({"error":data})
                elif kind=="progress":
                    status.set(data);log_line(data,"")
                elif kind=="record":
                    log_record(data)
                elif kind=="done":
                    show(data);log_line("実行終了",readable_details(data));status.set("終了："+data.get("state",data.get("status","")));active.clear()
                else:show({"error":data});status.set("停止");active.clear()
            fetchbutton.configure(state="disabled" if active.is_set() else "normal")
            startbutton.configure(state="normal" if loaded and not active.is_set() else "disabled")
            historybutton.configure(state="disabled" if active.is_set() else "normal")
            watchbutton.configure(state="disabled" if acceptance or active.is_set() or loaded or watcher["enabled"] else "normal")
            watch_tick()
            d.after(150,poll)
        def fetch_plan(preapproved=False):
            if active.is_set():return
            stop_watch()
            if not connection_current():raise ProtocolError("接続設定が変わりました。画面を開き直してください")
            name=path.get().strip();pid=selected_pid()
            if not preapproved and not self.approve_dialog("GitHub指示書取得",{"repository":owner+"/"+repo,"branch":branch,"path":name,"project":allowed[pid]["root"]}):return
            d.grab_set();loaded.clear();loaded_project[0]=None;control.stop.clear();active.set();status.set("固定コミット取得中")
            def work():
                try:messages.append(("plan",((fetch_docker_acceptance_plan(token) if docker_test else fetch_development_acceptance_plan(token) if acceptance else fetch_batch_plan(token,owner,repo,branch,name)),pid,name)))
                except Exception as e:messages.append(("error",str(e) if isinstance(e,ProtocolError) else "指示書取得エラー"))
            threading.Thread(target=work,daemon=True).start()
        def start_batch():
            if active.is_set() or self.scheduler.jobs or not loaded:raise ProtocolError("指示書を取得し、全タスクを終了してください")
            stop_watch()
            snap=loaded[0];plan=snap["plan"];pid=selected_pid()
            if acceptance:
                from app.ai_collaboration import validate_development_acceptance
                (validate_docker_acceptance if docker_test else validate_development_acceptance)(snap)
                if pid!=acceptance or not scoped.get() or publish.get():raise ProtocolError("受入試験の範囲変更")
            if not connection_current() or loaded_project[0]!=pid:
                raise ProtocolError("取得時と対象が異なります。指示書を取り直してください")
            project=self.store.read()["projects"][pid];perms=project["permissions"]
            if not perms.get("send_files") or not perms.get("write"):raise ProtocolError("プロジェクト権限が変更されました")
            workspace=Workspace(project["root"],self.store,pid)
            from app.ai_collaboration import (batch_objective,ScopedBatchTools,DevelopmentBatchTools,
                validate_development_inputs,validate_batch_resume,measure_development_objective)
            limited=bool(scoped.get());v2=plan["schema"]=="chappy-jobs-v2"
            resume_id=resume_data[0] if resume_data else None
            old=self.store.read().get("runs",{}).get(resume_id) if resume_id else None
            if v2 and not limited:raise ProtocolError("v2は明示的な限定自動実行の承認が必要です")
            gm_id=self.catalog[gm.current()]["slug"];dm_id=dm.get();catalog=list(self.catalog)
            start_index=0
            if not resume_id:
                history_check=batch_history_status(self.store.read().get("runs",{}),snap,pid)
                if history_check["status"]!="NEW":
                    show({"snapshot":snap,"history_check":history_check})
                    loaded.clear()
                    raise ProtocolError("同一指示は実行済みまたは記録済みです。履歴を確認してください。内容変更の場合は新しい指示IDが必要です。")
            if resume_id:
                if not old or old.get("batch_snapshot")!=snap or old.get("project")!=pid or old.get("batch_root")!=project["root"] or old.get("batch_models")!=[gm_id,dm_id]:
                    raise ProtocolError("再開時の範囲・モデルが異なります")
                start_index=validate_batch_resume(old,plan,workspace)
            targets=[]
            for job in plan["jobs"][start_index:]:
                target=workspace.path(job["objective_path"])
                if v2:validate_development_inputs(workspace,job)
                else:
                    if batch_objective(workspace,job):raise ProtocolError("開始時点で完了条件成立: "+job["id"])
                    if limited and (target.exists() or not target.parent.is_dir() or target in targets):
                        raise ProtocolError("限定モードには重複しない未作成の成果ファイルが必要です: "+job["id"])
                targets.append(target)
            runner=None;qualification=IsolationSession()
            if v2 and any(j["objective"]["kind"]=="python_stdout" for j in plan["jobs"][start_index:]):
                runner=IsolatedPython(docker.get(),image.get())
            report_config=None
            if publish.get():
                if not self.write_enabled.get():raise ProtocolError("GitHub報告には書込み権限を有効にしてください")
                files=list((ROOT/".github-mcp-probe").rglob("github-mcp-server.exe"))
                if len(files)!=1:raise ProtocolError("公式GitHub MCP実行ファイルが必要です")
                base=self.writebase.get().strip();ProjectWriteTools(owner,repo,branch,base)
                report_config=(str(files[0].resolve()),owner,repo,branch,base,token)
            if not self.approve_dialog("固定ジョブ列の実行",{"snapshot":snap,"project":project["root"],
                "acceptance_checkpoint":"1件完了後に試験用停止・保存状態を読み直して同一予算で再開（利用者の停止は尊重）" if acceptance and not docker_test and not resume_id else None,
                "models":[gm_id,dm_id],"max_requests":12*len(plan["jobs"]),"max_seconds":900,
                "report":bool(report_config),"limited_auto":limited,"resume_id":resume_id,"completed_jobs":start_index,
                "isolation":{"docker":runner.docker,"image":runner.image} if runner else None,"note":(
                    "v2：指定入力SHA・編集前SHA固定、成果ファイル1件/ジョブの新規作成または変更、固定モデルへの送信、指定された独立測定（Python実行判定は検証済みDocker内のみ）をこの実行限り一括承認。"
                    if v2 else "この実行限り、固定GPT・DeepSeekモデルへの課題・許可済み成果データ送信を一括承認。指定パスへのハッシュ一致の新規書込のみ。範囲外は停止。GitHub報告は別途承認。"
                    if limited else "各API送信・ファイル操作は個別承認。工程開始の重複確認なし。")
                    +" DeepSeekは有料。最初の不一致で停止。トークン上限は処理中要求分を超える場合があります。"}):return
            d.grab_set();control.stop.clear();boundary.clear();active.set();loaded.clear();resume_data.clear();records.clear();fill(log,"")
            progress.configure(maximum=3*len(plan["jobs"]),value=0);tabs.select(1)
            import uuid
            budget=Budget(turns=3*len(plan["jobs"]),requests=12*len(plan["jobs"]),tools=10*len(plan["jobs"]),
                          seconds=900,tokens=100000,interval=0,early_done=False)
            try:
                runtime=Runtime(self.store,old["conversation"] if old else "batch:"+uuid.uuid4().hex,pid,budget,control,lambda k,v:self.events.put((k,v)),run_id=resume_id)
            except Exception:active.clear();raise
            budget=runtime.budget
            runtime.github_write=bool(report_config);runtime.data.update(provider="Batch",batch_snapshot=snap,batch_limited_auto=limited,
                batch_root=project["root"],batch_models=[gm_id,dm_id]);runtime.save()
            if acceptance:
                try:runtime.data["development_acceptance_revision"]=int((ROOT/integrated_update.VERSION).read_text().strip())
                except (ValueError,OSError):runtime.data["development_acceptance_revision"]=None
                runtime.save()
            scoped_events=list(runtime.data.get("batch_operations",[]))
            if old:
                for rec in old.get("batch_records",[]):log_record(rec)
            def check_scope():
                runtime.check()
                p=self.store.read().get("projects",{}).get(pid,{})
                if p.get("root")!=project["root"] or not all(p.get("permissions",{}).get(k) for k in ("send_files","write")):
                    raise ProtocolError("プロジェクトの承認範囲が変更されました")
            def stage_approve(name,model,prompt):
                check_scope()
                messages.append(("progress",runtime.data["batch_job"]+" / "+name+" 実行中（工程 "+str(runtime.data["turns"]+1)+"/"+str(budget.turns)+"）"))
                return not control.stop.is_set()
            client=DeepSeekClient(self.deepseek_key)
            def approve(name,model,prompt):
                event=threading.Event();answer=[]
                self.events.put(("approval",(name,{"model":model,"details":prompt},event,answer,control)))
                while not event.wait(.1):
                    if control.stop.is_set():return False
                if not answer or not answer[0]:control.stop.set();return False
                return not control.stop.is_set()
            def participant(name,model):
                rid=None
                def before():
                    nonlocal rid
                    runtime.before_request()
                    with self.ledger_lock:rid=self.ledger.begin(name,model)
                    if acceptance:
                        runtime.data.setdefault("development_request_ids",[]).append(rid)
                        runtime.save()
                def report(response):
                    nonlocal rid
                    runtime.on_response(response)
                    with self.ledger_lock:self.ledger.record(rid,response)
                    rid=None
                def operation(action,args):
                    runtime.check()
                    return approve(name+" / "+action,model,json.dumps({"project":project["root"],"operation":args},ensure_ascii=False))
                def body(req):
                    if not limited:return operation("API送信",req)
                    check_scope()
                    if req.get("model")!=model:raise ProtocolError("承認済みモデルと異なります")
                    return not control.stop.is_set()
                def send(req):
                    if not body(req):raise ProtocolError("送信拒否")
                    before();response=client._call("/responses",req,stopped=control.stop.is_set);report(response);return response
                async def complete(history,prompt,model,**kwargs):
                    nonlocal rid
                    local=LocalTools(workspace,{"send_files":True,"write":runtime.data["batch_stage"]==1})
                    if v2:
                        job=next(j for j in plan["jobs"] if j["id"]==runtime.data["batch_job"])
                        local=DevelopmentBatchTools(local,job,runtime.data["batch_stage"],runtime.data.get("batch_results",[]),check_scope,scoped_events)
                    elif limited:
                        local=ScopedBatchTools(local,plan,runtime.data["batch_job"],runtime.data["batch_stage"],check_scope,scoped_events)
                    try:
                        if name=="GPT":
                            return await live_turn(self.vault,history,prompt,model,catalog,None,operation,control.stop.is_set,
                                None,local_tools=local,before_request=before,on_response=report,on_tool=runtime.on_tool,approve_request=body)
                        from app.deepseek_provider import tool_turn
                        return await tool_turn(history,prompt,model,local,send,operation,on_tool=runtime.on_tool,stopped=control.stop.is_set)
                    except DeepSeekError as e:raise ProtocolError(str(e)) from None
                    finally:
                        if rid is not None:
                            with self.ledger_lock:self.ledger.finish_unknown(rid)
                            rid=None
                return Participant(name,model,complete)
            async def publish_result(result):
                report_path="chappy-reports/"+plan["id"]+"-"+runtime.id+".json"
                from app.ai_collaboration import batch_public_measurement
                content=json.dumps(batch_public_measurement(snap,result),ensure_ascii=False,indent=2)
                async with open_project_write_tools(*report_config) as (bridge,invoke):
                    if await invoke("read_before",{"path":report_path}) is not None:raise ProtocolError("報告先が既に存在します")
                    call={"type":"function_call","namespace":"github","name":"write_project_file","status":"completed","call_id":"batch_report",
                          "arguments":json.dumps({"path":report_path,"content":content,"message":"Chappy Hub measured job report"})}
                    def approve_new(name,args):
                        if "sha" in args:raise ProtocolError("報告先が既に存在します。上書きしません")
                        return approve("GitHub報告 / "+name,"Chappy Hub",args)
                    out=await bridge.execute(call,invoke,approve_new)
                    receipt=json.loads(out["output"])
                    if receipt.get("verified") is not True or receipt.get("path")!=report_path:raise ProtocolError("報告の読戻しが不一致")
                    return receipt
            def measure(job):
                from app.ai_collaboration import observed_development_write
                digest=observed_development_write(workspace,job,scoped_events)
                if digest is None:
                    return {"kind":job["objective"]["kind"],"passed":False,"sha256":None,"code_executed":False,
                            "error":"実装工程の書込記録と実ファイルが一致しません"}
                def execute_python(source):
                    check_scope();runtime.on_tool()
                    return qualification.execute(runner,source,approve=lambda *_:not control.stop.is_set(),
                        stopped=control.stop.is_set,timeout=20)
                result=measure_development_objective(workspace,job,execute_python=execute_python if runner else None)
                result["observed_write"]=result.get("sha256")==digest
                result["passed"]=bool(result["passed"] and result["observed_write"])
                return result
            def record_stage(rec):
                runtime.data["batch_operations"]=list(scoped_events);runtime.save()
                messages.append(("record",rec))
            def work():
                nonlocal runtime
                try:
                    if runner:
                        messages.append(("progress","固定Docker隔離検証中（AIコードは未実行）"))
                        qualified=qualification.qualify(runner,stopped=control.stop.is_set)
                        runtime.data["batch_isolation_qualification"]=qualified
                        runtime.data["batch_isolation_host_os"]=os.name
                        runtime.save()
                    def run_part(resuming=False,checkpoint=None):
                        return run_job_batch(runtime,plan,workspace,[participant("GPT",gm_id),participant("DeepSeek",dm_id)],
                            approve=stage_approve,notify=record_stage,measure=measure if v2 else None,
                            stop_at_boundary=boundary.is_set if v2 else lambda:False,resume=resuming,test_checkpoint=checkpoint)
                    result=run_part(bool(resume_id),1 if acceptance and not docker_test and not resume_id else None)
                    if acceptance and not resume_id and not control.stop.is_set() and not boundary.is_set() and runtime.data.get("development_acceptance_checkpoint")=={"state":"REQUESTED","completed":1}:
                        from app.ai_collaboration import reload_development_acceptance_checkpoint
                        check_scope()
                        runtime=reload_development_acceptance_checkpoint(runtime,workspace)
                        messages.append(("progress","保存済みジョブ境界から同一予算で再開（完了済みジョブは繰返さない）"))
                        result=run_part(True)
                except Exception as e:
                    if runtime.data["state"]=="queued":runtime.state("needs_review")
                    result={"id":plan["id"],"run_id":runtime.id,"state":runtime.data["state"],
                            "results":runtime.data.get("batch_results",[]),"error":str(e) if isinstance(e,ProtocolError) else "ジョブ処理エラー"}
                result["limited_auto"]=limited;result["observed_operations"]=list(scoped_events)
                result["report_status"]="NOT_REQUESTED"
                if report_config:
                    if control.stop.is_set():result["report_status"]="STOPPED"
                    else:
                        try:result["report"]=asyncio.run(publish_result(result));result["report_status"]="VERIFIED"
                        except Exception:result["report_status"]="NOT_VERIFIED"
                if acceptance:
                    from app.ai_collaboration import development_acceptance_receipt,docker_acceptance_receipt
                    try:result["acceptance"]=(docker_acceptance_receipt if docker_test else development_acceptance_receipt)(snap,result,runtime.data,workspace,scoped_events)
                    except (ProtocolError,ValueError,OSError,KeyError):result["acceptance"]={"status":"NOT_VERIFIED","note":"受入証拠照合失敗"}
                    from app.ai_collaboration import development_usage_evidence
                    with self.ledger_lock:
                        result["acceptance"]["ledger"]=development_usage_evidence(runtime.data,self.usagevault.load().get("requests",{}),jobs=1 if docker_test else 2)
                    runtime.data["docker_acceptance" if docker_test else "development_acceptance"]=result["acceptance"]
                runtime.data["batch_summary"]=result;runtime.save();messages.append(("done",result))
            try:self.scheduler.submit(runtime,work,project["root"])
            except Exception:active.clear();raise
        def close():
            stop_watch()
            if active.is_set():control.stop.set();return
            d.destroy()
        def copy():
            self.root.clipboard_clear();self.root.clipboard_append(json.dumps(shown[0],ensure_ascii=False,indent=2))
        def copy_log():
            self.root.clipboard_clear();self.root.clipboard_append(log.get("1.0","end-1c"))
        bar=ttk.Frame(d);bar.pack(fill="x")
        fetchbutton=ttk.Button(bar,text="指示書取得",command=lambda:self.safe(fetch_plan));fetchbutton.pack(side="left")
        startbutton=ttk.Button(bar,text="承認して連続実行",state="disabled",command=lambda:self.safe(start_batch));startbutton.pack(side="left")
        ttk.Button(bar,text="停止",command=stop_all_batch).pack(side="left")
        ttk.Button(bar,text="次ジョブ前に停止(v2)",command=lambda:(boundary.set(),status.set("ジョブ境界で停止予約"))).pack(side="left")
        ttk.Button(bar,text="結果JSONコピー",command=copy).pack(side="left")
        ttk.Button(bar,text="会話コピー",command=copy_log).pack(side="left")
        historybutton=ttk.Button(bar,text="過去の実行",command=lambda:self.safe(restore_history));historybutton.pack(side="left")
        ttk.Button(bar,text="閉じる",command=close).pack(side="right")
        watchbar=ttk.Frame(d);watchbar.pack(fill="x",pady=3)
        watchbutton=ttk.Button(watchbar,text="追加指示を自動確認（最大10回）",command=lambda:self.safe(start_watch));watchbutton.pack(side="left")
        ttk.Button(watchbar,text="自動確認を停止",command=stop_watch).pack(side="left")
        ttk.Button(watchbar,text="取得済み指示を閉じる",command=lambda:(loaded.clear(),resume_data.clear(),status.set("未取得")) if not active.is_set() else None).pack(side="left")
        d.protocol("WM_DELETE_WINDOW",close);poll()
        if acceptance:fetch_plan(preapproved=True)

    def prepare_live_fixture(self):
        from pathlib import Path
        from tkinter import filedialog
        from tempfile import mkdtemp
        from uuid import uuid4
        from app.foundation_projects import register_project,validate_root
        if self.busy or self.scheduler.jobs or self.lab_open or not self.book:
            raise ProtocolError("認証確認・全タスク終了後に実機検証を準備してください")
        if not self.catalog or not self.deepseek_key:
            raise ProtocolError("GPTモデル取得とDeepSeekキー設定が必要です")
        if self.enabled.get() or self.write_enabled.get():
            raise ProtocolError("固定fixtureはローカル専用です。GitHub連携を無効にしてください")
        if not messagebox.askyesno("共同開発の実機検証",
            "選択した親フォルダに人工データ専用の新規フォルダと会話を作ります。既存ファイルは変更しません。\n"
            "準備だけではAPIを呼びません。送信ボタンからGPT→DeepSeek→GPTの実API試験を開始します。"
            "各送信・操作は承認が必要で、DeepSeekは有料です。準備しますか？"):return
        parent=filedialog.askdirectory(title="人工fixtureの新規フォルダを作る場所")
        if not parent:return
        parent=validate_root(parent)
        folder=Path(mkdtemp(prefix="chappy-live-fixture-",dir=parent))
        try:pid=register_project(self.store,folder,"人工実機検証")
        except Exception:
            folder.rmdir();raise
        marker="CHAPPY_FIXTURE_"+uuid4().hex
        (folder/"seed.txt").write_bytes(marker.encode("utf-8"))
        self.store.change(lambda s:s["projects"][pid].update(permissions={"send_files":True,"write":True}))
        self.save_draft()
        self.provider_filter.set("すべて")
        if self.search.get():self.search.set("")
        cid=self.book.create("共同開発・人工実機検証")
        settings={"provider":"Joint","model":self.catalog[0]["slug"],"dsmodel":MODELS[0],"effort":"none",
                  "project":pid,"joint_mode":"development","joint_first":"GPT",
                  "live_fixture":{"project":pid,"marker":marker},
                  "budget":asdict(Budget(turns=3,requests=12,seconds=300,tokens=30000,tools=3,interval=0,early_done=False))}
        self.book.update(cid,settings=settings);self.reload_sessions()
        self.prompt.delete("1.0","end");self.prompt.insert("1.0",LIVE_FIXTURE_TASK);self.save_draft()
        messagebox.showinfo("準備完了","専用会話を作成しました。送信ボタンで固定実機検証を開始できます。\n"
                            "元の会話・既存プロジェクト・GitHubは使用しません。")

    def joint_options(self,settings,budget):
        d=tk.Toplevel(self.root);d.title("AI共同対話の設定");d.geometry("660x380")
        d.transient(self.root);d.grab_set()
        values={}
        for key,label,options,default in [
            ("mode","対話形式（development＝共同開発）",("review","discussion","development"),settings.get("joint_mode","review")),
            ("first","最初のAI",("GPT","DeepSeek"),settings.get("joint_first","GPT"))]:
            ttk.Label(d,text=label).pack(anchor="w",padx=12)
            w=ttk.Combobox(d,values=options,state="readonly");w.set(default);w.pack(fill="x",padx=12,pady=3)
            values[key]=w
        for name in ("GPT","DeepSeek"):
            ttk.Label(d,text=name+" の担当（任意）").pack(anchor="w",padx=12)
            w=ttk.Entry(d);w.insert(0,settings.get("joint_roles",{}).get(name,""));w.pack(fill="x",padx=12,pady=3)
            values[name]=w
        ttk.Label(d,text=f"最大 {budget.turns} 回の回答／{budget.requests} リクエスト／{budget.seconds} 秒。\n"
                  "DeepSeekは有料API。各送信先と本文を個別確認します。\n"
                  "review/discussion：テキスト限定。development：3回答固定。\n"
                  "設計→実装→レビュー、実装のみ変更可能。過去の会話は自動共有しません。").pack(anchor="w",padx=12,pady=8)
        result=[]
        def ok():
            roles={n:values[n].get().strip() for n in ("GPT","DeepSeek")}
            if any(len(v)>500 for v in roles.values()):
                messagebox.showerror("設定","担当は500文字以内です",parent=d);return
            result.append((values["mode"].get(),values["first"].get(),roles));d.destroy()
        ttk.Button(d,text="開始",command=ok).pack(side="right",padx=12)
        ttk.Button(d,text="キャンセル",command=d.destroy).pack(side="right")
        self.root.wait_window(d)
        return result[0] if result else None

    def send_joint(self,run_id=None):
        if run_id:raise ProtocolError("共同対話の再開は未対応です。保存済み回答を確認して新規実行してください")
        if self.busy or self.current_run() or self.lab_open:raise ProtocolError("実行中です")
        if not self.deepseek_key or not self.catalog or self.model.current()<0:
            raise ProtocolError("GPTの認証・モデルとDeepSeekキーを確認してください")
        if any(getattr(r,"github_write",False) for r,_,_ in self.scheduler.jobs.values()):
            raise ProtocolError("GitHub書き込みタスクの終了を待ってください")
        cid=self.cid;book=self.book;task=self.prompt.get("1.0","end").strip()
        if not task:return
        if len(task)>12000:raise ProtocolError("共同対話の課題は12000文字以内です")
        self.save_model();settings=book.chats[cid].get("settings",{})
        if settings.get("instructions"):
            raise ProtocolError("共同対話では会話指示を自動共有しません。課題本文に明示してください")
        b=Budget(**settings.get("budget",{}));b.turns=int(self.count.get())
        if not 2<=b.turns<=10:raise ProtocolError("共同対話の合計回答数は2～10です")
        if b.end_text or b.objective_path:raise ProtocolError("共同対話は固定回答回数で終了します")
        b.early_done=False;b.validate()
        gm=settings["model"];dm=settings["dsmodel"];effort=settings["effort"]
        if dm not in MODELS or effort not in EFFORTS:raise ProtocolError("DeepSeekモデル設定が不正です")
        fixture=settings.get("live_fixture")
        if fixture:
            if (task!=LIVE_FIXTURE_TASK or b.turns!=3 or settings.get("project")!=fixture.get("project") or
                self.enabled.get() or self.write_enabled.get() or effort!="none"):
                raise ProtocolError("固定実機検証の課題・範囲を変更できません。新しい通常会話を作成してください")
            if not messagebox.askyesno("固定実機検証","GPT読取→DeepSeek書込み→GPT読取。各API送信・操作を承認します。開始しますか？"):return
            mode,first,roles="development","GPT",{}
        else:
            config=self.joint_options(settings,b)
            if config is None:return
            mode,first,roles=config
        workspace=None;permissions={};github=None;write_base=None;root=None;pid=""
        if mode=="development":
            if b.turns!=3 or effort!="none":raise ProtocolError("共同開発は回答数3・DeepSeek推論noneに設定してください")
            pid=settings.get("project","")
            if pid:
                project=self.store.read().get("projects",{}).get(pid)
                if not project or not project["permissions"].get("send_files"):
                    raise ProtocolError("登録済みプロジェクトと外部送信権限を確認してください")
                root=project["root"];workspace=Workspace(root,self.store,pid)
                permissions=dict(project["permissions"])
                if fixture:
                    marker=fixture["marker"]
                    if workspace.read("seed.txt")!=marker or workspace.path("result.txt").exists() or workspace.listing()!=["seed.txt"]:
                        raise ProtocolError("人工fixtureが初期状態ではありません。新しい実機検証を準備してください")
            if self.write_enabled.get() and not self.enabled.get():
                raise ProtocolError("GitHub連携を有効にしてください")
            if self.enabled.get():
                parts=self.repo.get().strip().split("/")
                files=list((ROOT/".github-mcp-probe").rglob("github-mcp-server.exe"))
                if len(parts)!=2 or len(files)!=1 or not self.token:
                    raise ProtocolError("GitHubリポジトリ・トークン・MCPを確認してください")
                branch=self.branch.get().strip()
                github=(str(files[0].resolve()),parts[0],parts[1],"refs/heads/"+branch,self.token)
                from app.github_mcp_bridge import GitHubReadBridge
                GitHubReadBridge(parts[0],parts[1],github[3])
                if self.write_enabled.get():
                    from app.github_project_write_tools import ProjectWriteTools
                    write_base=self.writebase.get().strip()
                    ProjectWriteTools(parts[0],parts[1],branch,write_base)
                    if not root:root=str(ROOT/".github-write-resource")
            if not workspace and not github:raise ProtocolError("共同開発にはプロジェクトまたはGitHub連携が必要です")
            if not permissions.get("write") and write_base is None:
                raise ProtocolError("共同開発の実装工程には書き込み権限が必要です")
            if write_base is not None and self.scheduler.jobs:
                raise ProtocolError("GitHub書き込みは他タスク終了後に開始してください")
            scope={"local_root":root if workspace else None,"local_permissions":permissions,
                   "github":list(github[1:4]) if github else None,"draft_pr_base":write_base}
            if not messagebox.askyesno("共同開発の範囲",json.dumps(scope,ensure_ascii=False,indent=2)
                +"\n実装担当のみ変更可能。各API送信と各操作は個別承認。開始しますか？"):return
        elif settings.get("project") or self.enabled.get() or self.write_enabled.get():
            raise ProtocolError("テキスト共同対話ではプロジェクト・GitHub連携を無効にしてください")
        catalog=list(self.catalog);client=DeepSeekClient(self.deepseek_key);control=Control()
        runtime=Runtime(self.store,cid,pid,b,control,lambda k,v:self.events.put((k,v)))
        runtime.github_write=write_base is not None
        fixture_events=[]
        if fixture:runtime.data["live_fixture"]=True
        if mode=="development":runtime.data["joint_scope"]=scope
        runtime.data.update(provider="Joint",prompt=task);runtime.save()
        settings.update(budget=asdict(b),joint_mode=mode,joint_first=first,joint_roles=roles)
        book.update(cid,settings=settings)
        def approve(name,model,prompt):
            event=threading.Event();result=[]
            self.events.put(("approval",(name+" / 共同対話送信",{"model":model,"input":prompt},event,result,control)))
            while not event.wait(.1):
                if control.stop.is_set():return False
            return bool(result and result[0]) and not control.stop.is_set()
        def participant(name,model):
            rid=None
            def before():
                nonlocal rid
                runtime.before_request()
                with self.ledger_lock:rid=self.ledger.begin(name,model)
            def report(response):
                nonlocal rid
                runtime.on_response(response)
                with self.ledger_lock:self.ledger.record(rid,response)
                rid=None
            def approve_operation(action,args):
                runtime.check()
                allowed=approve(name,model,json.dumps({"operation":action,"details":args,
                    "scope":scope if mode=="development" else None},ensure_ascii=False,indent=2))
                if allowed:runtime.check()
                return allowed
            def approve_body(body):
                return approve_operation("API送信",body)
            def send(body):
                if not approve_body(body):raise ProtocolError("API送信を停止しました")
                before()
                result=client._call("/responses",body,stopped=control.stop.is_set)
                report(result)
                return result
            provider=(GPTProvider(self.vault,catalog,before_request=before,on_response=report) if name=="GPT"
                      else DeepSeekProvider(client,effort=effort,max_output=2048,before_request=before,on_response=report))
            async def complete(history,prompt,model,**kwargs):
                nonlocal rid
                rid=None
                try:
                    if mode=="development":
                        local,base=stage_tools(runtime,workspace,permissions,write_base)
                        if fixture:local=LiveFixtureTools(local,runtime.data["turns"],marker,fixture_events)
                        if name=="GPT":
                            return await live_turn(self.vault,history,prompt,model,catalog,github,approve_operation,
                                control.stop.is_set,base,local_tools=local,before_request=before,
                                on_response=report,on_tool=runtime.on_tool,approve_request=approve_body)
                        from app.deepseek_provider import tool_turn
                        if github:
                            return await github_turn(history,prompt,model,local,send,approve_operation,
                                github,base,approve_github=approve_operation,on_tool=runtime.on_tool,stopped=control.stop.is_set)
                        return await tool_turn(history,prompt,model,local,send,approve_operation,
                                on_tool=runtime.on_tool,stopped=control.stop.is_set)
                    return await provider.complete(history,prompt,model,**kwargs)
                except DeepSeekError as e:raise ProtocolError(str(e)) from None
                finally:
                    if rid is not None:
                        with self.ledger_lock:self.ledger.finish_unknown(rid)
            return Participant(name,model,complete)
        agents=[participant("GPT",gm),participant("DeepSeek",dm)]
        if first=="DeepSeek":agents.reverse()
        def commit(record,index):
            label=f'{record["participant"]} / {record["role"]}'
            book.commit(cid,task if index==1 else "共同対話を継続",label+"\n"+record["output"])
            self.events.put(("history",cid))
        self.streams.pop(cid,None)
        def work():
            try:run_shared_review(runtime,task,agents,approve=approve,commit=commit,mode=mode,roles=roles)
            finally:
                if fixture:
                    evidence=live_fixture_result(runtime,workspace,marker,fixture_events)
                    runtime.data["live_fixture_result"]=evidence;runtime.save()
                    book.commit(cid,"実機検証の測定結果",json.dumps(evidence,ensure_ascii=False,indent=2))
                    self.events.put(("history",cid))
        self.scheduler.submit(runtime,work,root)
        self.early_done.set(False)

    def open_lab(self):
        if self.busy or self.scheduler.jobs or self.lab_open:raise ProtocolError("全タスク終了後に共同対話を開いてください")
        if any(isinstance(w,tk.Toplevel) and w.winfo_exists() for w in self.root.winfo_children()):
            raise ProtocolError("他の設定・実行状況ウィンドウを閉じてください")
        if not messagebox.askyesno("旧Lab","旧Labは既存履歴用です。旧方式の実行は共通予算に含まれません。開きますか？"):return
        from dev_ai_collaboration_lab import run
        self.save_draft();self.lab_open=True
        self.root.withdraw()
        try:run(self.vault,self.keyvault,self.ledger,ReviewArchive(self.reviewvault),LabChats(self.chatvault),self.original_vault,parent=self.root)
        finally:
            self.lab_open=False;self.restore_key();self.root.deiconify()

    def usage_window(self):
        d=tk.Toplevel(self.root);d.title("API利用量");d.geometry("900x540")
        text=tk.Text(d,wrap="word");text.pack(fill="both",expand=True)
        def refresh():
            state=self.store.read()
            with self.ledger_lock:rows=self.ledger.totals()
            data=["基盤エンジン：日別共有予算集計（GPT・DeepSeekを含む）",
                  json.dumps(state.get("usage_daily",{}),ensure_ascii=False,indent=2),
                  "\n詳細記録：旧Lab・統合共同対話・基盤DeepSeek（上段との重複あり、合算しない）"]
            for (date,name,model),t in sorted(rows.items()):
                data.append(f"{date} / {name} / {model} | 要求 {t['requests']} | 不明 {t['unknown']} | 入力 {t['input_tokens']} | 出力 {t['output_tokens']}")
                if name=="DeepSeek":data.append("概算USD %.8f～%.8f"%(t["cost_low"],t["cost_high"]))
            data.append("\nGPT週間上限の割合は取得できません。")
            text.configure(state="normal");text.delete("1.0","end");text.insert("1.0","\n".join(data));text.configure(state="disabled")
        ttk.Button(d,text="更新",command=lambda:self.safe(refresh)).pack();refresh()

    def close(self):
        if self.lab_open:return
        if self.ctl_active.is_set():
            self.ctl_stop.set()
            messagebox.showinfo("停止中","Trading Labの通信終了後に閉じてください",parent=self.root);return
        if not self.busy and not self.scheduler.jobs:
            try:self.save_github_target()
            except (ProtocolError,ValueError,TypeError,KeyError,OSError):pass
        return super().close()

    def sandbox_dialog(self):
        from pathlib import Path
        from tkinter import filedialog
        import shutil
        from app.foundation_python import (IsolatedPython,IsolationSession,run_debug_loop,debug_acceptance_receipt,
            DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK,FixedDebugApproval)
        if self.busy or self.scheduler.jobs or self.lab_open:raise ProtocolError("全タスク終了後に開いてください")
        d=tk.Toplevel(self.root);d.title("隔離Python・自動デバッグ候補");d.geometry("940x840")
        d.transient(self.root);d.grab_set()
        cfg=self.store.read().get("sandbox_settings",{})
        docker=tk.StringVar(value=cfg.get("docker",shutil.which("docker") or ""))
        image=tk.StringVar(value=cfg.get("image",""))
        settings_entries=[]
        for label,var in (("信頼済みDocker CLI（絶対パス）",docker),("信頼済みローカルLinux PythonイメージID（sha256:...）",image)):
            ttk.Label(d,text=label).pack(anchor="w");entry=ttk.Entry(d,textvariable=var);entry.pack(fill="x");settings_entries.append(entry)
        ttk.Label(d,text="単体Python・ネットなし・ホスト共有なし。Docker導入とイメージ準備は別途必要。").pack(anchor="w")
        source=tk.Text(d,height=12);source.pack(fill="both",expand=True);source.insert("1.0","print(sum([1,2,3]))")
        def load():
            path=filedialog.askopenfilename(parent=d,filetypes=[("Python","*.py")])
            if path:
                p=Path(path)
                if p.stat().st_size>IsolatedPython.MAX_SOURCE:raise ProtocolError("64KiB上限です")
                source.delete("1.0","end");source.insert("1.0",p.read_text(encoding="utf-8"))
        ttk.Button(d,text="Pythonファイルを読み込む",command=lambda:self.safe(load)).pack(anchor="w")
        debugbar=ttk.Frame(d);debugbar.pack(fill="x",pady=4)
        provider=tk.StringVar(value="GPT")
        ttk.Label(debugbar,text="修正担当").pack(side="left")
        ttk.Combobox(debugbar,textvariable=provider,values=("GPT","DeepSeek"),state="readonly",width=10).pack(side="left")
        ttk.Label(debugbar,text="最大実行回数").pack(side="left",padx=4)
        attempts=tk.StringVar(value="3")
        ttk.Spinbox(debugbar,from_=1,to=4,textvariable=attempts,width=4).pack(side="left")
        ttk.Label(d,text="期待する標準出力（改行も含めて完全一致）").pack(anchor="w")
        expected=tk.Text(d,height=2);expected.pack(fill="x");expected.insert("1.0","6\n")
        ttk.Label(d,text="修正の目的（任意）").pack(anchor="w")
        task=ttk.Entry(d);task.pack(fill="x")
        output=tk.Text(d,height=10,wrap="word");output.pack(fill="both",expand=True)
        active=threading.Event();stop=threading.Event();results=[]
        qualification=IsolationSession()
        approvals=[];debug_records=[];final_source=[]
        def set_active(value):
            for entry in settings_entries:entry.configure(state="disabled" if value else "normal")
            runbutton.configure(state="disabled" if value else "normal" if readiness() else "disabled")
            debugbutton.configure(state="disabled" if value else "normal" if readiness() else "disabled")
            acceptancebutton.configure(state="disabled" if value else "normal" if readiness() else "disabled")
            verifybutton.configure(state="disabled" if value else "normal")
        gate=tk.StringVar(value="未検証：固定隔離検証を実行してください")
        ttk.Label(d,textvariable=gate).pack(anchor="w")
        def readiness():
            try:return qualification.ready(IsolatedPython(docker.get(),image.get()))
            except (ValueError,OSError,ProtocolError):return False
        def invalidate(*_):
            qualification.invalidate();gate.set("設定変更：固定隔離検証が必要です")
            if not active.is_set():
                runbutton.configure(state="disabled");debugbutton.configure(state="disabled");acceptancebutton.configure(state="disabled")
        docker.trace_add("write",invalidate);image.trace_add("write",invalidate)
        def render():
            if not d.winfo_exists():return
            if approvals:
                name,detail,event,answer=approvals.pop(0)
                try:
                    answer.append(not stop.is_set() and self.approve_dialog(name,detail))
                finally:
                    event.set()
                    if d.winfo_exists():d.grab_set()
            if debug_records:
                record=debug_records.pop(0)
                output.delete("1.0","end");output.insert("1.0",readable_details(record))
            if results:
                result=results.pop(0);active.clear()
                if result.get("source") is not None:final_source[:]=[result["source"]]
                output.delete("1.0","end");output.insert("1.0",readable_details(result))
                ready=readiness()
                gate.set("固定検証合格（この画面・設定のみ）" if ready else "未合格：生成コードは実行不可")
                set_active(False)
            d.after(100,render)
        def verify():
            if active.is_set() or self.busy or self.scheduler.jobs:return
            runner=IsolatedPython(docker.get(),image.get())
            if not self.approve_dialog("固定隔離検証",{"docker":docker.get(),"image":image.get(),
                 "fixtures":["非root・読み取り専用・ネットなし","例外ログ","無限ループ停止"],
                 "note":"ユーザーコードは実行しません。Dockerの完全な安全性を保証しません。"}):return
            qualification.invalidate();stop.clear();active.set()
            set_active(True)
            gate.set("固定隔離検証中")
            def work():
                try:
                    result=qualification.qualify(runner,stopped=stop.is_set)
                    self.store.change(lambda s:s.__setitem__("sandbox_last_qualification",result))
                    results.append(result)
                except Exception as e:
                    qualification.invalidate()
                    results.append({"error":str(e) if isinstance(e,ProtocolError) else "隔離検証エラー"})
            threading.Thread(target=work,daemon=True).start()
        def run():
            if active.is_set() or self.busy or self.scheduler.jobs:return
            runner=IsolatedPython(docker.get(),image.get());code=source.get("1.0","end-1c")
            if not qualification.ready(runner):raise ProtocolError("固定隔離検証が未合格です")
            if not self.approve_dialog("隔離Python（候補・Docker信頼境界）",
                {"source":code,"image":image.get(),"docker":docker.get(),"timeout":20}):return
            self.store.change(lambda s:s.__setitem__("sandbox_settings",{"docker":docker.get(),"image":image.get()}))
            stop.clear();active.set();set_active(True)
            def work():
                try:
                    result=qualification.execute(runner,code,approve=lambda *_:True,stopped=stop.is_set)
                    self.store.change(lambda s:s.__setitem__("sandbox_last_result",result))
                    results.append(result)
                except Exception as e:results.append({"error":str(e) if isinstance(e,ProtocolError) else "隔離実行のローカル処理エラー"})
            threading.Thread(target=work,daemon=True).start()
        def debug(fixed=False):
            if active.is_set() or self.busy or self.scheduler.jobs:return
            runner=IsolatedPython(docker.get(),image.get())
            if not qualification.ready(runner):raise ProtocolError("固定隔離検証が未合格です")
            code=source.get("1.0","end-1c");want=expected.get("1.0","end-1c");goal=task.get()
            count=2 if fixed else int(attempts.get());name=provider.get()
            if fixed:code,want,goal=DEBUG_ACCEPTANCE_SOURCE,DEBUG_ACCEPTANCE_EXPECTED,DEBUG_ACCEPTANCE_TASK
            if not 1<=count<=4 or not code.strip() or len(code)>12000 or len(want)>4000 or len(goal)>2000:
                raise ProtocolError("コード12000文字、期待出力4000文字、目的2000文字、実行1～4回以内")
            if name=="GPT":
                if not self.catalog or self.model.current()<0:raise ProtocolError("GPTの認証・モデルを選択してください")
                model=self.catalog[self.model.current()]["slug"]
            elif name=="DeepSeek":
                if not self.deepseek_key:raise ProtocolError("DeepSeek APIキーを設定してください")
                model=self.dsmodel.get() if self.dsmodel.get() in MODELS else MODELS[0]
            else:raise ProtocolError("修正担当が不正です")
            if not self.approve_dialog("固定人工試験・一括承認" if fixed else "有限自動デバッグ",{"provider":name,"model":model,
                    "max_attempts":count,"max_repair_requests":count-1,"max_seconds":300,
                    "source":code,"expected_stdout":want,"task":goal,
                    "note":("この1回のみ固定人工コード2実行・修正API1回を一括承認。修正は単一print算術式に限定。DeepSeekは有料。停止可能。" if fixed else
                            "各AI送信・各隔離実行を確認します。DeepSeekは有料。元ファイルには書き込みません。")}):return
            d.grab_set()
            import uuid
            control=Control();stop.clear();control.stop=stop
            budget=Budget(turns=count,requests=count,tokens=30000,seconds=300,tools=count,interval=0,early_done=False)
            runtime=Runtime(self.store,"debug:"+uuid.uuid4().hex,"",budget,control,lambda k,v:self.events.put((k,v)))
            runtime.data.update(provider="Debug",debug_provider=name,model=model)
            if fixed:
                import os
                runtime.data.update(debug_acceptance_qualification=self.store.read().get("sandbox_last_qualification",{}),
                    debug_acceptance_host_os=os.name,debug_request_ids=[],fixed_debug_approved_actions=[])
            runtime.save()
            def approve(action,detail):
                event=threading.Event();answer=[]
                approvals.append((name+" / "+action,detail,event,answer))
                while not event.wait(.1):
                    if stop.is_set():return False
                return bool(answer and answer[0]) and not stop.is_set()
            rid=None
            def before():
                nonlocal rid
                # Runtime.check also guards local tools, so keep one slot for the final local execution.
                if fixed and runtime.data["requests"]!=0:raise ProtocolError("固定修正APIは1回までです")
                runtime.before_request()
                with self.ledger_lock:rid=self.ledger.begin(name,model)
                if fixed:runtime.data["debug_request_ids"].append(rid);runtime.save()
            def report(response):
                nonlocal rid
                runtime.on_response(response)
                with self.ledger_lock:self.ledger.record(rid,response)
                rid=None
            adapter=(GPTProvider(self.vault,list(self.catalog),before_request=before,on_response=report) if name=="GPT"
                else DeepSeekProvider(DeepSeekClient(self.deepseek_key),effort="none",max_output=4096,
                    before_request=before,on_response=report))
            def repair(prompt):
                nonlocal rid
                try:return asyncio.run(adapter.complete([],prompt,model,stopped=stop.is_set,on_delta=lambda _:None))
                except DeepSeekError as e:raise ProtocolError(str(e)) from None
                finally:
                    if rid is not None:
                        with self.ledger_lock:self.ledger.finish_unknown(rid)
                        rid=None
            fixed_approval=FixedDebugApproval(runtime,qualification,runner) if fixed else None
            def work():
                try:
                    result=run_debug_loop(runtime,qualification,runner,code,want,goal,repair,fixed_approval if fixed else approve,
                                          notify=lambda rec:debug_records.append(rec))
                    if fixed:
                        with self.ledger_lock:_,rows=self.ledger._rows()
                        receipt=debug_acceptance_receipt(runtime.data,rows)
                        runtime.data["debug_acceptance"]=receipt;runtime.save();result["acceptance"]=receipt
                    results.append(result)
                except Exception as e:
                    saved=runtime.data.get("debug_records",[])
                    results.append({"run_id":runtime.id,"state":runtime.data["state"],
                       "error":str(e) if isinstance(e,ProtocolError) else "自動デバッグエラー",
                       "records":saved,"source":saved[-1]["source"] if saved else code})
            final_source.clear();active.set();set_active(True);gate.set("自動デバッグ中")
            try:self.scheduler.submit(runtime,work)
            except Exception:
                active.clear();set_active(False);raise
        def copy():
            if active.is_set():return
            self.root.clipboard_clear();self.root.clipboard_append(output.get("1.0","end-1c"))
        def copy_source():
            if active.is_set() or not final_source:return
            self.root.clipboard_clear();self.root.clipboard_append(final_source[0])
        def close():
            if active.is_set():stop.set();return
            d.destroy()
        bar=ttk.Frame(d);bar.pack(fill="x")
        verifybutton=ttk.Button(bar,text="固定隔離検証",command=lambda:self.safe(verify));verifybutton.pack(side="left")
        runbutton=ttk.Button(bar,text="承認して隔離実行",state="disabled",command=lambda:self.safe(run));runbutton.pack(side="left")
        debugbutton=ttk.Button(bar,text="自動デバッグ",state="disabled",command=lambda:self.safe(debug));debugbutton.pack(side="left")
        acceptancebutton=ttk.Button(bar,text="固定修正受入",state="disabled",command=lambda:self.safe(lambda:debug(True)));acceptancebutton.pack(side="left")
        ttk.Button(bar,text="停止",command=stop.set).pack(side="left")
        ttk.Button(bar,text="ログをコピー",command=copy).pack(side="left")
        ttk.Button(bar,text="修正版をコピー",command=copy_source).pack(side="left")
        ttk.Button(bar,text="閉じる",command=close).pack(side="right")
        d.protocol("WM_DELETE_WINDOW",close);render()

    def update_idle(self):
        return (not self.busy and not self.scheduler.jobs and not self.lab_open and not self.ctl_active.is_set() and
                not self.scheduler.updating and not any(isinstance(w,tk.Toplevel) and w.winfo_exists()
                for w in self.root.winfo_children()))

    def auto_check(self):
        cfg=self.store.read().get("integrated_update_settings",{})
        interval=max(1,int(cfg.get("minutes",10)))*60
        if cfg.get("automatic",False) and not self.update_launch_check_failed and self.update_idle() and not self.integrated_checking:
            if self.integrated_release and self.integrated_release[1]["revision"]>self.integrated_release[0]:
                # Recheck if a previous confirmation is stale; helper also checks exact manifest hash.
                self.safe(lambda:self.install_update(automatic=True))
            elif time.time()-cfg.get("last_check",0)>=interval:
                self.check_updates()
        if not self.scheduler.updating:self.root.after(10000,self.auto_check)

    def check_updates(self):
        if self.integrated_checking or self.scheduler.updating:return
        self.integrated_checking=True
        self.integrated_release=None
        self.status.set("統合版の最新版を確認中…")
        self.store.change(lambda s:s.setdefault("integrated_update_settings",{}).__setitem__("last_check",time.time()))
        def work():
            try:self.integrated_result=integrated_update.check(ROOT)
            except Exception:self.integrated_result="error"
        threading.Thread(target=work,daemon=True).start()
        self.refresh_update_view()

    def refresh_update_view(self):
        view=getattr(self,"integrated_update_view",None)
        if not view or not view.winfo_exists():return
        if self.integrated_checking:label="確認中…"
        elif self.integrated_release:
            old,m=self.integrated_release
            label=f"現在：{old} / 最新：{m['revision']}\n"+m.get("notes","")
        else:
            p=ROOT/integrated_update.VERSION
            label="現在："+(p.read_text().strip() if p.is_file() else "未導入")+" / 最新：未確認"
        self.integrated_update_info.set(label)

    def updates_dialog(self):
        view=getattr(self,"integrated_update_view",None)
        if view and view.winfo_exists():view.lift();return
        d=tk.Toplevel(self.root);d.title("統合版専用の更新");d.geometry("660x370")
        self.integrated_update_view=d
        cfg=self.store.read().get("integrated_update_settings",{})
        automatic=tk.BooleanVar(value=cfg.get("automatic",False));minutes=tk.StringVar(value=str(cfg.get("minutes",10)))
        ttk.Label(d,text="統合版専用チャンネル（基盤版・公開版とは別）",padding=10).pack()
        ttk.Checkbutton(d,text="自動更新を有効化（全タスク終了後に再起動）",variable=automatic).pack(anchor="w",padx=12)
        ttk.Label(d,text="確認間隔（分）").pack(anchor="w",padx=12)
        ttk.Entry(d,textvariable=minutes).pack(fill="x",padx=12)
        def save():
            n=int(minutes.get())
            if not 1<=n<=10080:raise ProtocolError("確認間隔は1～10080分です")
            self.store.change(lambda s:s.__setitem__("integrated_update_settings",
                              {"automatic":automatic.get(),"minutes":n,"last_check":0}))
            d.destroy()
        ttk.Button(d,text="設定を保存",command=lambda:self.safe(save)).pack(anchor="w",padx=12,pady=6)
        self.integrated_update_info=tk.StringVar()
        ttk.Label(d,textvariable=self.integrated_update_info,wraplength=620,padding=12).pack(fill="both",expand=True)
        self.refresh_update_view()
        def show_evidence():
            report=tk.Toplevel(d);report.title("更新・再起動のローカル照合記録");report.geometry("760x520")
            area=tk.Text(report,wrap="word");area.pack(fill="both",expand=True)
            state=self.store.read()
            area.insert("1.0",readable_details({"receipts":state.get("integrated_update_receipts",[]),
                "pending":bool(state.get("integrated_update_intent")),
                "note":"未観測の更新を成功と扱わない。外部送信なし。"}));area.configure(state="disabled")
        ttk.Button(d,text="更新・再起動の照合記録",command=lambda:self.safe(show_evidence)).pack(anchor="w",padx=12)
        bar=ttk.Frame(d);bar.pack(fill="x",padx=12,pady=8)
        ttk.Button(bar,text="最新版を今すぐ確認",command=lambda:self.safe(self.check_updates)).pack(side="left")
        def install():
            if self.integrated_checking:raise ProtocolError("更新確認中です")
            d.destroy();self.install_update()
        ttk.Button(bar,text="更新して再起動",command=lambda:self.safe(install)).pack(side="left",padx=6)

    def install_update(self,automatic=False):
        if not self.update_idle():raise ProtocolError("全タスク終了・設定画面を閉じてから更新してください")
        if not self.integrated_release:raise ProtocolError("先に最新版を確認してください")
        old,m=self.integrated_release
        if m["revision"]<=old:
            if not automatic:messagebox.showinfo("更新","最新版です")
            return
        from app.foundation_interfaces import record_update_intent,update_retry_allowed
        if automatic and (self.update_launch_check_failed or not update_retry_allowed(self.store.read(),m)):
            self.integrated_release=None
            self.status.set("同じ更新の自動再試行を停止しました")
            return
        if not automatic and not messagebox.askyesno("統合版更新",m.get("notes","")+
               "\n固定コミット・SHA256検証・バックアップ後に更新して再起動します。"):return
        self.scheduler.updating=True
        try:
            self.save_draft()
            # Incomplete endpoint input should not prevent an unrelated
            # software update; retain the previous valid preference.
            try:self.save_github_target()
            except (ProtocolError,ValueError,TypeError,KeyError):pass
            record_update_intent(self.store,ROOT,old,m,automatic,int(time.time()))
            flags={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {}
            subprocess.Popen([sys.executable,str(ROOT/"integrated_update_helper.py"),
                             "--manifest-hash",m["manifest_hash"]],cwd=ROOT,**flags)
        except Exception:
            self.scheduler.updating=False
            self.update_launch_check_failed=True
            raise
        self.token=None;self.root.destroy()
