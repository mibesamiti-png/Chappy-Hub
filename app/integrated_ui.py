"""Unified candidate entry: foundation scheduler + isolated DeepSeek conversations + collaboration workspace."""
import asyncio
import json
import threading
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from dataclasses import asdict
from app.foundation_ui import FoundationApp
from app.foundation_runtime import Budget,Control,Runtime
from app.siwc_protocol import ProtocolError
from app.deepseek_provider import DeepSeekClient,DeepSeekError,DeepSeekProvider,MODELS,EFFORTS,normalize_key
from app.collaboration_ledger import Ledger,ReviewArchive
from app.collaboration_chats import LabChats
from dev_siwc_live_probe import WindowsVault

class IntegratedApp(FoundationApp):
    def __init__(self,root,vault,history_vault,original_vault=None):
        self.original_vault=original_vault or history_vault
        self.lab_open=False
        self.deepseek_key=None
        super().__init__(root,vault,history_vault)
        root.title("Chappy Hub — 統合開発候補")
        self.keyvault=self._vault("deepseek-lab-key.dpapi")
        self.usagevault=self._vault("collaboration-usage.dpapi")
        self.reviewvault=self._vault("collaboration-reviews.dpapi")
        self.chatvault=self._vault("collaboration-chats.dpapi")
        self.ledger=Ledger(self.usagevault)
        self.ledger_lock=threading.RLock()
        bar=ttk.Frame(root,padding=(8,3));bar.pack(fill="x")
        self.provider_label=tk.StringVar(value="会話：GPT")
        ttk.Label(bar,textvariable=self.provider_label).pack(side="left",padx=3)
        self.new_ds=ttk.Button(bar,text="＋ DeepSeek会話",command=lambda:self.safe(self.new_deepseek))
        self.new_ds.pack(side="left",padx=3)
        ttk.Button(bar,text="DeepSeek接続設定",command=self.deepseek_settings).pack(side="left",padx=3)
        ttk.Button(bar,text="AI共同対話",command=lambda:self.safe(self.open_lab)).pack(side="left",padx=3)
        ttk.Button(bar,text="利用量（分離表示）",command=lambda:self.safe(self.usage_window)).pack(side="left",padx=3)
        self.dsmodel=ttk.Combobox(bar,values=MODELS,state="readonly",width=20);self.dsmodel.set(MODELS[0]);self.dsmodel.pack(side="left",padx=3)
        self.dseffort=ttk.Combobox(bar,values=EFFORTS,state="readonly",width=6);self.dseffort.set("none");self.dseffort.pack(side="left")
        self.dsmodel.bind("<<ComboboxSelected>>",self.save_model)
        self.dseffort.bind("<<ComboboxSelected>>",self.save_model)
        self.controls.extend([self.new_ds])
        self.restore_key()

    def _vault(self,name):
        v=WindowsVault();v.path=self.vault.path.parent/name;return v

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
        if not self.book or not self.cid:return "GPT"
        return self.book.chats.get(self.cid,{}).get("settings",{}).get("provider","GPT")

    def new_deepseek(self):
        if self.busy or self.lab_open:raise ProtocolError("実行中です")
        if not self.book:raise ProtocolError("先にChatGPTの保存済みアカウントを復元・認証してください")
        name=simpledialog.askstring("DeepSeek会話","会話名",initialvalue="DeepSeek会話",parent=self.root)
        if not name:return
        self.save_draft()
        cid=self.book.create(name)
        self.book.update(cid,settings={"provider":"DeepSeek","model":MODELS[0],"effort":"none",
                         "budget":asdict(Budget(turns=1,requests=12,early_done=False))})
        self.reload_sessions()

    def restore_model(self):
        super().restore_model()
        if not hasattr(self,"dsmodel"):return
        p=self.provider();self.provider_label.set("会話："+p)
        if p=="DeepSeek":
            settings=self.book.chats[self.cid].get("settings",{})
            self.dsmodel.set(settings.get("model",MODELS[0]));self.dseffort.set(settings.get("effort","none"))
        self.model.configure(state="disabled" if p=="DeepSeek" else "readonly")

    def save_model(self,event=None):
        if self.provider()!="DeepSeek":
            if event is not None and event.widget in (self.dsmodel,self.dseffort):return
            return super().save_model(event)
        settings=self.book.chats[self.cid].get("settings",{})
        settings.update(model=self.dsmodel.get(),effort=self.dseffort.get())
        self.book.update(self.cid,settings=settings)

    def _send_prompt(self,run_id=None):
        if self.lab_open:raise ProtocolError("共同対話画面を閉じてください")
        if self.provider()!="DeepSeek":
            if run_id:
                r=self.store.read().get("runs",{}).get(run_id,{})
                if r.get("provider","GPT")!="GPT":raise ProtocolError("実行プロバイダが一致しません")
            return super()._send_prompt(run_id)
        if self.busy or self.current_run():raise ProtocolError("この会話は実行中です")
        if run_id:raise ProtocolError("この候補ではDeepSeek実行の再開は未対応です。履歴を確認し、新規実行してください")
        if not self.deepseek_key:raise ProtocolError("DeepSeek接続設定でAPIキーを設定してください")
        if self.enabled.get() or self.write_enabled.get():raise ProtocolError("DeepSeekのGitHub操作は未対応です。GitHub連携を無効にしてください")
        cid=self.cid;book=self.book;settings=book.chats[cid].get("settings",{})
        if settings.get("project"):raise ProtocolError("DeepSeekのプロジェクトツール連携は未対応です")
        prompt=self.prompt.get("1.0","end").strip()
        if not prompt:return
        self.save_model();settings=book.chats[cid].get("settings",{})
        model=settings["model"];effort=settings.get("effort","none")
        b=Budget(**settings.get("budget",{}));b.turns=int(self.count.get());b.early_done=bool(self.early_done.get());b.validate()
        if b.objective_path:raise ProtocolError("DeepSeekのファイル完了条件は未対応です")
        if not messagebox.askyesno("DeepSeek実行",f"有料API。最大{b.turns}ターン／{b.requests}リクエスト／{b.seconds}秒。\n出力上限1024/回。各送信内容を確認します。トークン上限は進行中の要求分だけ超過する場合があります。"):return
        client=DeepSeekClient(self.deepseek_key);control=Control()
        runtime=Runtime(self.store,cid,"",b,control,lambda k,v:self.events.put(("run" if k=="run" else k,v)))
        runtime.data.update(provider="DeepSeek",model=model,prompt=prompt);runtime.save()
        settings["budget"]=asdict(b);book.update(cid,settings=settings)
        def execute(current,r):
            context=book.context(cid)
            context=[{"role":"system" if m["role"]=="developer" else m["role"],"content":m["content"]} for m in context]
            if b.early_done:context.insert(0,{"role":"system","content":"作業が完了した場合は回答の末尾を [DONE] としてください。"})
            args={"model":model,"input":context+[{"role":"user","content":current}],"reasoning":effort}
            event=threading.Event();answer=[]
            self.events.put(("approval",("DeepSeekへの会話送信",args,event,answer,control)))
            while not event.wait(.1):
                if control.stop.is_set():raise ProtocolError("停止しました")
            if not answer or not answer[0] or control.stop.is_set():raise ProtocolError("送信を停止しました")
            rid=None
            def before():
                nonlocal rid
                r.before_request()
                with self.ledger_lock:rid=self.ledger.begin("DeepSeek",model)
            def reported(response):
                r.on_response(response)
                with self.ledger_lock:self.ledger.record(rid,response)
            provider=DeepSeekProvider(client,effort=effort,max_output=1024,before_request=before,on_response=reported)
            try:
                return asyncio.run(provider.complete(context,current,model,stopped=control.stop.is_set,
                    on_delta=lambda delta:self.events.put(("delta",(cid,delta)))))
            except DeepSeekError as e:raise ProtocolError(str(e)) from None
            finally:
                if rid is not None:
                    with self.ledger_lock:self.ledger.finish_unknown(rid)
        def commit(current,answer):
            book.commit(cid,current,answer);self.events.put(("history",cid))
        self.streams.pop(cid,None)
        self.scheduler.submit(runtime,lambda:runtime.run(prompt,execute,commit))

    def start(self,fn):
        if self.lab_open:raise ProtocolError("共同対話を閉じてください")
        return super().start(fn)

    def open_lab(self):
        if self.busy or self.scheduler.jobs or self.lab_open:raise ProtocolError("全タスク終了後に共同対話を開いてください")
        if any(isinstance(w,tk.Toplevel) and w.winfo_exists() for w in self.root.winfo_children()):
            raise ProtocolError("他の設定・実行状況ウィンドウを閉じてください")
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
                  "\n詳細記録：共同対話Labおよび基盤DeepSeek（上段との重複あり、合算しない）"]
            for (date,name,model),t in sorted(rows.items()):
                data.append(f"{date} / {name} / {model} | 要求 {t['requests']} | 不明 {t['unknown']} | 入力 {t['input_tokens']} | 出力 {t['output_tokens']}")
                if name=="DeepSeek":data.append("概算USD %.8f～%.8f"%(t["cost_low"],t["cost_high"]))
            data.append("\nGPT週間上限の割合は取得できません。")
            text.configure(state="normal");text.delete("1.0","end");text.insert("1.0","\n".join(data));text.configure(state="disabled")
        ttk.Button(d,text="更新",command=lambda:self.safe(refresh)).pack();refresh()

    def close(self):
        if self.lab_open:return
        return super().close()

    def auto_check(self):
        # Foundation dev2 manifests must not overwrite this candidate.
        return
    def check_updates(self):self.updates_dialog()
    def updates_dialog(self):
        messagebox.showinfo("統合候補の更新","統合候補は基盤版と別配布です。専用更新チャンネルが整うまで自動更新は無効です。")
    def install_update(self,automatic=False):raise ProtocolError("統合候補の自動更新は未対応")
