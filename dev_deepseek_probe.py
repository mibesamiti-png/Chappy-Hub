"""Standalone DeepSeek live probe; masked paste-friendly entry, no credential persistence."""
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox
from app.deepseek_provider import DeepSeekClient,DeepSeekError,MODELS,EFFORTS,answer_text,usage_summary

def main():
    root=tk.Tk();root.title("Chappy Hub - DeepSeek接続テスト");root.geometry("780x520")
    frame=ttk.Frame(root,padding=12);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="APIキー（保存しません）").pack(anchor="w")
    row=ttk.Frame(frame);row.pack(fill="x")
    key=ttk.Entry(row,show="*");key.pack(side="left",fill="x",expand=True)
    def paste():
        try:
            value=root.clipboard_get().strip()
            key.delete(0,"end");key.insert(0,value)
        except tk.TclError:messagebox.showerror("貼り付け","クリップボードを確認してください")
    ttk.Button(row,text="貼り付け",command=paste).pack(side="left",padx=4)
    bar=ttk.Frame(frame);bar.pack(fill="x",pady=6)
    model=ttk.Combobox(bar,values=MODELS,state="readonly",width=22);model.current(0);model.pack(side="left")
    effort=ttk.Combobox(bar,values=EFFORTS,state="readonly",width=8);effort.current(0);effort.pack(side="left",padx=5)
    ttk.Label(bar,text="推論強度／最大出力512").pack(side="left")
    prompt=tk.Text(frame,height=4,wrap="word");prompt.pack(fill="x");prompt.insert("1.0","日本語で短く自己紹介してください。")
    out=tk.Text(frame,wrap="word",state="disabled");out.pack(fill="both",expand=True,pady=6)
    status=tk.StringVar(value="待機中");ttk.Label(frame,textvariable=status).pack(anchor="w")
    events=queue.Queue();stop=threading.Event();busy=False;history=[]
    def append(text):
        out.configure(state="normal");out.insert("end",text);out.configure(state="disabled");out.see("end")
    def start(balance_only=False):
        nonlocal busy
        if busy:return
        try:client=DeepSeekClient(key.get())
        except DeepSeekError as e:messagebox.showerror("APIキー",str(e));return
        text=prompt.get("1.0","end").strip();m=model.get();e=effort.get()
        if not balance_only and (not text or not messagebox.askyesno("送信確認","有料の推論を1回実行します。最大出力512トークン。送信しますか？")):return
        busy=True;stop.clear();send.configure(state="disabled");bal.configure(state="disabled")
        status.set("通信中")
        old=list(history)
        def work():
            try:
                if balance_only:events.put(("balance",client.balance()))
                else:
                    r=client.response(old,text,m,effort=e,max_output=512,stopped=stop.is_set,
                                      on_delta=lambda delta:events.put(("delta",delta)))
                    events.put(("usage",usage_summary(r)))
                    a=answer_text(r)
                    events.put(("complete",(text,a)))
            except DeepSeekError as exc:events.put(("error",str(exc)))
            except Exception:events.put(("error","ローカル処理エラー"))
            finally:events.put(("idle",None))
        if not balance_only:append("\nあなた："+text+"\nAI：")
        threading.Thread(target=work,daemon=True).start()
    buttons=ttk.Frame(frame);buttons.pack(fill="x")
    send=ttk.Button(buttons,text="送信",command=start);send.pack(side="left")
    bal=ttk.Button(buttons,text="残高確認",command=lambda:start(True));bal.pack(side="left",padx=5)
    ttk.Button(buttons,text="停止",command=stop.set).pack(side="left")
    def poll():
        nonlocal busy
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=="delta":append(value)
                elif kind=="complete":
                    p,a=value;history.extend([{"role":"user","content":p},{"role":"assistant","content":a}]);append("\n")
                elif kind=="usage":append("\n利用量："+str(value)+"\n")
                elif kind=="balance":append("\n残高："+str(value.get("balance_infos"))+"\n")
                elif kind=="error":append("\nエラー："+value+"\n")
                elif kind=="idle":
                    busy=False;status.set("待機中");send.configure(state="normal");bal.configure(state="normal")
        except queue.Empty:pass
        root.after(100,poll)
    def close():
        if busy:
            stop.set();messagebox.showinfo("停止","通信終了後に閉じてください")
        else:root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.after(100,poll);root.mainloop()
if __name__=="__main__":main()
