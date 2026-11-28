"""Read existing public PR, issue listing, and known CI run via actual MCP."""
import asyncio
import json
import os
import sys
from app.github_repository_tools import open_repository_tools

async def main():
    owner,repo=os.environ["GITHUB_REPOSITORY"].split("/")
    if (owner,repo)!=("mibesamiti-png","Chappy-Hub"):
        raise RuntimeError("fixture repository mismatch")
    cases=[
        ("get_pull_request",{"number":8},"App-wide bug audit"),
        ("list_issues",{},None),
        ("get_workflow_run",{"run_id":46122221560},"46122221560"),
    ]
    async with open_repository_tools(sys.argv[1],owner,repo,os.environ["GITHUB_PERSONAL_ACCESS_TOKEN"]) as (bridge,invoke):
        for i,(name,args,marker) in enumerate(cases):
            result=await bridge.execute({"type":"function_call","namespace":"github","name":name,
                "status":"completed","call_id":str(i),"arguments":json.dumps(args)},
                invoke,lambda _,actual: actual["owner"]==owner and actual["repo"]==repo)
            parts=json.loads(result["output"])["content"]
            if marker and not any(marker in part for part in parts):
                raise RuntimeError("expected metadata marker missing: "+name)
            if not parts:
                raise RuntimeError("empty metadata: "+name)
            print("Official GitHub MCP "+name+": PASS")

if __name__=="__main__":
    asyncio.run(main())
