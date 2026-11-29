"""Independent Windows dual-provider review lab. No tools or background execution."""
import asyncio
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from dev_siwc_live_probe import WindowsVault
from app.siwc_desktop_core import ensure_session
from app.siwc_login import list_models
from app.siwc_protocol import ProtocolError
from app.deepseek_provider import (DeepSeekClient,DeepSeekProvider,DeepSeekError,MODELS,EFFORTS,
                                   normalize_key,usage_summary,estimate_usd)
from app.gpt_collaboration_provider import GPTProvider
from app.ai_collaboration import Participant,review_exchange
from app.collaboration_ledger import Ledger,AccountedParticipant,ReviewArchive
from app.collaboration_chats import LabChats
from app.siwc_desktop_core import account_key
from app.siwc_login import Session

def run(vault,keyvault,ledger,archive,chats,oldvault,*,parent=None):
    root=tk.Toplevel(parent) if parent is not None else tk.Tk();root.title("Chappy Hub - AI共同開発 Lab");root.geometry("1180x760");root.minsize(880,600)
    style=ttk.Style(root);style.configure('Title.TLabel',font=('Yu Gothic UI',14,'bold'));style.configure('TButton',padding=(8,4))
    events=queue.Queue();stop=threading.Event();busy=False;catalog=[];cid=None;ids=[]
    top=ttk.Frame(root,padding=(12,8));top.pack(fill='x')
    ttk.Label(top,text='Chappy Hub  |  AI共同開発',style='Title.TLabel').pack(side='left')
    status=tk.StringVar(value='待機中');ttk.Label(top,textvariable=status).pack(side='right')
    tabs=ttk.Notebook(root);tabs.pack(fill='both',expand=True,padx=10,pady=(0,10))
    chat_tab=ttk.Frame(tabs,padding=8);usage_tab=ttk.Frame(tabs,padding=8);log_tab=ttk.Frame(tabs,padding=8);settings_tab=ttk.Frame(tabs,padding=12)
    for pane,name in ((chat_tab,'会話'),(usage_tab,'利用量'),(log_tab,'実行ログ'),(settings_tab,'接続設定')):tabs.add(pane,text=name)
    body=ttk.Panedwindow(chat_tab,orient='horizontal');body.pack(fill='both',expand=True)
    sidebar=ttk.Frame(body,padding=(0,0,8,0));frame=ttk.Frame(body);body.add(sidebar,weight=1);body.add(frame,weight=4)
    ttk.Label(sidebar,text='会話一覧',style='Title.TLabel').pack(anchor='w')
    search=tk.StringVar();ttk.Entry(sidebar,textvariable=search).pack(fill='x',pady=4)
    sessions=tk.Listbox(sidebar,width=25,exportselection=False);sessions.pack(fill='both',expand=True)
    log=tk.Text(log_tab,wrap='word',state='disabled');log.pack(fill='both',expand=True)
    def logline(s):
        from datetime import datetime
        log.configure(state='normal');log.insert('end',datetime.now().strftime('%H:%M:%S')+' '+s+'\n');log.configure(state='disabled');log.see('end')
    ttk.Label(usage_tab,text='API利用量（日別・モデル別）',style='Title.TLabel').pack(anchor='w')
    balance_label=tk.StringVar(value='DeepSeek残高：未取得');ttk.Label(usage_tab,textvariable=balance_label).pack(anchor='w',pady=5)
    columns=('date','provider','model','requests','unknown','input','output','cache','reason','cost')
    table=ttk.Treeview(usage_tab,columns=columns,show='headings',height=18)
    for col,label,width in zip(columns,('日付','AI','モデル','要求','不明','入力','出力','キャッシュ','推論','概算USD'),(100,75,155,55,55,75,75,85,75,175)):
        table.heading(col,text=label);table.column(col,width=width,minwidth=45,stretch=True)
    table.pack(fill='both',expand=True)
    ttk.Label(usage_tab,text='GPTプラン残量は取得不可。キャッシュ・推論は入出力の内数。料金は判明分の概算。').pack(anchor='w',pady=6)
    ttk.Label(settings_tab,text="DeepSeek APIキー（マスク表示）").pack(anchor="w")
    row=ttk.Frame(settings_tab);row.pack(fill="x")
    key=ttk.Entry(row,show="*");key.pack(side="left",fill="x",expand=True)
    def paste():
        try:value=normalize_key(root.clipboard_get())
        except (tk.TclError,DeepSeekError):messagebox.showerror("貼り付け","有効なキーをコピーしてください");return
        key.delete(0,"end");key.insert(0,value)
    pastebutton=ttk.Button(row,text="貼り付け",command=paste);pastebutton.pack(side="left")
    def savekey():
        try:
            value=normalize_key(key.get())
            if messagebox.askyesno("保存","このWindowsユーザーのDPAPIで暗号化保存しますか？"):
                s=keyvault.load();s["deepseek_key"]=value;keyvault.save(s);status.set("キーを暗号化保存しました")
        except (DeepSeekError,ProtocolError) as e:messagebox.showerror("保存",str(e))
    savebutton=ttk.Button(row,text="暗号化保存",command=savekey);savebutton.pack(side="left")
    def forget():
        if not messagebox.askyesno("確認","このLabに保存したキーを消去しますか？（APIキー自体は失効しません）"):return
        try:
            s=keyvault.load();s.pop("deepseek_key",None);keyvault.save(s);key.delete(0,"end");status.set("保存キーを消去しました")
        except ProtocolError as e:messagebox.showerror("保存",str(e))
    forgetbutton=ttk.Button(row,text="保存キー消去",command=forget);forgetbutton.pack(side="left")
    bar=ttk.Frame(settings_tab);bar.pack(fill="x",pady=5)
    ttk.Label(bar,text="DeepSeek").pack(side="left")
    dsmodel=ttk.Combobox(bar,values=MODELS,state="readonly",width=20);dsmodel.current(0);dsmodel.pack(side="left")
    effort=ttk.Combobox(bar,values=EFFORTS,state="readonly",width=6);effort.current(0);effort.pack(side="left")
    ttk.Label(bar,text="GPT").pack(side="left",padx=4)
    gptmodel=ttk.Combobox(bar,state="readonly",width=22);gptmodel.pack(side="left")
    modebar=ttk.Frame(frame);modebar.pack(fill="x")
    mode=ttk.Combobox(modebar,state="readonly",values=("DeepSeek単独","GPT単独","GPT→DeepSeek→GPT","DeepSeek→GPT→DeepSeek","対話：GPTから","対話：DeepSeekから"),width=26)
    mode.current(0);mode.pack(side="left")
    ttk.Label(modebar,text="最大応答回数").pack(side="left",padx=4)
    rounds=ttk.Combobox(modebar,state="readonly",values=tuple(str(n) for n in range(2,11)),width=3);rounds.set("3");rounds.pack(side="left")
    rolebar=ttk.Frame(frame);rolebar.pack(fill="x",pady=3)
    ttk.Label(rolebar,text="GPT担当").pack(side="left")
    gptrole=ttk.Entry(rolebar,width=25);gptrole.pack(side="left",padx=4)
    ttk.Label(rolebar,text="DeepSeek担当").pack(side="left")
    dsrole=ttk.Entry(rolebar,width=25);dsrole.pack(side="left",padx=4)
    archive_on=tk.BooleanVar(value=False)
    archivecheck=ttk.Checkbutton(rolebar,text="対話を暗号化保存",variable=archive_on);archivecheck.pack(side="left")
    chat_title=tk.StringVar(value="会話を選択");ttk.Label(frame,textvariable=chat_title,style="Title.TLabel").pack(anchor="w",pady=4)
    transcript=ttk.Frame(frame);transcript.pack(fill="both",expand=True)
    out=tk.Text(transcript,wrap="word",state="disabled",font=("Yu Gothic UI",10),padx=12,pady=10)
    scroll=ttk.Scrollbar(transcript,orient="vertical",command=out.yview);out.configure(yscrollcommand=scroll.set);scroll.pack(side="right",fill="y");out.pack(side="left",fill="both",expand=True)
    out.tag_configure("user",foreground="#334155",font=("Yu Gothic UI",10,"bold"))
    out.tag_configure("GPT",foreground="#16804a",font=("Yu Gothic UI",10,"bold"))
    out.tag_configure("DeepSeek",foreground="#2563eb",font=("Yu Gothic UI",10,"bold"))
    out.tag_configure("code",font=("Consolas",10),background="#eef2f6")
    ttk.Label(frame,text="メッセージ・開発指示").pack(anchor="w",pady=(6,0))
    prompt=tk.Text(frame,height=5,wrap="word",font=("Yu Gothic UI",10));prompt.pack(fill="x",pady=4)
    def append(s):
        out.configure(state="normal");out.insert("end",s);out.configure(state="disabled");out.see("end")
    def render():
        import re
        out.configure(state="normal");out.delete("1.0","end")
        if cid:
            c=chats.list()[cid];chat_title.set(c["name"])
            for r in c["messages"]:
                label="あなた" if r["role"]=="user" else r.get("provider","AI")
                out.insert("end",label+(" / "+r["label"] if r.get("label") else "")+"\n",("user" if r["role"]=="user" else label,))
                for i,part in enumerate(re.split(r"\x60\x60\x60[^\n]*\n|\x60\x60\x60",r["content"])):
                    out.insert("end",part,("code",) if i%2 else ())
                out.insert("end","\n\n")
        else:chat_title.set("会話を選択")
        out.configure(state="disabled");out.see("end")
    def reload_list():
        nonlocal ids
        q=search.get().casefold();items=chats.list()
        ids=[k for k,v in items.items() if q in v["name"].casefold()]
        sessions.delete(0,"end")
        for k in ids:sessions.insert("end",items[k]["name"])
        if cid in ids:sessions.selection_set(ids.index(cid))
    def save_draft():
        if cid:chats.draft(cid,prompt.get("1.0","end-1c"))
    def switch(new):
        nonlocal cid
        if busy:return
        save_draft();chats.select(new);cid=new
        prompt.delete("1.0","end");prompt.insert("1.0",chats.list()[cid].get("draft",""))
        reload_list();render()
    def new_chat():
        name=simpledialog.askstring("新しい会話","会話名",initialvalue="新しい会話",parent=root)
        if name:
            try:switch(chats.create(name))
            except Exception as e:messagebox.showerror("会話",type(e).__name__)
    def rename_chat():
        if cid:
            name=simpledialog.askstring("名前変更","会話名",initialvalue=chats.list()[cid]["name"],parent=root)
            if name:
                try:chats.rename(cid,name);reload_list();render()
                except Exception as e:messagebox.showerror("会話",type(e).__name__)
    def import_old():
        try:
            if not oldvault.path.exists():messagebox.showinfo("以前の会話","保存済みGPT会話がありません");return
            s=vault.load()
            if not s.get("session"):raise ValueError("no saved session")
            old=oldvault.load().get("books",{}).get(account_key(Session(**s["session"])),{})
            if not old:messagebox.showinfo("以前の会話","このアカウントの会話がありません");return
            d=tk.Toplevel(root);d.title("以前のGPT会話からコピー");d.geometry("500x400");d.transient(root);d.grab_set()
            ttk.Label(d,text="元の会話は変更しません。コピーは閲覧用でAPIへ自動再送しません。",wraplength=460).pack(pady=8)
            box=tk.Listbox(d);box.pack(fill="both",expand=True,padx=8)
            originals=list(old.values())
            for c in originals:box.insert("end",c["name"])
            def copy():
                if box.curselection():
                    c=originals[box.curselection()[0]]
                    try:switch(chats.import_gpt(c["name"]+"（旧GPT）",c["messages"]));d.destroy()
                    except Exception as e:messagebox.showerror("コピー",type(e).__name__)
            ttk.Button(d,text="選択した会話をコピー",command=copy).pack(pady=8)
        except Exception as e:messagebox.showerror("以前の会話",type(e).__name__)
    newbutton=ttk.Button(sidebar,text="＋ 新しい会話",command=new_chat);newbutton.pack(fill="x",pady=4)
    renamebutton=ttk.Button(sidebar,text="名前変更",command=rename_chat);renamebutton.pack(fill="x")
    importbutton=ttk.Button(sidebar,text="以前のGPT会話をコピー",command=import_old);importbutton.pack(fill="x",pady=4)
    def selected(event=None):
        if not busy and sessions.curselection():
            new=ids[sessions.curselection()[0]]
            if new!=cid:switch(new)
    sessions.bind("<<ListboxSelect>>",selected)
    search.trace_add("write",lambda *_:reload_list() if not busy else None)
    try:
        cid=chats.selected() or chats.create("新しい会話")
        prompt.insert("1.0",chats.list()[cid].get("draft",""))
        reload_list();render()
    except Exception as e:logline("会話復元失敗："+type(e).__name__)
    try:
        if keyvault.path.exists():
            value=keyvault.load().get("deepseek_key")
            if value:key.insert(0,normalize_key(value));status.set("保存キーを読み込みました")
    except (DeepSeekError,ProtocolError):status.set("キーの復元失敗。上書きしていません")
    def start(action):
        nonlocal busy
        if busy:return
        busy=True;stop.clear()
        for w in controls:w.configure(state="disabled")
        status.set("処理中")
        def work():
            try:action()
            except (DeepSeekError,ProtocolError) as e:events.put(("error",str(e)))
            except Exception as exc:events.put(("error","予期しない処理エラー（"+type(exc).__name__+"）"))
            finally:events.put(("idle",None))
        threading.Thread(target=work,daemon=True).start()
    def load_gpt():
        def work():
            s=ensure_session(vault);events.put(("catalog",list_models(s)))
        start(work)
    loadbutton=ttk.Button(bar,text="認証確認",command=load_gpt);loadbutton.pack(side="left",padx=4)
    def balance():
        try:client=DeepSeekClient(key.get())
        except DeepSeekError as e:messagebox.showerror("キー",str(e));return
        start(lambda:events.put(("balance",client.balance())))
    def approve(name,model,text):
        event=threading.Event();result=[]
        events.put(("stage",name+" 送信承認待ち"))
        events.put(("approval",(name,model,text,event,result)))
        while not event.wait(.1):
            if stop.is_set():return False
        allowed=bool(result and result[0] and not stop.is_set())
        if allowed:events.put(("stage",name+" 応答取得中"))
        return allowed
    def approval_dialog(name,model,text):
        dialog=tk.Toplevel(root);dialog.title("外部APIへの送信確認");dialog.geometry("760x540");dialog.transient(root);dialog.grab_set()
        ttk.Label(dialog,text=f"送信先：{name} / {model}（送信内容を確認）").pack(anchor="w",padx=8,pady=8)
        area=tk.Text(dialog,wrap="word");area.pack(fill="both",expand=True,padx=8)
        area.insert("1.0",text);area.configure(state="disabled")
        result=[False]
        def yes():result[0]=True;dialog.destroy()
        buttons=ttk.Frame(dialog);buttons.pack(fill="x",pady=8)
        ttk.Button(buttons,text="拒否・終了",command=dialog.destroy).pack(side="right",padx=8)
        ttk.Button(buttons,text="この内容を送信",command=yes).pack(side="right")
        root.wait_window(dialog);return result[0]
    def send():
        choice=mode.current();text=prompt.get("1.0","end").strip()
        if not cid:messagebox.showinfo("会話","先に新しい会話を作成してください");return
        current_cid=cid
        if not text or len(text)>12000:return
        dm=dsmodel.get();ef=effort.get();gm=gptmodel.get()
        limit=int(rounds.get()) if choice>=2 else 1
        roles={"GPT":gptrole.get(),"DeepSeek":dsrole.get()}
        if any(len(v)>500 for v in roles.values()):messagebox.showerror("担当","担当は500文字以内です");return
        save_review=archive_on.get() and choice>=2
        collaboration_mode="discussion" if choice>=4 else "review"
        if choice!=0 and gm not in {x["slug"] for x in catalog}:
            messagebox.showinfo("GPT","先に認証確認を押してモデルを選んでください");return
        client=None
        if choice!=1:
            try:client=DeepSeekClient(key.get())
            except DeepSeekError as e:messagebox.showerror("キー",str(e));return
        if not messagebox.askyesno("実行確認",f"最大{limit}回の推論。DeepSeekは有料（1回最大出力1024）。各送信内容を個別確認します。開始しますか？"):return
        save_draft()
        selected_catalog=list(catalog)
        def report(name,model,r):
            u=usage_summary(r);cost=estimate_usd(model,u) if name=="DeepSeek" else None
            events.put(("usage",(name,u,cost)))
        def work():
            agents={}
            if client:
                ds=DeepSeekProvider(client,effort=ef,max_output=1024,on_response=lambda r:report("DeepSeek",dm,r))
                agents["DeepSeek"]=AccountedParticipant("DeepSeek",dm,ds,ledger)
            if choice!=0:
                gp=GPTProvider(vault,selected_catalog,on_response=lambda r:report("GPT",gm,r))
                agents["GPT"]=AccountedParticipant("GPT",gm,gp,ledger)
            async def execute():
                if choice<2:
                    name=("DeepSeek","GPT")[choice];agent=agents[name];h=chats.history(current_cid,name,agent.model)
                    if not approve(name,agent.model,text+"\n\n送信済み会話履歴も再送します：\n"+str(h)):return
                    events.put(("append",f"\nあなた：{text}\n{name}："))
                    chunks=[]
                    def delta(d):chunks.append(d);events.put(("append",d))
                    events.put(("stage",name+" 応答取得中"))
                    a=await agent.complete(h,text,agent.model,stopped=stop.is_set,on_delta=delta)
                    if "".join(chunks)!=a:events.put(("append","\n確定回答："+a))
                    chats.append(current_cid,[{"role":"user","content":text,"provider":name,"model":agent.model,"kind":"single"},{"role":"assistant","content":a,"provider":name,"model":agent.model,"kind":"single"}])
                    events.put(("render",None))
                else:
                    order=("GPT","DeepSeek") if choice in (2,4) else ("DeepSeek","GPT")
                    rid=archive.begin(text,collaboration_mode,limit) if save_review else None
                    reason="interrupted"
                    chats.append(current_cid,[{"role":"user","content":text,"kind":"joint"}])
                    events.put(("render",None))
                    def notify(r):
                        if rid:archive.append(rid,r)
                        chats.append(current_cid,[{"role":"assistant","content":r["output"],"provider":r["participant"],"model":r["model"],"label":r["role"],"kind":"joint"}])
                        events.put(("render",None))
                    try:
                        records,reason=await review_exchange(text,[agents[n] for n in order],approve=approve,stopped=stop.is_set,
                            notify=notify,limit=limit,mode=collaboration_mode,roles_by_agent=roles)
                        events.put(("log",f"共同対話終了：{len(records)}/{limit} ({reason})"))
                    finally:
                        if rid:archive.finish(rid,reason)
            asyncio.run(execute())
        start(work)
    buttons=ttk.Frame(frame);buttons.pack(fill="x",pady=4)
    sendbutton=ttk.Button(buttons,text="送信・開始",command=send);sendbutton.pack(side="left")
    balbutton=ttk.Button(usage_tab,text="残高確認",command=balance);balbutton.pack(anchor="w",pady=4)
    ttk.Button(buttons,text="停止",command=stop.set).pack(side="left")
    def show_usage():
        try:
            rows=ledger.totals()
            table.delete(*table.get_children())
            for (date,name,model),t in sorted(rows.items(),reverse=True):
                cost=("%.8f～%.8f"%(t["cost_low"],t["cost_high"])) if name=="DeepSeek" else "―"
                table.insert("","end",values=(date,name,model,t["requests"],t["unknown"],t["input_tokens"],t["output_tokens"],t["cached_tokens"],t["reasoning_tokens"],cost))
        except Exception as e:logline("利用量表示："+type(e).__name__)
    def show_reviews():
        try:
            items=archive.list()
            d=tk.Toplevel(root);d.title("保存済み共同対話");d.geometry("800x600")
            area=tk.Text(d,wrap="word");area.pack(fill="both",expand=True)
            if not items:area.insert("end","保存済み共同対話なし")
            else:
                item=items[-1];area.insert("end",item["date"]+" / "+item["state"]+"\n"+item["task"]+"\n")
                for r in item["records"]:area.insert("end","\n"+r["participant"]+" / "+r["role"]+"\n"+r["output"]+"\n")
            area.configure(state="disabled")
        except Exception as e:messagebox.showerror("対話履歴",type(e).__name__)
    usagebutton=ttk.Button(usage_tab,text="集計を更新",command=show_usage);usagebutton.pack(anchor="w",pady=4)
    archivebutton=ttk.Button(sidebar,text="過去の共同対話（旧保存）",command=show_reviews);archivebutton.pack(fill="x",pady=4)
    def copy_code():
        import re
        if not cid:return
        blocks=[b for r in chats.list()[cid]["messages"] for b in re.findall(r"\x60\x60\x60[^\n]*\n(.*?)\x60\x60\x60",r["content"],re.S)]
        if not blocks:messagebox.showinfo("コード","コードブロックがありません");return
        n=simpledialog.askinteger("コードコピー","番号（最新が最後）",minvalue=1,maxvalue=len(blocks),initialvalue=len(blocks),parent=root)
        if n:root.clipboard_clear();root.clipboard_append(blocks[n-1])
    copybutton=ttk.Button(buttons,text="コードコピー",command=copy_code);copybutton.pack(side="left",padx=4)
    show_usage()
    controls=[sessions,newbutton,renamebutton,importbutton,copybutton,rounds,gptrole,dsrole,archivecheck,usagebutton,archivebutton,key,pastebutton,savebutton,forgetbutton,loadbutton,dsmodel,effort,gptmodel,mode,prompt,sendbutton,balbutton]
    combos=(dsmodel,effort,gptmodel,mode,rounds)
    def poll():
        nonlocal busy,catalog,timer
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=="catalog":
                    catalog=value;gptmodel["values"]=[x["slug"] for x in catalog]
                    if catalog:gptmodel.current(next((i for i,x in enumerate(catalog) if x["slug"]=="gpt-6.1-terra"),0))
                    logline("GPT認証・モデル取得成功")
                elif kind=="approval":
                    n,m,t,e,a=value
                    try:a.append(not stop.is_set() and approval_dialog(n,m,t))
                    finally:e.set()
                elif kind=="append":append(value)
                elif kind=="render":render()
                elif kind=="log":logline(value)
                elif kind=="usage":
                    n,u,c=value
                    logline(f"{n} 利用量：{u if u is not None else '不明'}")
                    if c is not None:logline("概算 USD %.8f～%.8f"%c)
                    show_usage()
                elif kind=="balance":balance_label.set("DeepSeek残高："+ " / ".join(str(x.get("total_balance","?"))+" "+str(x.get("currency","")) for x in value["balance_infos"]));logline("残高取得成功")
                elif kind=="stage":status.set(value);logline(value)
                elif kind=="error":logline("エラー（"+status.get()+"）："+value);status.set("エラー：実行ログを確認");tabs.select(log_tab)
                elif kind=="idle":
                    busy=False
                    if not status.get().startswith("エラー"):status.set("待機中")
                    for w in controls:w.configure(state="readonly" if w in combos else "normal")
        except queue.Empty:pass
        timer=root.after(100,poll)
    def close():
        if busy:stop.set();messagebox.showinfo("停止","通信終了後に閉じてください")
        else:
            try:save_draft()
            except Exception as e:messagebox.showerror("保存",type(e).__name__);return
            root.after_cancel(timer);root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);timer=root.after(100,poll)
    if parent is None:root.mainloop()
    else:parent.wait_window(root)

def main():
    import msvcrt
    vault=WindowsVault();keyvault=WindowsVault()
    keyvault.path=vault.path.parent/"deepseek-lab-key.dpapi"
    vault.path.parent.mkdir(parents=True,exist_ok=True)
    with open(vault.path.parent/"desktop.lock","a+b") as lock:
        lock.seek(0,os.SEEK_END)
        if lock.tell()==0:lock.write(b"0");lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise SystemExit("Chappy Hubの他のGUIを閉じてください")
        usagevault=WindowsVault();usagevault.path=vault.path.parent/"collaboration-usage.dpapi"
        reviewvault=WindowsVault();reviewvault.path=vault.path.parent/"collaboration-reviews.dpapi"
        chatvault=WindowsVault();chatvault.path=vault.path.parent/"collaboration-chats.dpapi"
        oldvault=WindowsVault();oldvault.path=vault.path.parent/"conversations.dpapi"
        run(vault,keyvault,Ledger(usagevault),ReviewArchive(reviewvault),LabChats(chatvault),oldvault)
if __name__=="__main__":main()
