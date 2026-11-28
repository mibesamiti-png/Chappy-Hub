"""One explicitly approved live GPT write in a disposable branch."""
import argparse
import asyncio
import json
import time
from app.github_write_probe import open_write_probe,read_fixture,OWNER,REPO,BRANCH,PATH,INITIAL,UPDATED
from app.siwc_protocol import text_request,ProtocolError,has_plan_grant
from app.siwc_login import Session,list_models
from app.siwc_transport import infer_once
from dev_siwc_live_probe import WindowsVault
from dev_siwc_github_probe import prompt_github_token

async def run(session,model,catalog,exe,token,mode,report):
    async with open_write_probe(exe,token,mode) as (bridge,invoke):
        report["mcp"]=True
        # Preflight avoids spending an inference on the wrong fixture state.
        state=await asyncio.to_thread(read_fixture,token)
        if (mode=="create" and state is not None) or (mode=="update" and
                (state is None or state.get("content")!=INITIAL)):
            raise ProtocolError("fixture state not appropriate for selected mode")
        report["stage"]="inference"
        request=text_request(model,[{"role":"user","content":
            "Call github.write_fixture exactly once with content equal to this JSON string: "+
            json.dumps(bridge.content)+". Do not request any other operation."}],catalog)
        request["tools"]=[bridge.definition()]
        report["requests"]=1
        response=await asyncio.to_thread(infer_once,session,request)
        calls=[x for x in response["output"] if isinstance(x,dict) and x.get("type")=="function_call"]
        report["function_call_count"]=len(calls)
        if len(calls)!=1:
            raise ProtocolError("expected one function call")
        report["stage"]="write"
        async def readback():
            return await asyncio.to_thread(read_fixture,token)
        def approved(actual):
            return (actual["owner"],actual["repo"],actual["branch"],actual["path"],actual["content"])==(OWNER,REPO,BRANCH,PATH,bridge.content)
        result=await bridge.execute(calls[0],invoke,approved,readback)
        report["verified"]=json.loads(result["output"])["verified"]
        report["ok"]=report["verified"]
        report["stage"]="completed"


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mcp-exe",required=True)
    p.add_argument("--mode",choices=("create","update"),required=True)
    args=p.parse_args()
    report={"scope":"siwc_isolated_write_probe","mode":args.mode,"stage":"vault",
            "ok":False,"mcp":False,"requests":0,"verified":False}
    try:
        state=WindowsVault().load()
        if not state.get("session"):
            raise ProtocolError("sign in first")
        session=Session(**state["session"])
        if time.time()>=session.expires_at or not has_plan_grant(session.scope):
            raise ProtocolError("session expired; reauthorize explicitly")
        catalog=list_models(session)
        for i,m in enumerate(catalog,1):
            print("%d: %s (%s)"%(i,m["display_name"],m["slug"]))
        choice=input("Model number for ONE request (Enter to cancel): ").strip()
        if not choice.isdigit() or not 1<=int(choice)<=len(catalog):
            raise ProtocolError("cancelled or invalid selection")
        model=catalog[int(choice)-1]["slug"]
        report["model"]=model
        print("WRITE: "+OWNER+"/"+REPO+" "+BRANCH+" "+PATH)
        print("Mode: "+args.mode+"; exact content: "+repr(INITIAL if args.mode=="create" else UPDATED))
        print("This creates one real commit on the isolated branch only. No PR or merge.")
        if input("Approve this exact write? [y/N] ").strip().lower()!="y":
            raise ProtocolError("cancelled")
        report["stage"]="github_token"
        token=prompt_github_token()
        report["stage"]="mcp_start"
        asyncio.run(run(session,model,catalog,args.mcp_exe,token,args.mode,report))
    except ProtocolError as exc:
        report.update(ok=False,error=str(exc))
    except (KeyboardInterrupt,EOFError):
        report.update(ok=False,error="cancelled")
    except Exception:
        report.update(ok=False,error="unexpected write probe failure")
    print(json.dumps(report,indent=2))
    return 0 if report["ok"] else 1

if __name__=="__main__":
    raise SystemExit(main())
