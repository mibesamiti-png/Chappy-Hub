"""Opt-in project writes: existing work branch, one file or draft PR per approval."""
import base64
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import quote,urlencode
from urllib.request import Request,build_opener
from urllib.error import HTTPError,URLError
from contextlib import asynccontextmanager
from datetime import timedelta
from app.siwc_login import NoRedirect
from app.siwc_protocol import ProtocolError

NAMES={"write_project_file":"create_or_update_file","create_draft_pr":"create_pull_request"}
FILE_KEYS={"owner","repo","branch","path","content","message","sha"}
PR_KEYS={"owner","repo","head","base","title","body","draft"}
def blob_sha(content):
    raw=content.encode("utf-8")
    return hashlib.sha1(("blob %d\0"%len(raw)).encode()+raw).hexdigest()

WRITE_HOLDS="github_project_write_holds_v1"

class ProjectWriteTools:
    def __init__(self,owner,repo,branch,base="main",*,store=None):
        for value in (owner,repo):
            if not re.fullmatch(r"[A-Za-z0-9_.-]+",value) or value in (".",".."):
                raise ProtocolError("invalid repository")
        if not re.fullmatch(r"chappy-work/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*",branch):
            raise ProtocolError("write branch must be chappy-work/<name>")
        if not re.fullmatch(r"[A-Za-z0-9_./-]+",base) or ".." in base or base==branch:
            raise ProtocolError("invalid PR base")
        self.owner,self.repo,self.branch,self.base=owner,repo,branch,base
        self.used=set();self.bound=False
        self._executing=False;self._write_uncertain=False
        self.store=store
        self.scope=owner.lower()+"/"+repo.lower()+":"+branch
        self._intent=None

    def _assert_clear(self):
        if self.store is not None:
            rows=self.store.read().get(WRITE_HOLDS,{})
            if not isinstance(rows,dict) or self.scope in rows:
                raise ProtocolError("saved GitHub write outcome uncertain; inspect branch before further writes")

    def _reserve_write(self,name,actual):
        # Save before dispatch; an interruption at this boundary is uncertain,
        # even if transport was never reached. No authority survives restart.
        self._write_uncertain=True
        if self.store is None:return
        from uuid import uuid4
        intent={"schema":1,"id":uuid4().hex,"operation":name,
            "scope":self.scope,"state":"OUTCOME_UNVERIFIED",
            "request_sha256":hashlib.sha256(json.dumps(actual,sort_keys=True,
                ensure_ascii=True,separators=(",",":")).encode("ascii")).hexdigest()}
        def reserve(state):
            rows=state.setdefault(WRITE_HOLDS,{})
            if not isinstance(rows,dict) or self.scope in rows:
                raise ProtocolError("saved GitHub write outcome uncertain; inspect branch")
            rows[self.scope]=intent
        self.store.change(reserve)
        if self.store.read().get(WRITE_HOLDS,{}).get(self.scope)!=intent:
            raise ProtocolError("GitHub write intent readback failed")
        self._intent=intent

    def _settle_write(self):
        if self.store is not None:
            def settle(state):
                rows=state.get(WRITE_HOLDS,{})
                if self._intent is None or rows.get(self.scope)!=self._intent:
                    raise ProtocolError("GitHub write intent changed")
                del rows[self.scope]
            self.store.change(settle)
            self._assert_clear()
            self._intent=None
        self._write_uncertain=False

    def bind(self,catalog):
        self.bound=False
        for name,keys,optional in [("create_or_update_file",FILE_KEYS,{"sha"}),
                                  ("create_pull_request",PR_KEYS,{"body","draft"})]:
            matches=[t for t in catalog if t.get("name")==name]
            if len(matches)!=1:raise ProtocolError("write tool missing")
            schema=matches[0].get("inputSchema",{})
            if (schema.get("type")!="object" or not keys<=set(schema.get("properties",{}))
                    or not set(schema.get("required",[]))<=keys-optional):
                raise ProtocolError("write tool schema changed")
        self.bound=True
    def definition(self):
        if not self.bound:raise ProtocolError("write catalog not verified")
        tools=[]
        for name,desc,fields in [
            ("write_project_file","Create or replace one UTF-8 text file in the approved work branch. Supply full text.",["path","content","message"]),
            ("create_draft_pr","Create a draft pull request from the approved work branch to the chosen base. No merge.",["title","body"])]:
            tools.append({"type":"function","name":name,"description":desc,"strict":True,
                "parameters":{"type":"object","properties":{k:{"type":"string"} for k in fields},
                              "required":fields,"additionalProperties":False}})
        return {"type":"namespace","name":"github","description":"Explicitly approved work branch writes","tools":tools}
    async def execute(self,call,invoke,approve):
        # One mutation admission per bridge; no new call ID can bypass a
        # dispatched write whose remote outcome was not independently verified.
        if self._write_uncertain:raise ProtocolError("write outcome uncertain; inspect branch before any further write")
        if self._executing:raise ProtocolError("write already in progress")
        self._executing=True
        try:
            self._assert_clear()
            return await self._execute(call,invoke,approve)
        finally:
            self._executing=False

    async def _execute(self,call,invoke,approve):
        if not self.bound or not isinstance(call,dict) or call.get("type")!="function_call" or call.get("namespace")!="github" or call.get("status")!="completed":
            raise ProtocolError("unapproved write function")
        name,cid=call.get("name"),call.get("call_id")
        if not isinstance(name,str) or name not in NAMES or not isinstance(cid,str) or not cid or len(cid)>64 or cid in self.used:
            raise ProtocolError("invalid write call")
        raw=call.get("arguments")
        if not isinstance(raw,str) or len(raw)>40000:raise ProtocolError("write argument limit")
        def unique(pairs):
            d=dict(pairs)
            if len(d)!=len(pairs):raise ValueError()
            return d
        try:args=json.loads(raw,object_pairs_hook=unique)
        except ValueError:raise ProtocolError("invalid write arguments") from None
        keys={"path","content","message"} if name=="write_project_file" else {"title","body"}
        if not isinstance(args,dict) or set(args)!=keys or any(not isinstance(v,str) for v in args.values()):
            raise ProtocolError("invalid write arguments")
        self.used.add(cid)
        if name=="write_project_file":
            path=args["path"]
            if (not path or len(path)>512 or "\\" in path or any(ord(c)<32 for c in path)
                    or any(p in ("",".","..") for p in path.split("/"))
                    or path.split("/")[0].lower() in (".github",".git")
                    or any(p.lower() in (".env",".gitmodules") for p in path.split("/"))):
                raise ProtocolError("restricted or invalid path")
            if len(args["content"].encode("utf-8"))>16384 or "\x00" in args["content"] or not args["message"].strip() or len(args["message"])>200:
                raise ProtocolError("invalid file content or commit message")
            from copy import deepcopy
            before=deepcopy(await invoke("read_before",{"path":path}))
            actual={"owner":self.owner,"repo":self.repo,"branch":self.branch,**args}
            if before is not None:actual["sha"]=before["sha"]
            if not approve("WRITE FILE",dict(actual)):raise ProtocolError("write not approved")
            if await invoke("read_before",{"path":path})!=before:
                raise ProtocolError("file changed during approval; request a new approval")
            self._reserve_write(name,actual)
            result=await invoke(NAMES[name],actual)
            if not isinstance(result,dict) or result.get("isError") is True:
                raise ProtocolError("write failed; inspect branch before retry")
            after=await invoke("read_before",{"path":path})
            if after!={"sha":blob_sha(args["content"]),"content":args["content"]}:
                raise ProtocolError("write readback mismatch; inspect branch")
            output={"verified":True,"path":path,"blob_sha":after["sha"]}
        else:
            if not args["title"].strip() or len(args["title"])>200 or len(args["body"])>12000:
                raise ProtocolError("invalid PR title/body")
            actual={"owner":self.owner,"repo":self.repo,"head":self.branch,"base":self.base,
                    **args,"draft":True}
            if await invoke("find_pr",{}):raise ProtocolError("open PR already exists")
            if not approve("CREATE DRAFT PR",dict(actual)):raise ProtocolError("PR not approved")
            if await invoke("find_pr",{}):raise ProtocolError("open PR appeared during approval")
            self._reserve_write(name,actual)
            result=await invoke(NAMES[name],actual)
            if not isinstance(result,dict) or result.get("isError") is True:
                raise ProtocolError("PR creation failed; inspect GitHub before retry")
            rows=await invoke("find_pr",{})
            if len(rows)!=1:raise ProtocolError("PR readback mismatch")
            row=rows[0]
            if (row.get("draft") is not True or row.get("title")!=args["title"] or
                    (row.get("body") or "")!=args["body"] or row.get("head",{}).get("ref")!=self.branch or
                    row.get("base",{}).get("ref")!=self.base or type(row.get("number")) is not int):
                raise ProtocolError("PR verification failed")
            output={"verified":True,"number":row["number"],"draft":True}
        self._settle_write()
        return {"type":"function_call_output","call_id":cid,"output":json.dumps(output)}

