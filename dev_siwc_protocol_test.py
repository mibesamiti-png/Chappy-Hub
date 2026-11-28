import unittest
from urllib.parse import parse_qs, urlsplit, urlencode
from app.siwc_protocol import (
    PendingSignIn, ProtocolError, new_host_id, has_plan_grant,
    visible_models, text_request, TextStream, AUTH, RESOURCE
)


class ProtocolTests(unittest.TestCase):
    def attempt(self, client=""):
        return PendingSignIn(new_host_id(), 54321, client)

    def callback(self, a, **extra):
        return a.callback + "?" + urlencode({"state": a.state, **extra})

    def test_registration_and_exchange(self):
        a = self.attempt()
        u = urlsplit(a.authorization_url())
        q = parse_qs(u.query)
        self.assertEqual(u._replace(query="").geturl(), AUTH)
        self.assertEqual(q["client_id"], ["dynamic_agent_client"])
        self.assertEqual(q["resource"], [RESOURCE])
        self.assertEqual(q["redirect_uri"], [a.callback])
        self.assertNotIn(a.verifier, a.authorization_url())
        f = a.exchange_fields(self.callback(a, code="fake", client_id="oaiapp_test"))
        self.assertEqual(f["client_id"], "oaiapp_test")
        self.assertEqual(f["code_verifier"], a.verifier)
        self.assertNotIn(a.verifier, repr(a))
        with self.assertRaises(ProtocolError):
            a.exchange_fields(self.callback(a, code="fake"))

    def test_state_and_target(self):
        a = self.attempt()
        for url in (a.callback + "?state=wrong", self.callback(a, code="fake").replace("127.0.0.1", "localhost"),
                    self.callback(a, code="fake") + "&state=duplicate"):
            with self.assertRaises(ProtocolError):
                a.exchange_fields(url)
        self.assertFalse(a.used)

    def test_returning_account(self):
        a = self.attempt("oaiapp_saved")
        self.assertNotIn("agent_name_hint", a.authorization_url())
        with self.assertRaisesRegex(ProtocolError, "client id mismatch"):
            a.exchange_fields(self.callback(a, code="fake", client_id="oaiapp_other"))
        b = self.attempt("oaiapp_saved")
        self.assertEqual(b.exchange_fields(self.callback(b, code="fake"))["client_id"], "oaiapp_saved")

    def test_denied_and_grants(self):
        a = self.attempt()
        with self.assertRaises(ProtocolError):
            a.exchange_fields(self.callback(a, error="access_denied"))
        self.assertTrue(a.used)
        self.assertFalse(has_plan_grant("openid profile"))
        self.assertTrue(has_plan_grant("resource.invoke chatgpt.tokens.use.direct"))

    def test_catalog(self):
        catalog = visible_models({"models": [
            {"visibility":"list", "slug":"x", "display_name":"X"},
            {"visibility":"hidden", "slug":"y", "display_name":"Y"},
            {"visibility":"list", "slug":"z", "display_name":"Z"}]})
        self.assertEqual([x["slug"] for x in catalog], ["x", "z"])
        with self.assertRaises(ProtocolError):
            visible_models({"data":[]})

    def test_request_history(self):
        history = [{"role":"user","content":"first"}, {"role":"assistant","content":"answer"},
                   {"role":"user","content":"next"}]
        catalog = [{"slug":"x","display_name":"X"}]
        request = text_request("x", history, catalog)
        self.assertEqual(request, {"model":"x","input":history,"store":False,"stream":True})
        self.assertIsNot(request["input"], history)
        with self.assertRaises(ProtocolError):
            text_request("y", history, catalog)
        with self.assertRaises(ProtocolError):
            text_request("x", [{"role":"system","content":"bad"}], catalog)

    def test_success(self):
        stream = TextStream()
        stream.accept({"type":"response.output_text.delta","delta":"こんにちは"})
        stream.accept({"type":"response.completed"})
        self.assertEqual(stream.finish(), {"status":"completed","reason":None,
                         "text":"こんにちは","can_continue":True})

    def test_interruption_and_limit(self):
        stream = TextStream()
        stream.accept({"type":"response.output_text.delta","delta":"partial"})
        self.assertFalse(stream.finish()["can_continue"])
        self.assertEqual(stream.status, "interrupted")
        for kind in ("response.failed","response.incomplete","error"):
            stream = TextStream()
            stream.accept({"type":kind,"response":{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}})
            self.assertFalse(stream.finish()["can_continue"])
            self.assertEqual(stream.reason, "subscription_sharing_usage_limit_exceeded")
