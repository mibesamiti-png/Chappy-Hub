"""Explicit, isolated GitHub write feasibility probe. Not a general write tool."""
import base64
import hashlib
import json
import os
import re
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError
from app.siwc_login import NoRedirect
from app.siwc_protocol import ProtocolError

OWNER="mibesamiti-png"
REPO="Chappy-Hub"
BRANCH="siwc-write-fixture-20261128"
PATH="tests/fixtures/siwc_github_write_probe.txt"
TOOL="create_or_update_file"
INITIAL="CHAPPY_WRITE_CREATED_V1\n"
UPDATED="CHAPPY_WRITE_UPDATED_V2\n"


def blob_sha(content):
    raw=content.encode("utf-8")
    return hashlib.sha1(("blob %d\0"%len(raw)).encode("ascii")+raw).hexdigest()


def read_fixture(token):
    """Independent official REST readback, fixed branch/path, no redirects."""
    url="https://api.github.com/repos/"+OWNER+"/"+REPO+"/contents/"+PATH+"?"+urlencode({"ref":BRANCH})
    req=Request(url,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
                            "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Chappy-Hub-write-probe"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=20) as response:
            raw=response.read(65537)
    except HTTPError as exc:
        if exc.code==404:
            return None
        raise ProtocolError("fixture read HTTP %d"%exc.code) from None
    except (URLError,OSError):
        raise ProtocolError("fixture read transport failed") from None
    try:
        if len(raw)>65536:
            raise ValueError()
        obj=json.loads(raw)
        if obj["type"]!="file" or obj["path"]!=PATH or obj["encoding"]!="base64":
            raise ValueError()
        content=base64.b64decode("".join(obj["content"].split()),validate=True).decode("utf-8")
        sha=obj["sha"]
        if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{40}",sha) or sha!=blob_sha(content):
            raise ValueError()
        return {"sha":sha,"content":content}
    except (ValueError,TypeError,KeyError,AttributeError):
        raise ProtocolError("unexpected fixture readback") from None


class FixtureWriteBridge:
    def __init__(self, mode):
        if mode not in ("create","update"):
            raise ProtocolError("invalid write mode")
        self.mode=mode
        self.content=INITIAL if mode=="create" else UPDATED
        self.bound=False
        self.used=False

    def bind(self,catalog):
        self.bound=False
        matches=[t for t in catalog if t.get("name")==TOOL]
        if len(matches)!=1:
            raise ProtocolError("write tool missing")
        schema=matches[0].get("inputSchema",{})
        expected={"owner","repo","branch","path","content","message","sha"}
        if schema.get("type")!="object" or not expected<=set(schema.get("properties",{})):
            raise ProtocolError("write schema changed")
        if not set(schema.get("required",[]))<=expected-{"sha"}:
            raise ProtocolError("unsupported write schema")
        self.bound=True

    def definition(self):
        if not self.bound:
            raise ProtocolError("write catalog not verified")
        return {"type":"namespace","name":"github","description":"Write only the approved test fixture.",
                "tools":[{"type":"function","name":"write_fixture","description":"Write the exact approved test text.",
                          "strict":True,"parameters":{"type":"object","properties":{"content":{"type":"string"}},
                          "required":["content"],"additionalProperties":False}}]}

    async def execute(self,call,invoke,approve,readback):
        if self.used or not self.bound:
            raise ProtocolError("write unavailable or already attempted")
        if (not isinstance(call,dict) or call.get("type")!="function_call"
                or call.get("namespace")!="github" or call.get("name")!="write_fixture"
                or call.get("status")!="completed"):
            raise ProtocolError("unapproved write function")
        cid=call.get("call_id")
        if not isinstance(cid,str) or not cid or len(cid)>64:
            raise ProtocolError("invalid call id")
        raw=call.get("arguments")
        if not isinstance(raw,str) or len(raw)>4096:
            raise ProtocolError("invalid arguments")
        def unique(pairs):
            result=dict(pairs)
            if len(result)!=len(pairs):
                raise ValueError()
            return result
        try:
            args=json.loads(raw,object_pairs_hook=unique)
        except ValueError:
            raise ProtocolError("invalid write arguments") from None
        if args!={"content":self.content}:
            raise ProtocolError("write must exactly match approved content")
        self.used=True
        before=await readback()
        actual={"owner":OWNER,"repo":REPO,"branch":BRANCH,"path":PATH,
                "content":self.content,"message":"SIWC isolated fixture "+self.mode}
        if self.mode=="create":
            if before is not None:
                raise ProtocolError("fixture already exists; refusing overwrite")
        else:
            if before!={"content":INITIAL,"sha":blob_sha(INITIAL)}:
                raise ProtocolError("fixture not in expected initial state")
            actual["sha"]=before["sha"]
        if approve(dict(actual)) is not True:
            raise ProtocolError("write not approved")
        result=await invoke(TOOL,actual)
        if not isinstance(result,dict) or result.get("isError") is True:
            raise ProtocolError("MCP write failed; inspect branch before retry")
        after=await readback()
        if after!={"content":self.content,"sha":blob_sha(self.content)}:
            raise ProtocolError("write readback mismatch; inspect branch before retry")
        return {"type":"function_call_output","call_id":cid,"output":
                json.dumps({"verified":True,"mode":self.mode,"blob_sha":after["sha"]})}


@asynccontextmanager
async def open_write_probe(executable,token,mode):
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    import anyio
    exe=Path(executable).resolve()
    if not exe.is_file() or not token:
        raise ProtocolError("official executable and explicit write token required")
    params=StdioServerParameters(command=str(exe),args=["stdio","--tools="+TOOL],
        env={"GITHUB_PERSONAL_ACCESS_TOKEN":token})
    bridge=FixtureWriteBridge(mode)
    with open(os.devnull,"w") as errlog:
        async with stdio_client(params,errlog=errlog) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=25)) as session:
                with anyio.fail_after(45):
                    await session.initialize()
                    catalog=await session.list_tools()
                if catalog.nextCursor or [t.name for t in catalog.tools]!=[TOOL]:
                    raise ProtocolError("unexpected write tool catalog")
                bridge.bind([t.model_dump(by_alias=True,mode="json") for t in catalog.tools])
                async def invoke(name,args):
                    return (await session.call_tool(name,args)).model_dump(by_alias=True,mode="json")
                yield bridge,invoke
