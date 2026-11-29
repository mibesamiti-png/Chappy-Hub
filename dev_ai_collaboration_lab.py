"""Independent Windows dual-provider review lab. No tools or background execution."""
import asyncio
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox
from dev_siwc_live_probe import WindowsVault
from app.siwc_desktop_core import ensure_session
from app.siwc_login import list_models
from app.siwc_protocol import ProtocolError
from app.deepseek_provider import (DeepSeekClient,DeepSeekProvider,DeepSeekError,MODELS,EFFORTS,
                                   normalize_key,usage_summary,estimate_usd)
from app.gpt_collaboration_provider import GPTProvider
from app.ai_collaboration import Participant,review_exchange

def run(vault,keyvault):
    root=tk.Tk();root.title("Chappy Hub - AI共同開発 Lab");root.geometry("920x700")
    frame=ttk.Frame(root,padding=10);frame.pack(fill="both",expand=True)
    events=queue.Queue();stop=threading.Event();busy=False;catalog=[];histories={}
    ttk.Label(frame,text="DeepSeek APIキー（マスク表示）").pack(anchor="w")
    row=ttk.Frame(frame);row.pack(fill="x")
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
    bar=ttk.Frame(frame);bar.pack(fill="x",pady=5)
    ttk.Label(bar,text="DeepSeek").pack(side="left")
    dsmodel=ttk.Combobox(bar,values=MODELS,state="readonly",width=20);dsmodel.current(0);dsmodel.pack(side="left")
    effort=ttk.Combobox(bar,values=EFFORTS,state="readonly",width=6);effort.current(0);effort.pack(side="left")
    ttk.Label(bar,text="GPT").pack(side="left",padx=4)
    gptmodel=ttk.Combobox(bar,state="readonly",width=22);gptmodel.pack(side="left")
    modebar=ttk.Frame(frame);modebar.pack(fill="x")
    mode=ttk.Combobox(modebar,state="readonly",values=("DeepSeek単独","GPT単独","GPT→DeepSeek→GPT","DeepSeek→GPT→DeepSeek"),width=26)
    mode.current(0);mode.pack(side="left")
    ttk.Label(modebar,text="共同レビューは最大3回・各送信を承認").pack(side="left",padx=6)
    prompt=tk.Text(frame,height=5,wrap="word");prompt.pack(fill="x",pady=5)
    prompt.insert("1.0","Pythonで整数リストの中央値を求める方法を簡潔に提案してください。")
    out=tk.Text(frame,wrap="word",state="disabled");out.pack(fill="both",expand=True)
    status=tk.StringVar(value="待機中");ttk.Label(frame,textvariable=status,wraplength=850).pack(anchor="w")
    def append(s):
        out.configure(state="normal");out.insert("end",s);out.configure(state="disabled");out.see("end")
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
        if not text or len(text)>12000:return
        dm=dsmodel.get();ef=effort.get();gm=gptmodel.get()
        if choice!=0 and gm not in {x["slug"] for x in catalog}:
            messagebox.showinfo("GPT","先に認証確認を押してモデルを選んでください");return
        client=None
        if choice!=1:
            try:client=DeepSeekClient(key.get())
            except DeepSeekError as e:messagebox.showerror("キー",str(e));return
        if not messagebox.askyesno("実行確認","単独は1回、共同レビューは最大3回の推論です。DeepSeekは有料（1回最大出力1024）。API利用上限は引き続き適用されます。開始しますか？"):return
        selected_catalog=list(catalog)
        def report(name,model,r):
            u=usage_summary(r);cost=estimate_usd(model,u) if name=="DeepSeek" else None
            events.put(("usage",(name,u,cost)))
        def work():
            agents={}
            if client:
                ds=DeepSeekProvider(client,effort=ef,max_output=1024,on_response=lambda r:report("DeepSeek",dm,r))
                agents["DeepSeek"]=Participant("DeepSeek",dm,ds.complete)
            if choice!=0:
                gp=GPTProvider(vault,selected_catalog,on_response=lambda r:report("GPT",gm,r))
                agents["GPT"]=Participant("GPT",gm,gp.complete)
            async def execute():
                if choice<2:
                    name=("DeepSeek","GPT")[choice];agent=agents[name];h=histories.get((name,agent.model),[])
                    if not approve(name,agent.model,text+"\n\n送信済み会話履歴も再送します：\n"+str(h)):return
                    events.put(("append",f"\nあなた：{text}\n{name}："))
                    chunks=[]
                    def delta(d):chunks.append(d);events.put(("append",d))
                    events.put(("stage",name+" 応答取得中"))
                    a=await agent.complete(h,text,agent.model,stopped=stop.is_set,on_delta=delta)
                    if "".join(chunks)!=a:events.put(("append","\n確定回答："+a))
                    histories[(name,agent.model)]=h+[{"role":"user","content":text},{"role":"assistant","content":a}]
                    events.put(("append","\n"))
                else:
                    order=("GPT","DeepSeek") if choice==2 else ("DeepSeek","GPT")
                    records,reason=await review_exchange(text,[agents[n] for n in order],approve=approve,stopped=stop.is_set,
                        notify=lambda r:events.put(("append",f"\n{r['participant']} / {r['role']}\n{r['output']}\n")))
                    events.put(("append",f"\n共同レビュー終了：{len(records)}/3 ({reason})\n"))
            asyncio.run(execute())
        start(work)
    buttons=ttk.Frame(frame);buttons.pack(fill="x",pady=4)
    sendbutton=ttk.Button(buttons,text="送信・開始",command=send);sendbutton.pack(side="left")
    balbutton=ttk.Button(buttons,text="残高確認",command=balance);balbutton.pack(side="left",padx=4)
    ttk.Button(buttons,text="停止",command=stop.set).pack(side="left")
    controls=[key,pastebutton,savebutton,forgetbutton,loadbutton,dsmodel,effort,gptmodel,mode,prompt,sendbutton,balbutton]
    combos=(dsmodel,effort,gptmodel,mode)
    def poll():
        nonlocal busy,catalog
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=="catalog":
                    catalog=value;gptmodel["values"]=[x["slug"] for x in catalog]
                    if catalog:gptmodel.current(next((i for i,x in enumerate(catalog) if x["slug"]=="gpt-6.1-terra"),0))
                    append("\nGPT認証・モデル取得成功\n")
                elif kind=="approval":
                    n,m,t,e,a=value
                    try:a.append(not stop.is_set() and approval_dialog(n,m,t))
                    finally:e.set()
                elif kind=="append":append(value)
                elif kind=="usage":
                    n,u,c=value
                    append(f"\n{n} 利用量：{u if u is not None else '不明'}")
                    if c is not None:append(" / 概算 USD %.8f～%.8f（ピーク・オフピーク範囲）"%c)
                    append("\n")
                elif kind=="balance":append("\nDeepSeek残高："+str(value["balance_infos"])+"\n")
                elif kind=="stage":status.set(value)
                elif kind=="error":append("\nエラー（"+status.get()+"）："+value+"\n")
                elif kind=="idle":
                    busy=False;status.set("待機中")
                    for w in controls:w.configure(state="readonly" if w in combos else "normal")
        except queue.Empty:pass
        root.after(100,poll)
    def close():
        if busy:stop.set();messagebox.showinfo("停止","通信終了後に閉じてください")
        else:root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.after(100,poll);root.mainloop()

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
        run(vault,keyvault)
if __name__=="__main__":main()
