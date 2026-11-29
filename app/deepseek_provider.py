"""Bounded DeepSeek Responses client. Credentials never enter conversation state."""
import asyncio
import json
import re
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

MODELS=("deepseek-flash","deepseek-v4-pro")
EFFORTS=("none","low","high","max")
BASE="https://api.deepseek.com"
MAX_BODY=8*1024*1024

class DeepSeekError(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def normalize_key(value):
    key=value.strip()
    if not re.fullmatch(r"sk-[A-Za-z0-9_-]{8,256}",key):
        raise DeepSeekError("APIキーの形式を確認してください")
    return key

def request_body(history,prompt,model,effort="none",max_output=512,stream=True):
    if model not in MODELS or effort not in EFFORTS:
        raise DeepSeekError("モデル・推論設定が不正です")
    if type(max_output) is not int or not 1<=max_output<=16384:
        raise DeepSeekError("出力上限が不正です")
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>30000:
        raise DeepSeekError("入力が不正です")
    if not isinstance(history,list) or len(history)>300:
        raise DeepSeekError("会話履歴の上限です")
    items=[]
    for m in history:
        if not isinstance(m,dict) or m.get("role") not in ("user","assistant","system") or not isinstance(m.get("content"),str):
            raise DeepSeekError("未対応の履歴形式です")
        items.append({"role":m["role"],"content":m["content"]})
    items.append({"role":"user","content":prompt})
    if sum(len(m["content"]) for m in items)>400000:
        raise DeepSeekError("会話履歴の文字数上限です")
    return {"model":model,"input":items,"reasoning":{"effort":effort},"max_output_tokens":max_output,
            "store":False,"stream":stream}

def answer_text(response):
    if response.get("status")!="completed" or not isinstance(response.get("output"),list):
        raise DeepSeekError("応答が完了していません")
    pieces=[]
    for item in response["output"]:
        if not isinstance(item,dict):raise DeepSeekError("応答形式が不正です")
        if item.get("type")=="reasoning":continue
        if item.get("type")!="message" or item.get("role")!="assistant":
            raise DeepSeekError("未対応の応答項目です")
        for content in item.get("content",[]):
            if isinstance(content,dict) and content.get("type")=="output_text" and isinstance(content.get("text"),str):
                pieces.append(content["text"])
    if not "".join(pieces).strip():raise DeepSeekError("空の応答です")
    return "".join(pieces)

def usage_summary(response):
    u=response.get("usage")
    if not isinstance(u,dict):return None
    i,o=u.get("input_tokens"),u.get("output_tokens")
    if any(type(x) is not int or x<0 for x in (i,o)):return None
    details=u.get("input_tokens_details")
    cache=details.get("cached_tokens") if isinstance(details,dict) else None
    if type(cache) is not int or not 0<=cache<=i:cache=None
    details=u.get("output_tokens_details")
    reasoning=details.get("reasoning_tokens") if isinstance(details,dict) else None
    if type(reasoning) is not int or not 0<=reasoning<=o:reasoning=None
    return {"input_tokens":i,"output_tokens":o,"cached_tokens":cache,"reasoning_tokens":reasoning}

def parse_sse(stream,*,stopped=lambda:False,on_delta=lambda _:None,timeout=180):
    deadline=time.monotonic()+timeout
    data=[];total=0
    while True:
        if stopped():raise DeepSeekError("停止しました。利用量は未確定の場合があります")
        if time.monotonic()>=deadline:raise DeepSeekError("応答時間の上限です")
        raw=stream.readline(2*1024*1024+1)
        total+=len(raw)
        if not raw or not raw.endswith(b"\n") or len(raw)>2*1024*1024 or total>MAX_BODY:
            raise DeepSeekError("ストリームが未完了または上限超過です")
        line=raw.rstrip(b"\r\n")
        if line.startswith(b"data:"):data.append(line[5:].lstrip(b" "))
        elif not line and data:
            try:e=json.loads(b"\n".join(data).decode("utf-8"))
            except (ValueError,UnicodeError):raise DeepSeekError("SSE形式が不正です") from None
            data.clear()
            if not isinstance(e,dict):raise DeepSeekError("SSE形式が不正です")
            kind=e.get("type")
            if kind=="response.output_text.delta" and isinstance(e.get("delta"),str):on_delta(e["delta"])
            if kind in ("response.completed","response.incomplete","response.failed"):
                r=e.get("response")
                if not isinstance(r,dict) or r.get("status")!=kind.split(".")[1]:
                    raise DeepSeekError("終了応答が不正です")
                return r
            if kind=="error":raise DeepSeekError("DeepSeekストリームエラー")

class DeepSeekClient:
    def __init__(self,key):
        self._key=normalize_key(key)
    def _request(self,path,body=None):
        if path not in ("/responses","/user/balance"):raise DeepSeekError("未許可の接続先")
        data=None if body is None else json.dumps(body,ensure_ascii=False).encode("utf-8")
        if data is not None and len(data)>MAX_BODY:raise DeepSeekError("要求サイズの上限です")
        return Request(BASE+path,data=data,headers={"Authorization":"Bearer "+self._key,
            "Content-Type":"application/json","Accept":"text/event-stream" if body and body.get("stream") else "application/json"})
    def _call(self,path,body=None,*,stopped=lambda:False,on_delta=lambda _:None):
        if stopped():raise DeepSeekError("停止しました")
        try:
            with build_opener(NoRedirect()).open(self._request(path,body),timeout=60) as stream:
                if body and body.get("stream"):
                    if stream.headers.get_content_type()!="text/event-stream":raise DeepSeekError("SSE応答ではありません")
                    return parse_sse(stream,stopped=stopped,on_delta=on_delta)
                raw=stream.read(MAX_BODY+1)
                if len(raw)>MAX_BODY:raise DeepSeekError("応答サイズの上限です")
                try:r=json.loads(raw.decode("utf-8"))
                except (ValueError,UnicodeError):raise DeepSeekError("JSON応答が不正です") from None
                if not isinstance(r,dict):raise DeepSeekError("JSON応答が不正です")
                return r
        except HTTPError as exc:raise DeepSeekError("DeepSeek HTTP "+str(exc.code)) from None
        except (URLError,OSError):raise DeepSeekError("DeepSeek通信エラー。自動再送はしません") from None
    def balance(self):
        r=self._call("/user/balance")
        if type(r.get("is_available")) is not bool or not isinstance(r.get("balance_infos"),list):
            raise DeepSeekError("残高応答が不正です")
        return r
    def response(self,history,prompt,model="deepseek-flash",*,effort="none",max_output=512,
                 stream=True,stopped=lambda:False,on_delta=lambda _:None):
        return self._call("/responses",request_body(history,prompt,model,effort,max_output,stream),
                          stopped=stopped,on_delta=on_delta)

class DeepSeekProvider:
    """Structural match for foundation_interfaces.Provider; optional accounting hook."""
    def __init__(self,client,*,effort="none",max_output=512,before_request=lambda:None,on_response=lambda _:None):
        self.client=client;self.effort=effort;self.max_output=max_output
        self.before_request=before_request;self.on_response=on_response
    async def complete(self,history,prompt,model,*,stopped,on_delta):
        def work():
            if stopped():raise DeepSeekError("停止しました")
            self.before_request()
            r=self.client.response(history,prompt,model,effort=self.effort,max_output=self.max_output,
                                   stopped=stopped,on_delta=on_delta)
            self.on_response(r)
            return answer_text(r)
        return await asyncio.to_thread(work)


def estimate_usd(model,usage):
    """Published off-peak to peak model charge estimate, not a billing record."""
    from decimal import Decimal
    prices={"deepseek-flash":("0.003","0.15","0.60"),
            "deepseek-v4-pro":("0.022","0.66","1.98")}
    if model not in prices or usage is None:return None
    i,o=usage["input_tokens"],usage["output_tokens"]
    cache=usage.get("cached_tokens")
    hit,miss,out=map(Decimal,prices[model])
    low=((i if cache is None else cache)*hit+(0 if cache is None else i-cache)*miss+o*out)/1000000
    high=((0 if cache is None else cache)*hit+(i if cache is None else i-cache)*miss+o*out)/1000000*2
    return low,high
