"""Text-only GPT adapter using the existing official SIWC client."""
import asyncio
from app.siwc_protocol import text_request,ProtocolError
from app.siwc_desktop_core import ensure_session
from app.siwc_transport import infer_once,answer_text

class GPTProvider:
    def __init__(self,vault,catalog,*,on_response=lambda _:None):
        self.vault=vault;self.catalog=list(catalog);self.on_response=on_response
    async def complete(self,history,prompt,model,*,stopped,on_delta):
        def work():
            if stopped():raise ProtocolError("停止しました")
            req=text_request(model,history+[{"role":"user","content":prompt}],self.catalog)
            r=infer_once(ensure_session(self.vault),req,on_delta=on_delta,stopped=stopped)
            self.on_response(r)
            if any(x.get("type") not in ("message","reasoning") for x in r["output"]):
                raise ProtocolError("未対応の応答形式")
            a=answer_text(r)
            if not a.strip():raise ProtocolError("空の回答")
            return a
        return await asyncio.to_thread(work)