def rest_json(token,url,missing=False):
    req=Request(url,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
                            "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Chappy-Hub"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=20) as r:raw=r.read(262145)
    except HTTPError as e:
        if missing and e.code==404:return None
        raise ProtocolError("GitHub read HTTP %d"%e.code) from None
    except (URLError,OSError):raise ProtocolError("GitHub read transport failed") from None
    if len(raw)>262144:raise ProtocolError("GitHub read result too large")
    try:return json.loads(raw)
    except ValueError:raise ProtocolError("invalid GitHub response") from None

@asynccontextmanager
async def open_project_write_tools(executable,owner,repo,branch,base,token,*,store):
    if store is None:raise ProtocolError("protected GitHub write intent store required")
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    import anyio,asyncio
    bridge=ProjectWriteTools(owner,repo,branch,base,store=store)
    bridge._assert_clear()
    exe=Path(executable).resolve()
    if not exe.is_file() or not token:raise ProtocolError("native MCP and explicit token required")
    api="https://api.github.com/repos/"+owner+"/"+repo
    # Require the exact work branch already exists. No branch creation here.
    branch_obj=await asyncio.to_thread(rest_json,token,api+"/branches/"+quote(branch,safe=""))
    if not isinstance(branch_obj,dict) or branch_obj.get("name")!=branch:
        raise ProtocolError("work branch not verified")
    names=sorted(NAMES.values())
    params=StdioServerParameters(command=str(exe),args=["stdio","--tools="+",".join(names)],
                                 env={"GITHUB_PERSONAL_ACCESS_TOKEN":token})
    with open(os.devnull,"w") as errlog:
        async with stdio_client(params,errlog=errlog) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=25)) as session:
                with anyio.fail_after(45):
                    await session.initialize()
                    catalog=await session.list_tools()
                if catalog.nextCursor or sorted(t.name for t in catalog.tools)!=names:
                    raise ProtocolError("unexpected write catalog")
                bridge.bind([t.model_dump(by_alias=True,mode="json") for t in catalog.tools])
                async def invoke(name,args):
                    if name=="read_before":
                        path=args["path"]
                        obj=await asyncio.to_thread(rest_json,token,api+"/contents/"+quote(path,safe="/")+"?"+urlencode({"ref":branch}),True)
                        if obj is None:return None
                        try:
                            if obj["type"]!="file" or obj["path"]!=path or obj["encoding"]!="base64" or obj.get("size",0)>16384:
                                raise ValueError()
                            content=base64.b64decode("".join(obj["content"].split()),validate=True).decode("utf-8")
                            if obj["sha"]!=blob_sha(content):raise ValueError()
                            return {"content":content,"sha":obj["sha"]}
                        except (ValueError,TypeError,KeyError,AttributeError):
                            raise ProtocolError("existing file cannot be verified") from None
                    if name=="find_pr":
                        rows=await asyncio.to_thread(rest_json,token,api+"/pulls?"+urlencode({"state":"open","head":owner+":"+branch,"base":base,"per_page":10}))
                        if not isinstance(rows,list):raise ProtocolError("invalid PR list")
                        return rows
                    if name not in names:raise ProtocolError("unapproved MCP invocation")
                    return (await session.call_tool(name,args)).model_dump(by_alias=True,mode="json")
                yield bridge,invoke


