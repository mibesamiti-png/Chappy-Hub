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

def detect_python():
    found=[sys.executable]
    for name in ('python3','python'):
        p=shutil.which(name)
        if p and p not in found:found.append(p)
    return found

def trusted_smoke(python,approve,stop,timeout=15):
    python=Path(python).resolve()
    if not python.is_file():raise ProtocolError('Python実行ファイルがありません')
    if not approve('TRUSTED PYTHON TEST',{'python':str(python),'source':TRUSTED_SMOKE,'timeout':timeout}):raise ProtocolError('実行は承認されませんでした')
    started=time.monotonic()
    # No project code, imports, PYTHONPATH or user startup. Fixed source only.
    with tempfile.TemporaryDirectory(prefix='chappy-trusted-') as cwd:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
            p=subprocess.Popen([str(python),'-I','-S','-c',TRUSTED_SMOKE],cwd=cwd,stdin=subprocess.DEVNULL,stdout=out,stderr=err,**flags)
            reason='exit'
            try:
                while p.poll() is None:
                    if stop.wait(.05):reason='stopped';p.kill();break
                    if time.monotonic()-started>=timeout:reason='timeout';p.kill();break
                p.wait(timeout=5)
            finally:
                if p.poll() is None:p.kill();p.wait()
            out.seek(0);err.seek(0)
            return {'exit_code':p.returncode,'seconds':time.monotonic()-started,'reason':reason,
                    'stdout':out.read(65536).decode('utf-8','replace'),'stderr':err.read(65536).decode('utf-8','replace')}

def execute_generated(*args,**kwargs):
    raise ProtocolError('AI生成コードの実行は無効です。実効的な隔離バックエンドの導入・検証が必要です')
