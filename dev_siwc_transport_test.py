import io
import json
import time
import unittest
from unittest.mock import patch
from app.siwc_protocol import ProtocolError
from app.siwc_login import Session
from app.siwc_transport import completed_response, infer_once, answer_text


def event(data):
    return b"data: " + json.dumps(data).encode() + b"\r\n\r\n"


class TransportTests(unittest.TestCase):
    def parse(self, data):
        return completed_response(io.BytesIO(data), time.monotonic()+5)

    def test_complete(self):
        response = {"status":"completed","output":[{"type":"reasoning","encrypted_content":"opaque"},
            {"type":"message","role":"assistant","content":[{"type":"output_text","text":"ok"}]}]}
        r = self.parse(event({"type":"response.output_text.delta","delta":"o"})+
                       event({"type":"response.completed","response":response}))
        self.assertEqual(r,response)
        self.assertEqual(answer_text(r),"ok")

    def test_missing_or_invalid_completion(self):
        for data in (b"", event({"type":"response.output_text.delta","delta":"partial"}),
                     event({"type":"response.completed","response":{"status":"incomplete","output":[]}}),
                     b"data: invalid\n\n", b"data: {}\n"):
            with self.assertRaises(ProtocolError):
                self.parse(data)

    def test_limit_and_incomplete(self):
        with self.assertRaisesRegex(ProtocolError,"subscription_sharing_usage_limit_exceeded"):
            self.parse(event({"type":"response.failed","response":{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}}))
        with self.assertRaisesRegex(ProtocolError,"incomplete"):
            self.parse(event({"type":"response.incomplete"}))

    def test_reject_unsupported_before_network(self):
        s = Session("test","subject","secret","id","refresh","resource.invoke chatgpt.tokens.use.direct",time.time()+100)
        with patch("app.siwc_transport.build_opener") as opener:
            with self.assertRaises(ProtocolError):
                infer_once(s,{"model":"x","input":[],"store":False,"stream":True,"background":True})
            opener.assert_not_called()