def fetch_batch_plan(token,owner,repo,branch,path,*,reader=rest_json):
    """Read once at a resolved commit; verify the exact Git blob bytes."""
    from app.github_mcp_bridge import GitHubReadBridge
    GitHubReadBridge(owner,repo,"refs/heads/"+branch)
    if not token:raise ProtocolError("GitHub認証が必要です")
    if (not isinstance(path,str) or not path.endswith(".json") or len(path)>240 or
        not re.fullmatch(r"[A-Za-z0-9_./-]+",path) or any(x in ("",".","..") for x in path.split("/"))):
        raise ProtocolError("指示書はリポジトリ内のJSON相対パスを指定してください")
    api="https://api.github.com/repos/"+owner+"/"+repo
    obj=reader(token,api+"/branches/"+quote(branch,safe=""))
    try:
        commit=obj["commit"]["sha"]
        if obj["name"]!=branch or not re.fullmatch(r"[0-9a-f]{40}",commit):raise ValueError()
        data=reader(token,api+"/contents/"+quote(path,safe="/")+"?"+urlencode({"ref":commit}))
        if data["type"]!="file" or data["path"]!=path or data["encoding"]!="base64":raise ValueError()
        raw=base64.b64decode("".join(data["content"].split()),validate=True)
        if len(raw)>16384 or data["size"]!=len(raw):raise ValueError()
        text=raw.decode("utf-8")
        if data["sha"]!=blob_sha(text):raise ValueError()
    except (ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        raise ProtocolError("指示書のコミット・内容を検証できません") from None
    from app.ai_collaboration import validate_batch_plan
    return {"repository":owner+"/"+repo,"branch":branch,"commit":commit,"path":path,
            "blob_sha":data["sha"],"plan":validate_batch_plan(text)}


def valid_github_token(value):
    # Do not guess token prefixes; support GitHub PAT variants without whitespace.
    return isinstance(value,str) and 1<=len(value)<=512 and all(33<=ord(c)<=126 for c in value)



def fetch_trading_lab_progress(token,*,reader=rest_json):
    """Fixed PR 47 GET only. No generic comment posting or research access."""
    from app.foundation_interfaces import trading_lab_mailbox_progress
    if not valid_github_token(token):raise ProtocolError("Trading Lab用のGitHubトークンが必要です")
    comments=reader(token,"https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments?per_page=100")
    return trading_lab_mailbox_progress(comments)


def read_trading_lab_context(token,*,reader=rest_json):
    """Read only, fixed endpoint allowlist. Queue/lease content is read at an
    immutable resolved commit, verified against its Git blob, never written."""
    if not valid_github_token(token):raise ProtocolError("Trading Lab用のGitHubトークンが必要です")
    api="https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab"
    def pinned_json(branch,path):
        ref=reader(token,api+"/branches/"+quote(branch,safe=""))
        try:
            commit=ref["commit"]["sha"]
            if ref["name"]!=branch or not re.fullmatch(r"[0-9a-f]{40}",commit):raise ValueError()
            obj=reader(token,api+"/contents/"+quote(path,safe="/")+"?"+urlencode({"ref":commit}))
            if obj["type"]!="file" or obj["path"]!=path or obj["encoding"]!="base64":raise ValueError()
            raw=base64.b64decode("".join(obj["content"].split()),validate=True)
            if len(raw)>16384 or len(raw)!=obj["size"]:raise ValueError()
            text=raw.decode("utf-8")
            if blob_sha(text)!=obj["sha"]:raise ValueError()
            def unique(pairs):
                d=dict(pairs)
                if len(d)!=len(pairs):raise ValueError()
                return d
            return json.loads(text,object_pairs_hook=unique)
        except (ValueError,KeyError,TypeError,AttributeError,UnicodeError,RecursionError):
            raise ProtocolError("Trading Lab固定ファイルの内容照合に失敗しました") from None
    account=reader(token,"https://api.github.com/user")
    pr=reader(token,api+"/pulls/47")
    queue=pinned_json("main","TASK_QUEUE.json")
    lease=pinned_json("coordination/lease","coordination/lease.json")
    comments=reader(token,api+"/issues/47/comments?per_page=100")
    return {"account":account,"pr":pr,"queue":queue,"lease":lease,"comments":comments}

def fetch_trading_lab_preflight(token,*,reader=rest_json):
    from app.foundation_interfaces import trading_lab_mailbox_progress,trading_lab_preflight
    c=read_trading_lab_context(token,reader=reader)
    return trading_lab_preflight(c["account"],c["pr"],c["queue"],c["lease"],trading_lab_mailbox_progress(c["comments"],include_state=True))

def prepare_trading_lab_controller(token,runner_root,*,reader=rest_json,poster=None,now=None,stopped=lambda:False,live=False):
    """Fixed endpoint bridge; real transport is opt-in and gated by the
    session's explicit approved plan, local Runner grant and durable intent."""
    import time
    from app.foundation_interfaces import TradingLabControllerSession
    if not valid_github_token(token):raise ProtocolError("Trading Labの認証が必要です")
    endpoint="https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments"
    def disabled(body):raise ProtocolError("実送信は未開放です")
    if live and (poster is not None or reader is not rest_json):raise ProtocolError("実送信と模擬transportを混在できません")
    session=TradingLabControllerSession(runner_root,lambda:read_trading_lab_context(token,reader=reader),
        lambda:reader(token,endpoint+"?per_page=100"),poster or disabled,now or (lambda:int(time.time())),stopped)
    if live:
        def send(body):
            if not session.approved or session.finished or stopped():raise ProtocolError("実行許可なし")
            return post_trading_lab_command(token,body,session.record,session.plan)
        session.post=send
    return session

def post_trading_lab_command(token,body,record,plan,*,opener_factory=build_opener):
    """One fixed synthetic comment POST; no retries, redirects, arbitrary URLs,
    comments, edits, deletes or model-supplied destinations."""
    from app.foundation_interfaces import SEQ_COMMAND,seq_parse,pilot_digest,build_plan
    if not valid_github_token(token) or not isinstance(body,str) or not body.startswith(SEQ_COMMAND) or len(body)>2048:
        raise ProtocolError("Trading Lab人工命令の形式が不正です")
    try:
        obj=json.loads(body[len(SEQ_COMMAND):])
        n=obj["sequence"];prev=obj["previous_result_sha256"]
        if type(n)is not int or not 1<=n<=4 or (prev is not None if n==1 else not isinstance(prev,str) or not re.fullmatch(r"[0-9a-f]{64}",prev)):
            raise ValueError()
        expected=build_plan(record,plan["steps"],plan["issued"],plan["expires"]-plan["issued"],parse=seq_parse,digest=pilot_digest)
        if expected!=plan or n>len(plan["steps"]):raise ValueError()
        cmd=seq_parse(body[len(SEQ_COMMAND):],record,n,prev)
        if {k:cmd[k] for k in ("operation","parameters")}!=plan["steps"][n-1]:raise ValueError()
        if body!=SEQ_COMMAND+json.dumps(cmd,sort_keys=True,ensure_ascii=True,separators=(",",":")):raise ValueError()
    except (ValueError,KeyError,TypeError,AttributeError,RecursionError):
        raise ProtocolError("承認済み人工命令に一致しません") from None
    endpoint="https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments"
    req=Request(endpoint,data=json.dumps({"body":body},ensure_ascii=True).encode("utf-8"),method="POST",
                headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","Content-Type":"application/json",
                         "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Chappy-Hub"})
    try:
        with opener_factory(NoRedirect()).open(req,timeout=20) as response:
            if response.status!=201:raise ValueError()
            raw=response.read(262145)
        if len(raw)>262144:raise ValueError()
        obj=json.loads(raw)
        if type(obj.get("id"))is not int or obj["id"]<=0 or obj.get("body")!=body or obj.get("author_association")!="OWNER" or obj.get("user",{}).get("id")!=290672948:
            raise ValueError()
        return obj
    except (HTTPError,URLError,OSError,ValueError,TypeError,AttributeError):
        # POST may have succeeded despite a lost/invalid response.
        raise ProtocolError("命令投稿結果が不確定です。再送しません") from None


