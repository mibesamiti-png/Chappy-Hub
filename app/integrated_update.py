"""Pinned integrated-only source update channel; fixed bootstrap and exact file allowlist."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from app.siwc_login import NoRedirect
from app.foundation_projects import reject_link
from hub_update_transaction import atomic_write

BASE='https://raw.githubusercontent.com/mibesamiti-png/Chappy-Hub/'
CHANNEL='chappy-work/deepseek-collaboration-20261129'
MANIFEST_URL=BASE+CHANNEL+'/integrated-update-manifest.json'
ACCEPTANCE_CHANNEL='chappy-work/acceptance-candidates'
ACCEPTANCE_MANIFEST_URL=BASE+ACCEPTANCE_CHANNEL+'/integrated-update-manifest.json'
ACCEPTANCE_MARKER='acceptance-update-channel.txt'
ACCEPTANCE_MARKER_BYTES=(ACCEPTANCE_CHANNEL+'\n').encode('ascii')
VERSION='integrated_version.txt'
PENDING='.integrated-update-pending.json'
BACKUP='.integrated-update-last.json'
MAX_FILE=2*1024*1024
MAX_TOTAL=8*1024*1024

UPDATE_FILES=("app/integrated_ui.py","app/deepseek_provider.py","app/gpt_collaboration_provider.py",
              "app/ai_collaboration.py","app/collaboration_ledger.py","app/collaboration_chats.py",
              "app/siwc_desktop_core.py","app/siwc_transport.py","app/siwc_protocol.py",
              "app/github_mcp_bridge.py","app/github_repository_tools.py","app/github_project_write_tools.py",
              "app/foundation_store.py","app/foundation_conversations.py","app/foundation_projects.py",
              "app/foundation_python.py","app/foundation_runtime.py","app/foundation_interfaces.py",
              "app/foundation_ui.py","dev_siwc_desktop.py","dev_ai_collaboration_lab.py")
def channel_for(root):
    marker=Path(root).resolve()/ACCEPTANCE_MARKER
    reject_link(marker)
    if not marker.exists():return CHANNEL
    if not marker.is_file() or marker.stat().st_size!=len(ACCEPTANCE_MARKER_BYTES) or marker.read_bytes()!=ACCEPTANCE_MARKER_BYTES:
        raise ValueError('Invalid acceptance channel marker')
    return ACCEPTANCE_CHANNEL

def launch_channel(root,isolated):
    channel=channel_for(root)
    if channel==ACCEPTANCE_CHANNEL and not isolated:
        raise ValueError('Acceptance package requires isolated launch')
    return channel

def allowed(name):
    return name==VERSION or name in UPDATE_FILES

def safe(root,name):
    if not allowed(name):raise ValueError('Forbidden update path')
    p=root/name
    for part in [root,*p.parents,p]:reject_link(part)
    if not p.resolve().is_relative_to(root) or not p.parent.is_dir():raise ValueError('Unsafe update path')
    if p.exists() and not p.is_file():raise ValueError('Invalid update target')
    return p

def fetch(url,limit=MAX_FILE):
    if url not in (MANIFEST_URL,ACCEPTANCE_MANIFEST_URL) and not any(re.fullmatch(re.escape(BASE)+r'[0-9a-f]{40}/'+re.escape(name),url) for name in UPDATE_FILES):
        raise ValueError('Forbidden update URL')
    with build_opener(NoRedirect()).open(Request(url),timeout=10) as r:data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Update download too large')
    return data

def validate(m,*,channel=CHANNEL):
    if channel not in (CHANNEL,ACCEPTANCE_CHANNEL) or not isinstance(m,dict) or m.get('channel')!=channel or not re.fullmatch(r'[0-9a-f]{40}',m.get('commit','')):raise ValueError('Invalid update channel')
    if type(m.get('revision'))is not int or m['revision']<1:raise ValueError('Invalid revision')
    files=m.get('files')
    if not isinstance(files,dict) or set(files)!=set(UPDATE_FILES):raise ValueError('Invalid file list')
    seen=set()
    for name,digest in files.items():
        if not allowed(name) or name.casefold() in seen or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('Invalid file/hash')
        seen.add(name.casefold())
    if not isinstance(m.get('notes',''),str) or len(m.get('notes',''))>20000:raise ValueError('Invalid release notes')
    return m

def check(root,reader=fetch,*,channel=None):
    actual=channel_for(root)
    if channel is not None and actual!=channel:raise ValueError('Update channel changed')
    raw=reader(ACCEPTANCE_MANIFEST_URL if actual==ACCEPTANCE_CHANNEL else MANIFEST_URL,MAX_FILE)
    m=validate(json.loads(raw),channel=actual);m['manifest_hash']=hashlib.sha256(raw).hexdigest()
    p=safe(Path(root).resolve(),VERSION)
    if not p.is_file():raise ValueError("Integrated installation marker missing; install the integrated package first")
    installed=int(p.read_text().strip())
    if installed<1:raise ValueError("Invalid installed revision")
    return installed,m

def journal(root,name):
    p=root/name;reject_link(p)
    if p.exists() and (not p.is_file() or p.stat().st_size>24*1024*1024):raise ValueError('Invalid journal')
    return p

def recover(root):
    root=Path(root).resolve();p=journal(root,PENDING)
    if not p.exists():return False
    before=json.loads(p.read_bytes())
    if not isinstance(before,dict) or set(before)!=set(UPDATE_FILES)|{VERSION}:raise ValueError('Invalid backup')
    decoded={}
    for name,value in before.items():
        safe(root,name)
        decoded[name]=None if value is None else base64.b64decode(value,validate=True)
    if sum(len(v or b'') for v in decoded.values())>MAX_TOTAL:raise ValueError('Backup too large')
    for name,value in decoded.items():
        target=safe(root,name)
        if value is None:target.unlink(missing_ok=True)
        else:atomic_write(target,value)
    p.unlink();return True

def apply(root,expected_hash,reader=fetch,writer=atomic_write,*,channel=None):
    """Caller holds the installation exclusive lock after the GUI has exited."""
    root=Path(root).resolve()
    actual=channel_for(root)
    if channel is not None and actual!=channel:raise ValueError('Update channel changed')
    if recover(root):raise ValueError('Recovered interrupted update; check again')
    installed,m=check(root,reader,channel=actual)
    if m['manifest_hash']!=expected_hash:raise ValueError('Release changed after confirmation; check again')
    if installed>=m['revision']:return False
    payload={};total=0
    for name,digest in m['files'].items():
        safe(root,name)
        data=reader(BASE+m['commit']+'/'+name,MAX_FILE);total+=len(data)
        if len(data)>MAX_FILE or total>MAX_TOTAL or hashlib.sha256(data).hexdigest()!=digest:raise ValueError('Update integrity failed')
        compile(data,name,'exec');payload[name]=data
    payload[VERSION]=(str(m['revision'])+'\n').encode()
    before={};backup_total=0
    for name in payload:
        p=safe(root,name)
        if p.exists() and p.stat().st_size>MAX_FILE:raise ValueError('Backup file too large')
        data=p.read_bytes() if p.exists() else None
        backup_total+=len(data or b'')
        before[name]=base64.b64encode(data).decode() if data is not None else None
    if backup_total>MAX_TOTAL:raise ValueError('Backup too large')
    import shutil
    if shutil.disk_usage(root).free<3*(total+backup_total)+1024*1024:raise ValueError('Insufficient disk space')
    if channel_for(root)!=actual:raise ValueError('Update channel changed')
    pending=journal(root,PENDING);last=journal(root,BACKUP)
    atomic_write(pending,json.dumps(before).encode())
    try:
        for name,data in payload.items():writer(safe(root,name),data)
        os.replace(pending,last)
    except Exception:
        recover(root);raise
    return True
