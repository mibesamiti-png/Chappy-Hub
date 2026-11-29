"""Fixed, offline-by-default local validation for the integrated candidate.
Run only a trusted source checkout/package. This is not an untrusted code sandbox.
Never uses real provider credentials or project folders.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parent
SUITES=("dev_deepseek_test","dev_foundation_test","dev_github_mcp_bridge_test",
        "dev_github_mcp_repository_test","dev_github_project_write_test")
LEGACY_ONLY={
    "dev_foundation_test.UpdateTests.test_development_manifest_matches_checked_in_sources",
    "dev_foundation_test.UpdateTests.test_foundation_package_excludes_experiments_and_runtime",
}
MAX_SECONDS=180

def source_identity():
    from build_integrated_package import package_names
    digest=hashlib.sha256();files={}
    for name in sorted(package_names()):
        p=ROOT/name
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):
            raise ValueError("missing or unsafe package member: "+name)
        data=p.read_bytes()
        # Git checkout line ending conversion must not obscure equivalent Python source.
        if name.endswith((".py",".md",".txt",".cmd")):data=data.replace(b"\r\n",b"\n")
        value=hashlib.sha256(data).hexdigest()
        files[name]=value;digest.update((name+"\0"+value+"\n").encode())
    return {"package_sha256":digest.hexdigest(),"file_count":len(files),
            "revision":(ROOT/"integrated_version.txt").read_text().strip()}

def flatten(suite):
    for test in suite:
        if isinstance(test,unittest.TestSuite):yield from flatten(test)
        else:yield test

def worker(name):
    tests=list(flatten(unittest.defaultTestLoader.loadTestsFromName(name)))
    excluded=[x.id() for x in tests if x.id() in LEGACY_ONLY]
    selected=[x for x in tests if x.id() not in LEGACY_ONLY]
    log=io.StringIO()
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.TestSuite(selected))
    skipped=[{"test":x.id(),"reason":reason} for x,reason in result.skipped]
    bad=[{"test":x.id(),"trace":trace[-6000:]} for x,trace in result.failures+result.errors]
    return {"suite":name,"run":result.testsRun,"passed":result.testsRun-len(result.skipped)-len(result.failures)-len(result.errors)-len(result.expectedFailures)-len(result.unexpectedSuccesses),
            "failures":len(result.failures),"errors":len(result.errors),"skipped":skipped,
            "expected_failures":len(result.expectedFailures),"unexpected_successes":len(result.unexpectedSuccesses),
            "excluded_legacy":excluded,"details":bad,
            "status":"PASS" if result.wasSuccessful() and result.testsRun>len(result.skipped) else "FAIL"}

def clean_env(tmp,docker_image=None):
    allowed={"SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","LANG","LC_ALL"}
    env={k:v for k,v in os.environ.items() if k.upper() in allowed}
    home=str(tmp/"home");Path(home).mkdir(exist_ok=True)
    env.update(HOME=home,USERPROFILE=home,LOCALAPPDATA=home,APPDATA=home,
               TMP=str(tmp),TEMP=str(tmp),TMPDIR=str(tmp),PYTHONUTF8="1",PYTHONIOENCODING="utf-8")
    if docker_image:env["CHAPPY_DOCKER_TEST_IMAGE"]=docker_image
    return env

def run_suite(name,tmp,docker_image=None):
    env=clean_env(tmp,docker_image)
    started=time.monotonic()
    try:
        p=subprocess.run([sys.executable,"-I","-B",str(ROOT/"local_validation.py"),"--worker",name],
            cwd=tmp,env=env,stdin=subprocess.DEVNULL,capture_output=True,
            timeout=MAX_SECONDS,encoding="utf-8",errors="replace")
        try:result=json.loads(p.stdout)
        except ValueError:raise ValueError("worker returned invalid JSON")
        if p.returncode or result.get("suite")!=name:raise ValueError("worker failed")
        # Temporary paths only; no machine/user paths in ordinary evidence.
        result=json.loads(json.dumps(result,ensure_ascii=False).replace(str(tmp).replace("\\","\\\\"),"<fixture>"))
        result["seconds"]=round(time.monotonic()-started,2)
        return result
    except subprocess.TimeoutExpired:return {"suite":name,"status":"TIMEOUT","seconds":MAX_SECONDS}
    except (OSError,ValueError):return {"suite":name,"status":"ERROR","reason":"worker launch/output failure"}

def validate_local(docker_image=None,progress=lambda _:None):
    if docker_image and not re.fullmatch(r"sha256:[0-9a-f]{64}",docker_image):
        raise ValueError("Docker image must be a trusted local sha256 image ID")
    identity=source_identity()
    rows=[]
    with tempfile.TemporaryDirectory(prefix="chappy-local-validation-") as tmp:
        for name in SUITES:
            progress(name)
            rows.append(run_suite(name,Path(tmp),docker_image))
    same=source_identity()==identity
    # A skipped Docker fixture is never represented as an actual isolation pass.
    docker_id="dev_deepseek_test.IsolatedPythonTests.test_real_isolation"
    docker_row=next((x for x in rows if x["suite"]=="dev_deepseek_test"),{})
    docker_ok=(bool(docker_image) and docker_row.get("status")=="PASS" and
               not any(x["test"]==docker_id for x in docker_row.get("skipped",[])))
    return {"schema":"chappy-local-validation-v1","source":identity,"source_unchanged":same,
            "python":platform.python_version(),"os":platform.system(),"architecture":platform.machine(),
            "status":"PASS_WITH_LIMITATIONS" if same and all(x["status"]=="PASS" for x in rows) else "FAIL",
            "suites":rows,"total_run":sum(x.get("run",0) for x in rows),
            "total_passed":sum(x.get("passed",0) for x in rows),
            "total_skipped":sum(len(x.get("skipped",[])) for x in rows),
            "not_tested":{"live_gpt":True,"live_deepseek":True,"live_github":True,
                "live_update_restart":True,"automatic_debug":True,"docker_isolation":not docker_ok},
            "docker_fixture":"PASS" if docker_ok else "NOT_VERIFIED",
            "note":"Fixed synthetic tests only; local self-reported evidence, not independent CI or release authorization."}

def copy_report(text):
    if os.name!="nt":return False
    try:
        import tkinter as tk
        root=tk.Tk();root.withdraw()
        root.clipboard_clear();root.clipboard_append(text);root.update();root.destroy()
        return True
    except Exception:return False

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--copy",action="store_true")
    p.add_argument("--docker-image")
    p.add_argument("--worker",choices=SUITES,help=argparse.SUPPRESS)
    args=p.parse_args()
    if args.worker:
        # -I removes the script directory: explicitly add only the trusted checkout.
        sys.path.insert(0,str(ROOT))
        print(json.dumps(worker(args.worker),ensure_ascii=True))
        return 0
    from hub_launch import exclusive,BusyError
    try:
        with exclusive(ROOT):
            report=validate_local(args.docker_image,progress=lambda name:print("TEST "+name,file=sys.stderr,flush=True))
    except (OSError,ValueError,BusyError) as exc:
        report={"schema":"chappy-local-validation-v1","status":"ERROR","reason":str(exc)}
    text=json.dumps(report,ensure_ascii=True,indent=2)
    print(text,flush=True)
    if args.copy:print("CLIPBOARD: "+("OK" if copy_report(text) else "FAILED - copy JSON above"),file=sys.stderr)
    return 0 if report["status"]=="PASS_WITH_LIMITATIONS" else 1

if __name__=="__main__":raise SystemExit(main())