def fetch_trading_lab_verified_history(token,*,reader=rest_json):
    from app.foundation_interfaces import ctl_verified_history
    if not valid_github_token(token):raise ProtocolError("Trading Labの認証が必要です")
    return ctl_verified_history(reader(token,"https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments?per_page=100"))


def fetch_trading_lab_startup_history(token,*,reader=rest_json):
    from app.foundation_interfaces import ctl_startup_status_history
    if not valid_github_token(token):raise ProtocolError("Trading Labの認証が必要です")
    return ctl_startup_status_history(reader(token,"https://api.github.com/repos/mibesamiti-png/Chappy-Trading-Lab/issues/47/comments?per_page=100"))


def fetch_development_acceptance_plan(token,*,reader=rest_json):
    from app.ai_collaboration import DEVELOPMENT_ACCEPTANCE_TARGET as target,validate_development_acceptance
    if not valid_github_token(token):raise ProtocolError("GitHub認証が必要です")
    owner,repo=target["repository"].split("/")
    snap=fetch_batch_plan(token,owner,repo,target["branch"],target["path"],reader=reader)
    validate_development_acceptance(snap)
    return snap


def fetch_docker_acceptance_plan(token,*,reader=rest_json):
    from app.ai_collaboration import DOCKER_ACCEPTANCE_TARGET as target,validate_docker_acceptance
    if not valid_github_token(token):raise ProtocolError("GitHub認証が必要です")
    owner,repo=target["repository"].split("/")
    snap=fetch_batch_plan(token,owner,repo,target["branch"],target["path"],reader=reader)
    validate_docker_acceptance(snap)
    return snap
