"""Fixed source-only integrated package, no credentials, histories or virtual environments."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from build_foundation_package import FILES,ROOT
EXTRA=("app/hlt_local.py","app/hlt_desktop.py","scripts/bundle_hlt.py","HLT_LOCAL_CONTRACT.md","HLT_ROADMAP.md","hub_integrated.py","app/integrated_ui.py","app/deepseek_provider.py","app/gpt_collaboration_provider.py",
       "app/ai_collaboration.py","app/collaboration_ledger.py","app/collaboration_chats.py","dev_ai_collaboration_lab.py",
       "DEEPSEEK_COLLABORATION.md","INTEGRATED_GUIDE.md","app/integrated_update.py",
       "integrated_update_helper.py","integrated_version.txt","run_integrated.cmd","run_acceptance_candidate.cmd",
       "build_foundation_package.py","build_integrated_package.py","local_validation.py","run_local_validation.cmd",
       "dev_foundation_test.py","dev_deepseek_test.py","dev_github_mcp_bridge_test.py",
       "dev_github_mcp_repository_test.py","dev_github_project_write_test.py")
def package_names():
    # A separate installation: do not ship the old updater entry or manifest.
    excluded={"run_foundation.cmd","hub_foundation.py","foundation_update_helper.py",
              "foundation_version.txt","foundation-update-manifest.json"}
    return tuple(name for name in FILES if name not in excluded)+EXTRA

def build(output,*,acceptance_updates=False,acceptance_manifest=None):
    from app.integrated_update import (ACCEPTANCE_MARKER,ACCEPTANCE_MARKER_BYTES,
        ACCEPTANCE_CHANNEL,UPDATE_FILES,VERSION,validate)
    if acceptance_updates!=(acceptance_manifest is not None):
        raise ValueError('Candidate package requires its matching manifest')
    payload={}
    if acceptance_updates:
        m=validate(acceptance_manifest,channel=ACCEPTANCE_CHANNEL)
        # Exact published bytes, allowing only checkout CRLF conversion that
        # independently matches the published digest. Never relabel different code.
        for name in UPDATE_FILES:
            path=ROOT/name
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):raise ValueError(name)
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=m['files'][name]:raw=raw.replace(b'\r\n',b'\n')
            if hashlib.sha256(raw).hexdigest()!=m['files'][name]:raise ValueError('Candidate manifest mismatch: '+name)
            payload[name]=raw
        payload[VERSION]=(str(m['revision'])+'\n').encode('ascii')
    names=package_names()
    with ZipFile(output,"w",ZIP_DEFLATED) as z:
        for name in names:
            p=ROOT/name
            if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):raise ValueError(name)
            if name in payload:z.writestr(name,payload[name])
            else:z.write(p,name)
        if acceptance_updates:z.writestr(ACCEPTANCE_MARKER,ACCEPTANCE_MARKER_BYTES)
    with ZipFile(output) as z:
        expected=set(names)|({ACCEPTANCE_MARKER} if acceptance_updates else set())
        if set(z.namelist())!=expected or z.testzip():raise ValueError("invalid package")
        for name in names:
            if name.endswith(".py"):compile(z.read(name),name,"exec")
        if acceptance_updates:
            if z.read(VERSION)!=payload[VERSION] or any(hashlib.sha256(z.read(n)).hexdigest()!=m["files"][n] for n in UPDATE_FILES):
                raise ValueError("Candidate ZIP revision or content mismatch")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--acceptance-updates",action="store_true")
    p.add_argument("--acceptance-manifest",type=Path)
    args=p.parse_args();build(args.output,acceptance_updates=args.acceptance_updates,
        acceptance_manifest=json.loads(args.acceptance_manifest.read_bytes()) if args.acceptance_manifest else None)
