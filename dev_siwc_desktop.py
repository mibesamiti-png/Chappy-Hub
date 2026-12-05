"""Independent Windows SIWC desktop candidate. No legacy browser automation."""
import asyncio
from dataclasses import asdict
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
import msvcrt
from dev_siwc_live_probe import WindowsVault
from app.siwc_login import Session,receive_code,exchange,list_models
from app.siwc_protocol import ProtocolError
from app.siwc_desktop_core import account_key,ensure_session,ConversationBook,live_turn,run_sequence

class App:
    def __init__(self,root,vault,history_vault):
        self.root=root
        self.vault=vault
        self.history_vault=history_vault
        self.events=queue.Queue()
        self.stop=threading.Event()
        self.busy=False
        self.catalog=[]
        self.book=None
        self.cid=None
        self.token=None
        self.ids=[]
        root.title("Chappy Hub - Direct GPT Lab")
        root.geometry("1000x680")
        top=ttk.Frame(root,padding=8); top.pack(fill="x")
        self.login=ttk.Button(top,text="ChatGPTにログイン",command=self.sign_in); self.login.pack(side="left")
        self.connect=ttk.Button(top,text="認証確認・更新",command=self.load_account); self.connect.pack(side="left",padx=4)
        self.model=ttk.Combobox(top,state="readonly",width=25);self.model.pack(side="left",padx=4)
        self.status=tk.StringVar(value="保存済み会話を確認中…")
        ttk.Label(top,textvariable=self.status).pack(side="left",padx=8)
        body=ttk.Panedwindow(root,orient="horizontal");body.pack(fill="both",expand=True,padx=8)
        left=ttk.Frame(body);right=ttk.Frame(body);body.add(left,weight=1);body.add(right,weight=4)
        self.sessions=tk.Listbox(left,exportselection=False,width=25);self.sessions.pack(fill="both",expand=True)
        self.sessions.bind("<<ListboxSelect>>",self.select_session)
        self.new=ttk.Button(left,text="新しい会話",command=self.new_session);self.new.pack(fill="x",pady=4)
        self.transcript=tk.Text(right,wrap="word",state="disabled");self.transcript.pack(fill="both",expand=True)
        self.prompt=tk.Text(right,height=5,wrap="word");self.prompt.pack(fill="x",pady=4)
        bar=ttk.Frame(right);bar.pack(fill="x")
        self.send=ttk.Button(bar,text="送信・開始",command=self.send_prompt);self.send.pack(side="left")
        self.stopbutton=ttk.Button(bar,text="停止（実行中の通信後）",command=self.stop.set);self.stopbutton.pack(side="left",padx=4)
        ttk.Label(bar,text="自動継続：合計ターン数").pack(side="left",padx=6)
        self.count=ttk.Combobox(bar,state="readonly",values=("1","2","3"),width=3);self.count.set("1");self.count.pack(side="left")
        self.early_done=tk.BooleanVar(value=False)
        self.earlycheck=ttk.Checkbutton(right,text="AIの完了判定で早期停止",variable=self.early_done)
        self.earlycheck.pack(anchor="w",pady=(2,0))
        ttk.Label(right,text="1＝通常送信／2・3＝指定回数まで継続（エラー・手動停止を除く）").pack(anchor="w",pady=(2,0))
        cfg=ttk.LabelFrame(root,text="GitHub連携（書き込みは chappy-work/* のみ）",padding=8);cfg.pack(fill="x",padx=8,pady=8)
        self.repo=tk.StringVar(value="mibesamiti-png/Chappy-Hub")
        self.branch=tk.StringVar(value="recovered-update-channel")
        self.enabled=tk.BooleanVar(value=False)
        self.enable=ttk.Checkbutton(cfg,text="有効",variable=self.enabled);self.enable.pack(side="left")
        self.repoentry=ttk.Entry(cfg,textvariable=self.repo,width=32);self.repoentry.pack(side="left",padx=4)
        self.branchentry=ttk.Entry(cfg,textvariable=self.branch,width=28);self.branchentry.pack(side="left",padx=4)
        self.tokenbutton=ttk.Button(cfg,text="GitHubトークン（保存なし）",command=self.set_token);self.tokenbutton.pack(side="left",padx=4)
        self.write_enabled=tk.BooleanVar(value=False)
        self.writebase=tk.StringVar(value="main")
        writebar=ttk.Frame(root,padding=(8,0,8,8));writebar.pack(fill="x")
        self.writecheck=ttk.Checkbutton(writebar,text="作業ブランチの書き込み・Draft PRを許可",variable=self.write_enabled);self.writecheck.pack(side="left")
        ttk.Label(writebar,text="PRの送信先：").pack(side="left",padx=5)
        self.baseentry=ttk.Entry(writebar,textvariable=self.writebase,width=24);self.baseentry.pack(side="left")
        self.controls=[self.earlycheck,self.writecheck,self.baseentry,self.login,self.connect,self.new,self.send,self.enable,self.repoentry,self.branchentry,self.tokenbutton,self.sessions,self.prompt]
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(100,self.poll)
        root.after_idle(self.restore_local)

    def restore_local(self):
        # Local-only restore; do not refresh or infer until user chooses to connect.
        try:
            state=self.vault.load()
            if not state.get("session"):
                self.status.set("ChatGPTにログインしてください")
                return
            s=Session(**state["session"])
            self.book=ConversationBook(self.history_vault,account_key(s))
            self.reload_sessions()
            self.status.set(f"保存済み会話：{len(self.ids)}件（認証確認・更新で送信可能）")
        except Exception:
            self.status.set("保存済み会話を読み込めませんでした")
            messagebox.showerror("会話の復元","保存済みデータの読み込みに失敗しました。既存データは上書きしていません。")

    def close(self):
        if self.busy:
            self.stop.set()
            messagebox.showinfo("停止中","通信中です。終了後にもう一度閉じてください。")
            return
        self.token=None
        self.root.destroy()

    def start(self,fn):
        if self.busy:return
        self.busy=True;self.stop.clear()
        for w in self.controls:w.configure(state="disabled")
        self.model.configure(state="disabled");self.count.configure(state="disabled")
        def worker():
            try:fn()
            except ProtocolError as e:self.events.put(("error",str(e)))
            except Exception:self.events.put(("error","予期しないローカル処理・通信エラー"))
            finally:self.events.put(("idle",None))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=="error":self.status.set(self.status.get()+"／"+data);messagebox.showerror("停止・エラー",data)
                elif kind=="account":
                    session,self.catalog=data
                    self.book=ConversationBook(self.history_vault,account_key(session))
                    self.model["values"]=[m["display_name"] for m in self.catalog]
                    if self.catalog:
                        self.model.current(next((i for i,m in enumerate(self.catalog) if m["slug"]=="gpt-6.1-terra"),0))
                    self.reload_sessions()
                    self.status.set("認証済み・送信可能")
                elif kind=="approval":
                    name,args,event,answer=data
                    answer.append(not self.stop.is_set() and self.approve_dialog(name,args))
                    event.set()
                elif kind=="history":self.render();self.status.set(data)
                elif kind=="idle":
                    self.busy=False
                    for w in self.controls:w.configure(state="normal")
                    self.model.configure(state="readonly");self.count.configure(state="readonly")
                elif kind=="status":self.status.set(data)
        except queue.Empty:pass
        except ProtocolError as e:messagebox.showerror("会話の保存・復元",str(e))
        self.root.after(100,self.poll)

    def approve_dialog(self,name,args):
        import json
        if name not in ("WRITE FILE","CREATE DRAFT PR"):
            return messagebox.askyesno("GitHub読み取りの確認",name+"\n"+str(args)+"\n取得結果を選択中のGPTへ送信しますか？")
        dialog=tk.Toplevel(self.root);dialog.title({"WRITE FILE":"ファイル書き込みの確認","CREATE DRAFT PR":"Draft PR作成の確認"}[name]);dialog.geometry("760x550");dialog.transient(self.root);dialog.grab_set()
        ttk.Label(dialog,text="変更内容をすべて確認してから承認してください。").pack(pady=8)
        area=tk.Text(dialog,wrap="word");area.pack(fill="both",expand=True,padx=8)
        area.insert("1.0",json.dumps(args,ensure_ascii=False,indent=2));area.configure(state="disabled")
        result=[False]
        def accept():result[0]=True;dialog.destroy()
        bar=ttk.Frame(dialog);bar.pack(fill="x",pady=8)
        ttk.Button(bar,text="キャンセル",command=dialog.destroy).pack(side="right",padx=8)
        ttk.Button(bar,text="この操作を承認",command=accept).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW",dialog.destroy);self.root.wait_window(dialog)
        return result[0] and not self.stop.is_set()

    def sign_in(self):
        def work():
            state=self.vault.load()
            old=Session(**state["session"]) if state.get("session") else None
            pending,fields=receive_code(state["host_id"],old.client_id if old else "",cancelled=self.stop.is_set)
            s=exchange(pending,fields,expected_subject=old.subject if old else None)
            state["session"]=asdict(s);self.vault.save(state)
            self.events.put(("account",(s,list_models(s))))
        self.start(work)

    def load_account(self):
        def work():
            s=ensure_session(self.vault);self.events.put(("account",(s,list_models(s))))
        self.start(work)

    def reload_sessions(self):
        # Tk Listbox ignores mutations while disabled (e.g. account worker active).
        previous_state=str(self.sessions.cget("state"))
        self.sessions.configure(state="normal")
        try:
            self.sessions.delete(0,"end");self.ids=list(self.book.chats)
            for cid in self.ids:self.sessions.insert("end",self.book.chats[cid]["name"])
            self.cid=self.book.selected()
            if self.cid is not None:
                index=self.ids.index(self.cid)
                self.sessions.selection_set(index);self.sessions.see(index)
        finally:self.sessions.configure(state=previous_state)
        self.render()

    def select_session(self,event=None):
        if self.busy:return
        selection=self.sessions.curselection()
        if selection:
            try:
                cid=self.ids[selection[0]]
                self.book.select(cid);self.cid=cid;self.render()
            except ProtocolError as e:messagebox.showerror("会話の選択",str(e))

    def new_session(self):
        if not self.book:messagebox.showinfo("認証","先に認証確認・更新を押してください。");return
        name=simpledialog.askstring("新しい会話","会話名：",parent=self.root)
        if name:
            try:
                self.book.create(name);self.reload_sessions()
                self.status.set("新しい会話を保存しました")
            except ProtocolError as e:messagebox.showerror("会話",str(e))

    def render(self):
        self.transcript.configure(state="normal");self.transcript.delete("1.0","end")
        if self.book and self.cid:
            for msg in self.book.history(self.cid):
                self.transcript.insert("end",{"user":"あなた","assistant":"AI"}.get(msg["role"],msg["role"])+"\n"+msg["content"]+"\n\n")
        self.transcript.configure(state="disabled");self.transcript.see("end")

    def set_token(self):
        value=simpledialog.askstring("GitHubトークン","対象リポジトリのトークンを貼り付けてください。保存しません。",show="*",parent=self.root)
        if value is not None:self.token=value.strip() or None

    def send_prompt(self):
        if not self.book or not self.cid or self.model.current()<0:
            messagebox.showinfo("会話","認証確認・更新を押して、会話とモデルを選択してください。");return
        prompt=self.prompt.get("1.0","end").strip()
        if not prompt:return
        model=self.catalog[self.model.current()]["slug"]
        count=int(self.count.get())
        early_done=bool(self.early_done.get())
        github=None
        if self.enabled.get():
            parts=self.repo.get().strip().split("/")
            files=list(Path(".github-mcp-probe").rglob("github-mcp-server.exe"))
            if len(parts)!=2 or len(files)!=1 or not self.token:
                messagebox.showerror("GitHub","リポジトリ・トークン・MCP実行ファイルを確認してください。");return
            github=(str(files[0].resolve()),parts[0],parts[1],"refs/heads/"+self.branch.get().strip(),self.token)
        write_base=None
        if self.write_enabled.get():
            if not github or not self.branch.get().strip().startswith("chappy-work/"):
                messagebox.showerror("書き込みモード","GitHubを有効にし、既存の chappy-work/<name> ブランチを選んでください。");return
            write_base=self.writebase.get().strip()
            if not write_base:messagebox.showerror("書き込みモード","PRの送信先を指定してください。");return
        mode="AIの完了判定で早期停止" if early_done else "指定回数まで実行"
        if not messagebox.askyesno("実行確認",f"最大{count}ターン／GPTへの最大{count*(4 if github else 1)}リクエスト。\n"
                                    f"方式：{mode}。エラー・手動停止で終了。GitHub操作は個別に承認します。"):
            return
        cid=self.cid;book=self.book;catalog=list(self.catalog)
        def approve(name,args):
            event=threading.Event();answer=[]
            self.events.put(("approval",(name,args,event,answer)))
            while not event.wait(.1):
                if self.stop.is_set():return False
            return bool(answer and answer[0])
        def work():
            completed=0
            def execute(current):
                from app.foundation_store import Store
                return asyncio.run(live_turn(self.vault,book.history(cid),current,model,catalog,github,approve,self.stop.is_set,write_base,
                    write_store=Store(self.history_vault)))
            def save(current,answer):
                nonlocal completed
                book.commit(cid,current,answer)
                completed+=1
                self.events.put(("history",f"保存済み：{completed}/{count}ターン"))
            def progress(n,total):
                self.events.put(("status",f"実行中：{n}/{total}ターン"))
            try:
                n,reason=run_sequence(prompt,count,early_done,execute,save,self.stop.is_set,progress)
            except Exception:
                self.events.put(("status",f"中断：{completed}/{count}ターン保存済み"))
                raise
            labels={"limit":"指定回数に到達","done":"AIが完了を報告","stopped":"手動停止"}
            self.events.put(("status",f"終了：{n}/{count}ターン（{labels[reason]}）"))
        self.start(work)

def main():
    from hub_launch import exclusive
    from app.foundation_update import recover
    from app.foundation_ui import FoundationApp
    with exclusive(Path(__file__).resolve().parent):
        recover(Path(__file__).resolve().parent)
        return _main_foundation(FoundationApp)

def _main_foundation(app_type):
    vault=WindowsVault()
    # One desktop process owns the credential file. Close legacy probes first.
    vault.path.parent.mkdir(parents=True,exist_ok=True)
    with open(vault.path.parent/"desktop.lock","a+b") as lock:
        lock.seek(0,os.SEEK_END)
        if lock.tell()==0:lock.write(b"0");lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise SystemExit("すでにDirect GPT Labが起動しています。")
        history=WindowsVault();history.path=vault.path.parent/"conversations.dpapi"
        root=tk.Tk();app_type(root,vault,history);root.mainloop()

if __name__=="__main__":main()

