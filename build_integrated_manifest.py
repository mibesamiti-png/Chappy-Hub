"""Generate a manifest for a separately verified integrated source commit.
Run in a checkout of that exact commit. Publication is a separate reviewed step."""
import argparse
import hashlib
import json
from pathlib import Path
from app.integrated_update import CHANNEL,ACCEPTANCE_CHANNEL,UPDATE_FILES,validate

def manifest(root,commit,revision,notes,*,channel=CHANNEL):
    if channel not in (CHANNEL,ACCEPTANCE_CHANNEL):raise ValueError("unsupported channel")
    if channel==ACCEPTANCE_CHANNEL:
        # Hash exact Git bytes rather than Windows checkout line endings. No publish.
        import re,subprocess
        if not re.fullmatch(r"[0-9a-f]{40}",commit):raise ValueError("invalid pinned commit")
        files={n:hashlib.sha256(subprocess.check_output(["git","show",commit+":"+n],cwd=root)).hexdigest() for n in UPDATE_FILES}
    else:
        files={n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in UPDATE_FILES}
    return validate({"channel":channel,"commit":commit,"revision":revision,"notes":notes,"files":files},channel=channel)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("commit");p.add_argument("revision",type=int)
    p.add_argument("notes");p.add_argument("--acceptance-updates",action="store_true");args=p.parse_args()
    print(json.dumps(manifest(Path(__file__).resolve().parent,args.commit,args.revision,args.notes,
        channel=ACCEPTANCE_CHANNEL if args.acceptance_updates else CHANNEL),ensure_ascii=False,indent=2))
