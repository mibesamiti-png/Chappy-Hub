import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import urlopen
from urllib.error import HTTPError

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from app.siwc_protocol import new_host_id, PendingSignIn, ProtocolError
from app.siwc_login import receive_code, verify_identity, exchange, list_models, ISSUER, TOKEN, JWKS, MODELS


class LoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        cls.jwks = {"keys": [dict(jwk, kid="test-key", use="sig", alg="RS256")]}

    def signed(self, nonce, **override):
        claims = {"iss": ISSUER, "aud":"oaiapp_test", "sub":"test-sub",
                  "exp":int(time.time())+60, "iat":int(time.time()), "nonce":nonce}
        claims.update(override)
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid":"test-key"})

    def test_loopback(self):
        threads = []
        def launch(url):
            q = parse_qs(urlsplit(url).query)
            callback = q["redirect_uri"][0]
            def browser():
                try:
                    urlopen(callback + "?state=wrong&code=fake", timeout=3).close()
                except HTTPError:
                    pass
                urlopen(callback + "?" + urlencode({"state":q["state"][0], "code":"fake",
                                                      "client_id":"oaiapp_test"}), timeout=3).close()
            t = threading.Thread(target=browser)
            threads.append(t)
            t.start()
            return True
        pending, fields = receive_code(new_host_id(), launch=launch, timeout=5)
        for t in threads:
            t.join(5)
        self.assertTrue(pending.used)
        self.assertEqual(fields["code"], "fake")

    def test_cancelled(self):
        with self.assertRaisesRegex(ProtocolError, "cancelled"):
            receive_code(new_host_id(), cancelled=lambda: True, launch=lambda u: self.fail("launched"))

    def test_signed_identity(self):
        self.assertEqual(verify_identity(self.signed("nonce"), "oaiapp_test", "nonce", self.jwks), "test-sub")
        for override in ({"aud":"wrong"}, {"iss":"wrong"}, {"exp":1}, {"nonce":"wrong"}):
            if "nonce" in override:
                token = self.signed(override["nonce"])
            else:
                token = self.signed("nonce", **override)
            with self.assertRaises(ProtocolError):
                verify_identity(token, "oaiapp_test", "nonce", self.jwks)
        with self.assertRaises(ProtocolError):
            verify_identity(self.signed("nonce"), "oaiapp_test", "nonce", {"keys":[]})

    def test_exchange_and_catalog(self):
        p = PendingSignIn(new_host_id(), 54321)
        fields = p.exchange_fields(p.callback+"?"+urlencode({"state":p.state,"code":"fake","client_id":"oaiapp_test"}))
        token = {"access_token":"fake-access", "id_token":self.signed(p.nonce),
                 "refresh_token":"fake-refresh", "scope":"resource.invoke chatgpt.tokens.use.direct",
                 "token_type":"Bearer", "expires_in":3600}
        payloads = {TOKEN:token, JWKS:self.jwks, MODELS:{"models":[{"visibility":"list","slug":"x","display_name":"X"}]}}
        with patch("app.siwc_login._json_request", side_effect=lambda url, **kw: payloads[url]):
            session = exchange(p, fields)
            self.assertNotIn("fake-access", repr(session))
            self.assertEqual(list_models(session), [{"slug":"x","display_name":"X"}])
            token["scope"] = "openid"
            with self.assertRaisesRegex(ProtocolError, "permission missing"):
                exchange(p, fields)
