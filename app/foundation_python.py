"""Trusted fixed smoke runner only. AI code execution remains fail-closed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from app.siwc_protocol import ProtocolError

TRUSTED_SMOKE = "import json; print(json.dumps({'fixture':'chappy-python-smoke','sum':sum([1,2,3]),'ok':sum([1,2,3])==6}))"
LIBRARY_INSPECTION = """import json,sys,sysconfig
from pathlib import Path
from importlib.metadata import distributions
p=Path(sys.executable).resolve()
venv=p.parent.parent if p.parent.name.lower() in ('scripts','bin') else p.parent
site=str(venv/'Lib'/'site-packages') if (venv/'pyvenv.cfg').is_file() else sysconfig.get_path('purelib')
print(json.dumps({'python':sys.version.split()[0],'executable':str(p),'library_path':site,
 'libraries':sorted([{'name':d.metadata.get('Name',''),'version':d.version} for d in distributions(path=[site])],key=lambda d:d['name'].lower())}))
"""

def detect_python():
    found=[sys.executable]
    for name in ('python3','python'):
        p=shutil.which(name)
        if p and p not in found:found.append(p)
    return found

def trusted_smoke(python,approve,stop,timeout=15):
    return _fixed(python,['-c',TRUSTED_SMOKE],'TRUSTED PYTHON TEST',approve,stop,timeout)

def inspect_libraries(python,approve,stop,timeout=15):
    # Read installed metadata only; do not import third-party packages or execute .pth files.
    return _fixed(python,['-c',LIBRARY_INSPECTION],'PYTHON LIBRARY METADATA',approve,stop,timeout)

def create_venv(python,root,approve,stop,timeout=60):
    from app.foundation_projects import validate_root, reject_link
    root=validate_root(root);target=root/'.venv';reject_link(target)
    if target.exists():raise ProtocolError('既存の.venvは変更しません。別の新規プロジェクトを指定してください')
    return _fixed(python,['-m','venv','--without-pip',str(target)],'CREATE EMPTY VENV',approve,stop,timeout)

def _fixed(python,args,operation,approve,stop,timeout):
    python=Path(python).resolve()
    if not python.is_file():raise ProtocolError('Python実行ファイルがありません')
    if not approve(operation,{'python':str(python),'arguments':args,'timeout':timeout}):raise ProtocolError('実行は承認されませんでした')
    started=time.monotonic()
    # No project code, imports, PYTHONPATH or user startup. Fixed source only.
    with tempfile.TemporaryDirectory(prefix='chappy-trusted-') as cwd:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
            p=subprocess.Popen([str(python),'-I','-S',*args],cwd=cwd,stdin=subprocess.DEVNULL,stdout=out,stderr=err,**flags)
            reason='exit'
            try:
                while p.poll() is None:
                    if stop.wait(.05):reason='stopped';p.kill();break
                    if time.monotonic()-started>=timeout:reason='timeout';p.kill();break
                p.wait(timeout=5)
            finally:
                if p.poll() is None:p.kill();p.wait()
            out.seek(0);err.seek(0)
            return {'operation':operation,'exit_code':p.returncode,'seconds':time.monotonic()-started,'reason':reason,
                    'stdout':out.read(65536).decode('utf-8','replace'),'stderr':err.read(65536).decode('utf-8','replace')}

def execute_generated(*args,**kwargs):
    raise ProtocolError('AI生成コードの実行は無効です。実効的な隔離バックエンドの導入・検証が必要です')
