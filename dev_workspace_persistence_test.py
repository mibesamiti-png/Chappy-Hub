"""H11: actual Windows DPAPI and independent Workspace processes, no provider."""
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from build_integrated_package import build

@unittest.skipUnless(sys.platform=="win32","native Windows DPAPI")
class WorkspacePersistenceTests(unittest.TestCase):
    def test_installed_multifile_backup_reopen_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();install=base/"installed";archive=base/"candidate.zip"
            build(archive)
            with zipfile.ZipFile(archive) as z:z.extractall(install)
            env=dict(os.environ,LOCALAPPDATA=str(base/"private-appdata"))
            script=r"""
import sys,os,json,hashlib
from pathlib import Path
install=Path(sys.argv[1]);phase=sys.argv[2];base=install.parent
assert Path(os.environ["LOCALAPPDATA"]).is_relative_to(base)
sys.path.insert(0,str(install))
def audit(event,args):
    if event.startswith("socket.") or event in ("subprocess.Popen","os.startfile"):
        raise AssertionError("external operation forbidden")
sys.addaudithook(audit)
from dev_siwc_live_probe import WindowsVault
from app.foundation_store import Store
from app.foundation_projects import Workspace,LocalTools,register_project
from app.siwc_protocol import ProtocolError
vault=WindowsVault();vault.path=vault.path.parent/"integrated-conversations.dpapi"
store=Store(vault);root=base/"project"
original={"src/addon.py":b"# original\r\nvalue=1\r\n",
    "settings.json":'{"label":"日本語","value":1}\r\n'.encode("utf-8")}
changes={"src/addon.py":"value=10\n","settings.json":'{"label":"日本語","value":10}\n',
    "src/validation.py":"assert 2+3+5==10\n"}
def snapshot():
    return {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob("*") if p.is_file()}
if phase=="seed":
    root.mkdir();(root/"src").mkdir()
    for name,raw in original.items():(root/name).write_bytes(raw)
    pid=register_project(store,root,"fixture")
    store.change(lambda s:s["projects"][pid]["permissions"].update(send_files=True,write=True))
    local=LocalTools(Workspace(root,store,pid),{"send_files":True,"write":True},registered=True)
    bids=[]
    for name,content in changes.items():
        out=local.execute({"name":"local_write","arguments":json.dumps({"path":name,"content":content}),"call_id":name},lambda *_:True)
        bids.append(json.loads(out["output"])["untrusted_local_data"])
    assert snapshot()=={k:v.encode() for k,v in changes.items()}
    assert len(store.read()["file_backups"])==3
    assert b"# original" not in vault.path.read_bytes()
    (base/"receipt.json").write_text(json.dumps({"pid":pid,"bids":bids}),encoding="utf-8")
    print("H11_DPAPI_WORKSPACE_SEED PASS three exact changed files",flush=True)
else:
    receipt=json.loads((base/"receipt.json").read_text(encoding="utf-8"))
    w=Workspace(root,store,receipt["pid"]);bids=receipt["bids"]
    if phase=="restore":
        assert snapshot()=={k:v.encode() for k,v in changes.items()}
        assert len(store.read()["file_backups"])==3
        for bid in reversed(bids):w.undo(bid,lambda *_:True)
        assert snapshot()==original
        print("H11_DPAPI_WORKSPACE_RESTORE PASS original CRLF UTF8 exact new file removed",flush=True)
    else:
        assert phase=="reopen" and snapshot()==original
        rows=store.read()["file_backups"]
        assert all(rows[bid]["undone"] for bid in bids)
        for bid in bids:
            try:w.undo(bid,lambda *_:True)
            except ProtocolError:pass
            else:raise AssertionError("restore replay accepted")
        assert snapshot()==original
        print("H11_DPAPI_WORKSPACE_REOPEN PASS three receipts no replay",flush=True)
"""
            for phase,marker in (("seed","H11_DPAPI_WORKSPACE_SEED PASS"),
                ("restore","H11_DPAPI_WORKSPACE_RESTORE PASS"),("reopen","H11_DPAPI_WORKSPACE_REOPEN PASS")):
                result=subprocess.run([sys.executable,"-I","-B","-c",script,str(install),phase],cwd=install,
                    env=env,capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn(marker,result.stdout)
                print(result.stdout.strip())
