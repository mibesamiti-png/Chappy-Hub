"""Deterministic non-installable review archive; never a release/updater.
Public tracked sources only. No runtime data, credentials or test output.
"""
import argparse
import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path
from bundle_hlt import ROOT, unsigned_rcv01_review_source

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def canonical(value):
    return (json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode("ascii")

def git(*args,root=ROOT):
    return subprocess.check_output(["git",*args],cwd=root)

def committed(path):
    raw=git("show","HEAD:"+path)
    if (ROOT/path).read_text(encoding="utf-8")!=raw.decode("utf-8").replace("\r\n","\n"):
        raise ValueError("RCV_REVIEW_WORKTREE_CHANGED:"+path)
    return raw

def entries(lab):
    if git("status","--porcelain","--untracked-files=no"):
        raise ValueError("RCV_REVIEW_TRACKED_CHANGES")
    baseline=committed("integrated-update-manifest.json")
    release=json.loads(baseline)
    names=release["files"]
    if release["revision"]!=37 or len(names)!=21 or "app/integrated_ui.py" not in names:
        raise ValueError("RCV_REVIEW_BASELINE_SCOPE")
    data={}
    for name,expected in sorted(names.items()):
        if not (name.startswith("app/") or name in ("dev_siwc_desktop.py","dev_ai_collaboration_lab.py")) or ".." in Path(name).parts:
            raise ValueError("RCV_REVIEW_PATH")
        raw=committed(name)
        if name=="app/integrated_ui.py":
            candidate=unsigned_rcv01_review_source().encode("utf-8")
            if candidate==raw:raise ValueError("RCV_REVIEW_NO_CANDIDATE")
            raw=candidate
        elif sha(raw)!=expected:
            raise ValueError("RCV_REVIEW_BASELINE_HASH:"+name)
        data["review_source/"+name+".txt"]=raw
    data["release_reference.json.txt"]=baseline
    meta=dict(schema=1,scope="RCV01_UNSIGNED_SOURCE_REVIEW_ONLY",
        installable=False,authority="NOT_ESTABLISHED",provider_egress="NOT_AUTHORIZED",
        hub_sha=git("rev-parse","HEAD").decode().strip(),
        lab_sha=git("rev-parse","HEAD",root=lab).decode().strip(),
        baseline_revision=release["revision"],baseline_commit=release["commit"],
        files={name:sha(raw) for name,raw in sorted(data.items())})
    data["review_manifest.json"]=canonical(meta)
    return data

def archive(data):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:
        for name,raw in sorted(data.items()):
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0))
            info.create_system=3;info.external_attr=0o100644<<16
            z.writestr(info,raw)
    return buf.getvalue()

def verify(raw,expected):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.namelist()!=sorted(expected) or any(z.read(n)!=v for n,v in expected.items()):
            raise ValueError("RCV_REVIEW_ARCHIVE_MISMATCH")
        meta=json.loads(z.read("review_manifest.json"))
        if meta["installable"] is not False or meta["authority"]!="NOT_ESTABLISHED":
            raise ValueError("RCV_REVIEW_AUTHORITY")
        if meta["files"]!={n:sha(v) for n,v in expected.items() if n!="review_manifest.json"}:
            raise ValueError("RCV_REVIEW_DIGESTS")

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);p.add_argument("--lab",type=Path,required=True)
    args=p.parse_args();out=args.out.resolve();lab=args.lab.resolve()
    if out==ROOT or ROOT in out.parents:raise ValueError("RCV_REVIEW_OUTPUT_INSIDE_CHECKOUT")
    data=entries(lab);raw=archive(data)
    if raw!=archive(entries(lab)):raise ValueError("RCV_REVIEW_NOT_DETERMINISTIC")
    verify(raw,data)
    bad=dict(data);bad["release_reference.json.txt"]+=b"tampered"
    try:verify(archive(bad),data)
    except ValueError:pass
    else:raise ValueError("RCV_REVIEW_TAMPER_ACCEPTED")
    with out.open("xb") as stream:stream.write(raw)
    verify(out.read_bytes(),data)
    print("RCV01_HUB_SOURCE_REVIEW PASS",sha(raw),len(data),"non-installable")

if __name__=="__main__":main()
