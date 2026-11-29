"""Fixed source-only integrated package, no credentials, histories or virtual environments."""
import argparse
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from build_foundation_package import FILES,ROOT
EXTRA=("hub_integrated.py","app/integrated_ui.py","app/deepseek_provider.py","app/gpt_collaboration_provider.py",
       "app/ai_collaboration.py","app/collaboration_ledger.py","app/collaboration_chats.py","dev_ai_collaboration_lab.py",
       "DEEPSEEK_COLLABORATION.md","INTEGRATED_GUIDE.md")
def build(output):
    names=FILES+EXTRA
    with ZipFile(output,"w",ZIP_DEFLATED) as z:
        for name in names:
            p=ROOT/name
            if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):raise ValueError(name)
            z.write(p,name)
    with ZipFile(output) as z:
        if set(z.namelist())!=set(names) or z.testzip():raise ValueError("invalid package")
        for name in names:
            if name.endswith(".py"):compile(z.read(name),name,"exec")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);build(p.parse_args().output)
