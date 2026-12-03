"""Embed reviewed HLT modules in an existing Rev.22 updater target.
The old updater's exact allowlist stays valid; no bootstrap migration is required.
"""
import argparse
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
START='# BEGIN REVIEWED HLT BUNDLE\n'
END='# END REVIEWED HLT BUNDLE\n'
NAMES={'local':'app/hlt_local.py','desktop':'app/hlt_desktop.py',
       'v2_codec':'app/hlt_v2_codec.py','v2_contract':'app/hlt_v2_contract.py',
       'v2_client':'app/hlt_v2_client.py','v2_provider':'app/hlt_v2_provider.py'}

V2_LOADER="\ndef hlt_v2_modules():\n    \"\"\"Explicit lazy load of the reviewed bundle; not execution authority.\n    No external files, negotiation, provider call, grant or scheduler action.\n    The host must separately select v2 and enforce all runtime gates.\n    \"\"\"\n    import _imp\n    import hashlib\n    import importlib\n    import sys\n    import types\n    names=(('local','app.hlt_local'),('v2_codec','app.hlt_v2_codec'),\n           ('v2_contract','app.hlt_v2_contract'),('v2_client','app.hlt_v2_client'),\n           ('v2_provider','app.hlt_v2_provider'))\n    sources={name:HLT_SOURCES[key] for key,name in names}\n    digests={name:hashlib.sha256(source.encode('utf-8')).hexdigest()\n             for name,source in sources.items()}\n    _imp.acquire_lock()\n    created=[]\n    try:\n        app=importlib.import_module('app')\n        present=[name in sys.modules or hasattr(app,name.rsplit('.',1)[1]) for _,name in names]\n        if any(present):\n            if not all(present):\n                raise RuntimeError('HLT_V2_BUNDLE_PARTIAL_MODULES')\n            for _,name in names:\n                m=sys.modules.get(name)\n                if (m is None or getattr(app,name.rsplit('.',1)[1],None) is not m\n                        or getattr(m,'__reviewed_hlt_source_sha256__',None)!=digests[name]):\n                    raise RuntimeError('HLT_V2_BUNDLE_MODULE_CONFLICT')\n            return {key:sys.modules[name] for key,name in names}\n        for _,name in names:\n            m=types.ModuleType(name)\n            m.__package__='app'\n            m.__file__='<reviewed-hlt/'+name+'>'\n            sys.modules[name]=m\n            setattr(app,name.rsplit('.',1)[1],m)\n            created.append((name,m))\n            exec(compile(sources[name],m.__file__,'exec'),m.__dict__)\n            m.__reviewed_hlt_source_sha256__=digests[name]\n        return {key:sys.modules[name] for key,name in names}\n    except BaseException:\n        for name,m in reversed(created):\n            if sys.modules.get(name) is m:del sys.modules[name]\n            attr=name.rsplit('.',1)[1]\n            if getattr(app,attr,None) is m:delattr(app,attr)\n        raise\n    finally:\n        _imp.release_lock()\n\n"

def block():
    sources={name:(ROOT/path).read_text(encoding='utf-8') for name,path in NAMES.items()}
    return START+'HLT_SOURCES = '+json.dumps(sources,ensure_ascii=False,separators=(',',':'))+'\n'+V2_LOADER+END

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    p=ROOT/'app/integrated_ui.py'
    raw=p.read_text(encoding='utf-8')
    expected=block()
    if START in raw:
        before,tail=raw.split(START,1);_,after=tail.split(END,1)
        updated=before+expected+after
    else:
        updated=raw.replace('def chat_provider(chat):',expected+"""
def hlt_modules():
    # Signed/pinned application source only. No sys.path installation or model code.
    import types
    modules={}
    for name in ('local','desktop'):
        source=HLT_SOURCES[name]
        module=types.ModuleType('app._bundled_hlt_'+name)
        exec(compile(source,'<reviewed-hlt/'+name+'>','exec'),module.__dict__)
        modules[name]=module
    return modules

def chat_provider(chat):""",1)
    if args.check:
        if raw!=updated:raise SystemExit('HLT bundle differs from reviewed source')
        print('HLT reviewed sources match the existing updater target')
    else:p.write_text(updated,encoding='utf-8',newline='')

if __name__=='__main__':main()

