"""Build only the direct SIWC foundation; exclude runtime data and parked experiments."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
FILES=(
    'run_foundation.cmd','hub_foundation.py','dev_siwc_desktop.py','dev_siwc_live_probe.py',
    'foundation_update_helper.py','foundation_version.txt','foundation-update-manifest.json',
    'hub_launch.py','hub_update.py','hub_update_transaction.py','app/__init__.py',
    'app/siwc_protocol.py','app/siwc_login.py','app/siwc_transport.py','app/siwc_desktop_core.py',
    'app/github_mcp_bridge.py','app/github_repository_tools.py','app/github_project_write_tools.py',
    'app/foundation_store.py','app/foundation_conversations.py','app/foundation_projects.py',
    'app/foundation_python.py','app/foundation_runtime.py','app/foundation_interfaces.py',
    'app/foundation_update.py','app/foundation_ui.py','requirements-foundation.txt',
    'FOUNDATION_GUIDE.md','FOUNDATION_STATUS.md',
)

def build(root,output):
    from app.foundation_projects import reject_link
    root=Path(root).resolve();output=Path(output)
    for name in FILES:
        p=root/name
        for component in [p,*p.parents]:reject_link(component)
        if not p.is_file() or not p.resolve().is_relative_to(root):raise ValueError('Missing or unsafe source: '+name)
    with ZipFile(output,'w',ZIP_DEFLATED) as archive:
        for name in FILES:archive.write(root/name,name)
    with ZipFile(output) as archive:
        if set(archive.namelist())!=set(FILES) or archive.testzip() is not None:raise ValueError('Invalid package')
    return output

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);args=p.parse_args();print(build(ROOT,args.output))
