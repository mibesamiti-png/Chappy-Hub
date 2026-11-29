"""Separate, pinned source-only development update channel."""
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
CHANNEL='chappy-work/foundation-20261129'
MANIFEST_URL=BASE+CHANNEL+'/foundation-update-manifest.json'
VERSION='foundation_version.txt'
PENDING='.foundation-update-pending.json'
BACKUP='.foundation-update-last.json'
MAX_FILE=2*1024*1024
MAX_TOTAL=8*1024*1024

def allowed(name):
    return name in ('dev_siwc_desktop.py','hub_foundation.py',VERSION) or bool(re.fullmatch(r'app/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py',name))

def safe(root,name):
    if not allowed(name):raise ValueError('Forbidden update path')
    p=root/name
    for part in [root,*p.parents,p]:reject_link(part)
    if not p.resolve().is_relative_to(root) or not p.parent.is_dir():raise ValueError('Unsafe update path')
    if p.exists() and not p.is_file():raise ValueError('Invalid update target')
    return p

def fetch(url,limit=MAX_FILE):
    if not url.startswith(BASE):raise ValueError('Forbidden update host')
    with build_opener(NoRedirect()).open(Request(url),timeout=10) as r:data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Update download too large')
    return data

def validate(m):
    if not isinstance(m,dict) or m.get('channel')!=CHANNEL or not re.fullmatch(r'[0-9a-f]{40}',m.get('commit','')):raise ValueError('Invalid update channel')
    if type(m.get('revision'))is not int or m['revision']<1:raise ValueError('Invalid revision')
    files=m.get('files')
    if not isinstance(files,dict) or not files or len(files)>100 or VERSION in files:raise ValueError('Invalid file list')
    seen=set()
    for name,digest in files.items():
        if not allowed(name) or name.casefold() in seen or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('Invalid file/hash')
        seen.add(name.casefold())
    if not isinstance(m.get('notes',''),str) or len(m.get('notes',''))>20000:raise ValueError('Invalid release notes')
    return m

def check(root,reader=fetch):
    raw=reader(MANIFEST_URL,MAX_FILE)
    m=validate(json.loads(raw));m['manifest_hash']=hashlib.sha256(raw).hexdigest()
    p=safe(Path(root).resolve(),VERSION)
    installed=int(p.read_text().strip()) if p.exists() else 0
    return installed,m

def journal(root,name):
    p=root/name;reject_link(p)
    if p.exists() and (not p.is_file() or p.stat().st_size>24*1024*1024):raise ValueError('Invalid journal')
    return p

def recover(root):
    root=Path(root).resolve();p=journal(root,PENDING)
    if not p.exists():return False
    before=json.loads(p.read_bytes())
    if not isinstance(before,dict) or not before or len(before)>101:raise ValueError('Invalid backup')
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

def apply(root,expected_hash,reader=fetch,writer=atomic_write):
    """Caller holds the installation exclusive lock after the GUI has exited."""
    root=Path(root).resolve()
    if recover(root):raise ValueError('Recovered interrupted update; check again')
    installed,m=check(root,reader)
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
    pending=journal(root,PENDING);last=journal(root,BACKUP)
    atomic_write(pending,json.dumps(before).encode())
    try:
        for name,data in payload.items():writer(safe(root,name),data)
        os.replace(pending,last)
    except Exception:
        recover(root);raise
    return True