def unsigned_rcv01_review_source():
    """In-memory only: preserve current distribution and add reviewed
    recovery code to the existing lazy loader. No UI activation or grant."""
    raw=(ROOT/'app/integrated_ui.py').read_text(encoding='utf-8')
    before,tail=raw.split(START,1)
    old,after=tail.split(END,1)
    if START+old+END!=block():
        raise ValueError('RCV_REVIEW_BASELINE_MISMATCH')
    sources={name:(ROOT/path).read_text(encoding='utf-8') for name,path in NAMES.items()}
    sources['v2_rcv_manifest']=(ROOT/'app/hlt_v2_rcv_manifest.py').read_text(encoding='utf-8')
    desktop=sources['desktop']
    def replace_once(value,old,new):
        if value.count(old)!=1:raise ValueError('RCV_DESKTOP_REVIEW_ANCHOR')
        return value.replace(old,new,1)
    desktop=replace_once(desktop,'        self.report_cancel=threading.Event()',
        '''        self.report_cancel=threading.Event()
        self.recovery_confirming=False
        try:
            saved=self.o.store.read()
            self.recovery_hold="rcv01_local_close_hold_review_v1" in saved
            proposals=saved.get("rcv01_proposal_dispatch_review_v1",{})
            starts=saved.get("rcv01_activation_dispatch_review_v1",{})
            closed=saved.get("rcv01_desktop_closure_review_v1",{})
            if not all(type(x) is dict for x in (proposals,starts,closed)):
                self.recovery_hold=True
            else:
                for parent in set(proposals)|set(starts):
                    p=proposals.get(parent,{})
                    a=starts.get(parent,{})
                    c=closed.get(parent,{})
                    if not (p.get("state")=="PUBLISHED_REVIEW"
                        and a.get("state")=="QUEUED_REVIEW"
                        and c.get("state")=="CLOSED_REVIEW"
                        and c.get("child")==p.get("child")==a.get("child")
                        and c.get("proposal_sha256")==p.get("proposal_sha256")
                        and c.get("command_sha256")==a.get("command_sha256")
                        and c.get("ack_sha256")==a.get("ack_sha256")
                        and c.get("authority")=="NOT_ESTABLISHED"
                        and c.get("automatic_retry") is False):
                        self.recovery_hold=True
        except Exception:
            self.recovery_hold=True''')
    desktop=replace_once(desktop,'    def busy(self):\n        return (bool(self.probes)',
        '''    def confirm_recovery_start(self,review,*,parent=None):
        # Trusted candidate caller supplies the existing fully constructed
        # review. Never deserialize arbitrary approval/authority from a file.
        from tkinter import messagebox
        if (self.closing or self.busy() or self.active() or self.o.scheduler.jobs
            or self.o.scheduler.updating or self.o.busy or self.o.lab_open
            or getattr(self,"recovery_review",None) is not None
            or review.store is not self.o.store or review.state!="NEW"):
            return "BLOCKED"
        try:review.validate_context()
        except Exception:return "BLOCKED"
        c=review.args["candidate"];allow=c["allowances"]
        generation=self.setup_generation
        saved=self.o.store.read()
        self.recovery_confirming=True
        try:
            text=("人工試験のみ。実AI送信・市場データ・正式実行権限なし。"
                +"\\n残り上限: 状態変更 "+str(allow["mutations"])
                +" / 判断 "+str(allow["judgments"])
                +" / トークン "+str(allow["tokens"])
                +"\\n有効時間: "+str(max(0,c["expires"]-review.now()))+"秒"
                +"\\nこの検証用復帰提案を送りますか？")
            accepted=messagebox.askyesno("RCV-01 有限復帰検証",text,parent=parent)
        finally:
            self.recovery_confirming=False
        if accepted is not True:return "CANCELED"
        if (generation!=self.setup_generation or self.closing
            or self.o.store.read()!=saved or review.now()>=c["expires"]):
            return "BLOCKED"
        try:
            return self.attach_recovery_review(review,approved=True)
        except Exception:
            return "HOLD_REVIEW" if review.state=="HOLD_REVIEW" else "BLOCKED"

    def recovery_start_window(self,review):
        # Actual Tk control for the isolated synthetic review candidate.
        # No ordinary installed menu or live provider path is enabled here.
        import tkinter as tk
        from tkinter import ttk
        d=tk.Toplevel(self.o.root)
        d.title("RCV-01 復帰検証（人工試験専用）")
        status=tk.StringVar(master=d,value="未開始 / 実AI送信なし")
        ttk.Label(d,textvariable=status,wraplength=420).pack(fill="x",padx=8,pady=8)
        def start():
            result=self.confirm_recovery_start(review,parent=d)
            if d.winfo_exists():
                status.set(result+" / 検証候補・実行権限なし")
                if review.state!="NEW":button.configure(state="disabled")
        button=ttk.Button(d,text="有限復帰検証を開始",command=start)
        button.pack(padx=8,pady=8)
        ttk.Button(d,text="閉じる",command=d.destroy).pack(padx=8,pady=8)
        return d,button,status

    def attach_recovery_review(self,review,*,approved=False):
        # Caller must build a reviewed finite proposal from verified context.
        # No actual owner grant, scheduler submission or real model dispatch.
        self.hlt.require(approved is True and not self.closing and not self.busy()
            and not self.active() and not self.o.scheduler.jobs and not self.o.scheduler.updating
            and not self.o.busy and not self.o.lab_open
            and getattr(self,"recovery_review",None) is None and review.store is self.o.store,
            "RCV_DESKTOP_REVIEW_BUSY")
        self.recovery_review=review
        try:return review.begin(approved=True)
        except Exception:
            # No proposal was attempted if context validation failed in NEW.
            if review.state=="NEW":self.recovery_review=None
            raise

    def submit_recovery_fixture(self,controller,*,approved=False,**fixture):
        review=getattr(self,"recovery_review",None)
        self.hlt.require(approved is True and review is not None
            and review.state=="QUEUED_REVIEW" and not self.closing
            and not self.o.scheduler.updating and not self.o.scheduler.jobs,
            "RCV_DESKTOP_REVIEW_BUSY")
        return review.submit_fixture(self.o.scheduler,controller,approved=True,**fixture)

    def close_disposition(self):
        # Owner close is not clearance of an uncertain peer effect.
        # Wait for local work, then persist a restart exclusion before exit.
        if self.recovery_confirming or self.active() or self.probes or self.pending_setup is not None or (
            self.setup_worker is not None and self.setup_worker.is_alive()) or (
            self.report_worker is not None and self.report_worker.is_alive()) or any(
            t.is_alive() for t in self.stop_threads):
            return "WAIT"
        review=getattr(self,"recovery_review",None)
        if review is None or review.state=="CLOSED_REVIEW":return "READY"
        controller=getattr(review,"scheduled_controller",None)
        with self.o.scheduler.lock:
            if controller is not None and controller.rt.id in self.o.scheduler.jobs:return "WAIT"
        if review.state!="HOLD_REVIEW":return "WAIT"
        try:
            key="rcv01_local_close_hold_review_v1"
            def persist(state):
                row=dict(schema=1,parent_use_sha256=review.parent,
                    child=review.args["candidate"]["child"],state="HOLD_REVIEW",
                    authority="NOT_ESTABLISHED",remote_stop="UNVERIFIED",
                    automatic_retry=False)
                if key in state:self.hlt.require(state[key]==row,"RCV_CLOSE_HOLD_CHANGED")
                else:state[key]=row
                return row
            row=self.o.store.change(persist)
            self.hlt.require(self.o.store.read().get(key)==row,"RCV_CLOSE_HOLD_READBACK")
            self.recovery_hold=True
            return "READY"
        except Exception:
            self.recovery_hold=True
            return "BLOCKED"

    def busy(self):
        review=getattr(self,"recovery_review",None)
        return (self.recovery_confirming or self.recovery_hold or (review is not None and review.state!="CLOSED_REVIEW") or bool(self.probes)''')
    desktop=replace_once(desktop,'    def poll(self,*,force=False):\n        h=self.hlt;o=self.o',
        '''    def poll(self,*,force=False):
        review=getattr(self,"recovery_review",None)
        if review is not None and review.state!="CLOSED_REVIEW":
            if self.closing or self.o.scheduler.updating:
                review.cancel()
            else:
                review.poll()
            self.status='RCV-01 '+review.state+' / 検証候補・実行権限なし'
            if self.window is not None and self.window.winfo_exists():
                if hasattr(self,'current_info'):self.current_info.set(self.status)
            return self.status
        if self.recovery_hold:
            self.status="RCV-01 HOLD_REVIEW / 保存済み保留・再開と更新は禁止"
            if self.window is not None and self.window.winfo_exists():
                if hasattr(self,"current_info"):self.current_info.set(self.status)
            return self.status
        h=self.hlt;o=self.o''')
    desktop=replace_once(desktop,'    def stop_all(self):\n        # Local revocation',
        '''    def stop_all(self):
        review=getattr(self,"recovery_review",None)
        if review is not None:review.cancel()
        # Local revocation''')
    desktop=replace_once(desktop,'    def shutdown(self):\n        # Normal close',
        '''    def shutdown(self):
        review=getattr(self,"recovery_review",None)
        if review is not None:review.cancel()
        # Normal close''')
    sources['desktop']=desktop
    anchor="('v2_provider','app.hlt_v2_provider'))"
    if V2_LOADER.count(anchor)!=1:raise ValueError('RCV_REVIEW_LOADER_ANCHOR')
    loader=V2_LOADER.replace(anchor,
        "('v2_provider','app.hlt_v2_provider'),('v2_rcv_manifest','app.hlt_v2_rcv_manifest'))")
    candidate=before+START+'HLT_SOURCES = '+json.dumps(sources,ensure_ascii=False,separators=(',',':'))+'\n'+loader+END+after
    candidate=replace_once(candidate,'''        if self.hlt_link is not None and (self.hlt_link.active() or self.hlt_link.busy()):
            self.hlt_link.shutdown()
            self.root.after(150,self.close)
            return''','''        if self.hlt_link is not None and (self.hlt_link.active() or self.hlt_link.busy()):
            if not self.hlt_link.closing:self.hlt_link.shutdown()
            disposition=self.hlt_link.close_disposition()
            if disposition=="WAIT":
                self.root.after(150,self.close)
                return
            if disposition!="READY":
                messagebox.showerror("保存保留","安全保留の保存を確認できません。再実行・更新は行わず、保存状態を確認してください。",parent=self.root)
                return''')
    compile(candidate,'<unsigned-rcv01-review>','exec')
    return candidate
