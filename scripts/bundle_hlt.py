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
    desktop=replace_once(desktop,'    def busy(self):\n        return (bool(self.probes)',
        '''    def attach_recovery_review(self,review,*,approved=False):
        # Caller must build a reviewed finite proposal from verified context.
        # No actual owner grant, scheduler submission or real model dispatch.
        self.hlt.require(approved is True and not self.closing and not self.busy()
            and not self.active() and not self.o.scheduler.jobs and not self.o.scheduler.updating
            and not self.o.busy and not self.o.lab_open
            and getattr(self,"recovery_review",None) is None and review.store is self.o.store,
            "RCV_DESKTOP_REVIEW_BUSY")
        self.recovery_review=review
        return review.begin(approved=True)

    def submit_recovery_fixture(self,controller,*,approved=False,**fixture):
        review=getattr(self,"recovery_review",None)
        self.hlt.require(approved is True and review is not None
            and review.state=="QUEUED_REVIEW" and not self.closing
            and not self.o.scheduler.updating and not self.o.scheduler.jobs,
            "RCV_DESKTOP_REVIEW_BUSY")
        return review.submit_fixture(self.o.scheduler,controller,approved=True,**fixture)

    def busy(self):
        review=getattr(self,"recovery_review",None)
        return ((review is not None and review.state!="CLOSED_REVIEW") or bool(self.probes)''')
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
    compile(candidate,'<unsigned-rcv01-review>','exec')
    return candidate
