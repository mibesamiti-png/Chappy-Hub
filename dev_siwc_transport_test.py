import io
from email.message import Message
import json
import time
import unittest
from unittest.mock import patch
from app.siwc_protocol import ProtocolError
from app.siwc_login import Session
from app.siwc_transport import completed_response, infer_once, answer_text, unexpected_response, parse_http_response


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

    def test_non_sse_diagnostics_redacted(self):
        class Reply(io.BytesIO):
            def __init__(self, media, body):
                super().__init__(body)
                self.headers = Message()
                if media is not None:
                    self.headers["Content-Type"] = media
            def getcode(self):
                return 200
        for media, body, expected in (
            ("application/json", b'{"error":{"code":"subscription_sharing_usage_limit_exceeded","message":"secret"}}', "subscription_sharing_usage_limit_exceeded"),
            ("application/json", b'{"object":"response","status":"completed","output":["secret"]}', "json_response_completed"),
            ("text/html", b"secret", "text/html"),
            (None, b"secret", "missing"),
            ("application/private-secret", b"secret", "other"),
        ):
            result = unexpected_response(Reply(media, body))
            self.assertIn("HTTP=200", result)
            self.assertIn(expected, result)
            self.assertNotIn("secret", result)

    def test_missing_header_valid_sse(self):
        stream = io.BytesIO(event({"type":"response.completed","response":{"status":"completed","output":[]}}))
        stream.headers = Message()
        self.assertEqual(parse_http_response(stream,time.monotonic()+5)["status"],"completed")

    def test_missing_header_non_sse_and_partial(self):
        for body, expected in (
            (b"", "body=empty"),
            (b"<html>secret</html>", "markup_candidate"),
            (b'{"error":{"code":"unknown-secret"}}', "json_error_other"),
            (b'{"object":"response","status":"completed"}', "json_response"),
            (event({"type":"response.output_text.delta","delta":"secret"}), "without completion"),
            (b"private-secret", "body=other"),
        ):
            stream = io.BytesIO(body)
            stream.headers = Message()
            with self.assertRaises(ProtocolError) as exc:
                parse_http_response(stream,time.monotonic()+5)
            self.assertIn(expected,str(exc.exception))
            self.assertNotIn("secret",str(exc.exception))
