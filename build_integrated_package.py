"""Fixed source-only integrated package, no credentials, histories or virtual environments."""
import argparse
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

def build(output,*,acceptance_updates=False):
    from app.integrated_update import ACCEPTANCE_MARKER,ACCEPTANCE_MARKER_BYTES
    names=package_names()
    with ZipFile(output,"w",ZIP_DEFLATED) as z:
        for name in names:
            p=ROOT/name
            if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):raise ValueError(name)
            z.write(p,name)
        if acceptance_updates:z.writestr(ACCEPTANCE_MARKER,ACCEPTANCE_MARKER_BYTES)
    with ZipFile(output) as z:
        expected=set(names)|({ACCEPTANCE_MARKER} if acceptance_updates else set())
        if set(z.namelist())!=expected or z.testzip():raise ValueError("invalid package")
        for name in names:
            if name.endswith(".py"):compile(z.read(name),name,"exec")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--acceptance-updates",action="store_true")
    args=p.parse_args();build(args.output,acceptance_updates=args.acceptance_updates)
