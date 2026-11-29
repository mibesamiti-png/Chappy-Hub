"""Text-only GPT adapter using the existing official SIWC client."""
import asyncio
import inspect
from app.siwc_protocol import text_request,ProtocolError
from app.siwc_desktop_core import ensure_session
from app.siwc_transport import infer_once,answer_text

class GPTProvider:
    def __init__(self,vault,catalog,*,on_response=lambda _:None,before_request=lambda:None):
        self.vault=vault;self.catalog=list(catalog);self.on_response=on_response
        self.before_request=before_request
    async def complete(self,history,prompt,model,*,stopped,on_delta):
        def work():
            if stopped():raise ProtocolError("停止しました")
            req=text_request(model,history+[{"role":"user","content":prompt}],self.catalog)
            # Legacy desktop transport has only (session, request). Determine
            # compatibility before sending; never retry a potentially billed call.
            session=ensure_session(self.vault)
            if stopped():raise ProtocolError("停止しました")
            parameters=inspect.signature(infer_once).parameters
            streaming=("on_delta" in parameters and "stopped" in parameters) or any(
                p.kind==inspect.Parameter.VAR_KEYWORD for p in parameters.values())
            self.before_request()
            if streaming:
                r=infer_once(session,req,on_delta=on_delta,stopped=stopped)
            else:
                r=infer_once(session,req)
            self.on_response(r)
            if any(x.get("type") not in ("message","reasoning") for x in r["output"]):
                raise ProtocolError("未対応の応答形式")
            a=answer_text(r)
            if not a.strip():raise ProtocolError("空の回答")
            if not streaming and not stopped():on_delta(a)
            return a
        return await asyncio.to_thread(work)
