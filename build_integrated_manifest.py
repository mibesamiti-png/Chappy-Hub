"""Generate a manifest for a separately verified integrated source commit.
Run in a checkout of that exact commit. Publication is a separate reviewed step."""
import argparse
import hashlib
import json
from pathlib import Path
from app.integrated_update import CHANNEL,UPDATE_FILES,validate

def manifest(root,commit,revision,notes):
    m={"channel":CHANNEL,"commit":commit,"revision":revision,"notes":notes,
       "files":{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in UPDATE_FILES}}
    return validate(m)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("commit");p.add_argument("revision",type=int)
    p.add_argument("notes");args=p.parse_args()
    print(json.dumps(manifest(Path(__file__).resolve().parent,args.commit,args.revision,args.notes),ensure_ascii=False,indent=2))
