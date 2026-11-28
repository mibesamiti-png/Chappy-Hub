"""Direct SIWC login candidate; no automatic invocation or token persistence.

A caller must supply the stable host id and an explicit user-initiated sign-in.
Secrets are only retained in memory by this module.
"""
from dataclasses import dataclass, field
from http.server import HTTPServer, BaseHTTPRequestHandler
import hmac
import json
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
import webbrowser

from app.siwc_protocol import PendingSignIn, ProtocolError, TOKEN, MODELS, has_plan_grant, visible_models

ISSUER = "https://auth.openai.com"
JWKS = ISSUER + "/.well-known/jwks.json"
MAX_JSON = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _json_request(url, data=None, token=None):
    if url not in (TOKEN, JWKS, MODELS):
        raise ProtocolError("unknown endpoint")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urlencode(data).encode("ascii")
    if token is not None:
        if url != MODELS:
            raise ProtocolError("unexpected authorization target")
        headers["Authorization"] = "Bearer " + token
    try:
        with build_opener(NoRedirect()).open(Request(url, data=data, headers=headers), timeout=15) as r:
            raw = r.read(MAX_JSON + 1)
        if len(raw) > MAX_JSON:
            raise ProtocolError("response too large")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ProtocolError("invalid JSON object")
        return result
    except HTTPError as e:
        raise ProtocolError("HTTP status %d" % e.code) from None
    except (URLError, OSError, ValueError) as e:
        if isinstance(e, ProtocolError):
            raise
        raise ProtocolError("network or JSON failure") from None


class _CallbackServer(HTTPServer):
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(1)
        return sock, addr

    def handle_error(self, request, client_address):
        # Never print callback data or tracebacks.
        pass


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        host = "127.0.0.1:%d" % server.server_port
        status = 400
        if self.headers.get("Host") == host and len(self.path) <= 8192 and self.path.startswith("/auth/callback?"):
            try:
                server.fields = server.pending.exchange_fields("http://" + host + self.path)
                status = 200
            except ProtocolError:
                if server.pending.used:
                    server.failed = True
        body = b"Return to Chappy Hub. Authorization is not complete until verified." if status == 200 else b"Invalid or declined authorization."
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def receive_code(host_id, client_id="", *, timeout=180, launch=webbrowser.open, cancelled=lambda: False):
    """Open the system browser only after the loopback listener is ready."""
    with _CallbackServer(("127.0.0.1", 0), _Handler) as server:
        server.timeout = 0.25
        pending = PendingSignIn(host_id, server.server_port, client_id)
        server.pending = pending
        server.fields = None
        server.failed = False
        if cancelled():
            raise ProtocolError("authorization cancelled")
        if not launch(pending.authorization_url()):
            raise ProtocolError("browser launch failed")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not cancelled():
            server.handle_request()
            if server.fields is not None:
                return pending, server.fields
            if server.failed:
                raise ProtocolError("authorization declined or invalid")
        raise ProtocolError("authorization cancelled or timed out")


@dataclass(frozen=True)
class Session:
    client_id: str
    subject: str = field(repr=False)
    access_token: str = field(repr=False)
    id_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    scope: str
    expires_at: float
    earliest_refresh_at: float = 0


def verify_identity(id_token, client_id, nonce, jwks):
    import jwt
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise ProtocolError("invalid identity header")
        keys = [k for k in jwks["keys"] if k.get("kid") == header["kid"]
                and k.get("kty") == "RSA" and k.get("use", "sig") == "sig"
                and k.get("alg", "RS256") == "RS256"]
        if len(keys) != 1:
            raise ProtocolError("unknown or ambiguous signing key")
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        claims = jwt.decode(id_token, key, algorithms=["RS256"],
                            issuer=ISSUER, audience=client_id, leeway=5,
                            options={"require": ["iss", "aud", "exp", "iat", "sub"] + (["nonce"] if nonce is not None else [])})
        if nonce is not None:
            actual = claims["nonce"]
            if not isinstance(actual, str) or not hmac.compare_digest(actual.encode(), nonce.encode()):
                raise ProtocolError("identity nonce mismatch")
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise ProtocolError("missing subject")
        aud = claims["aud"]
        if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != client_id:
            raise ProtocolError("invalid authorized party")
        if "azp" in claims and claims["azp"] != client_id:
            raise ProtocolError("invalid authorized party")
        return claims["sub"]
    except ProtocolError:
        raise
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError):
        raise ProtocolError("identity validation failed") from None


def exchange(pending, fields, *, expected_subject=None):
    if pending.saved_client_id and not expected_subject:
        raise ProtocolError("returning sign-in requires expected identity")
    if not pending.used or fields.get("redirect_uri") != pending.callback:
        raise ProtocolError("unvalidated authorization attempt")
    token = _json_request(TOKEN, data=fields)
    for name in ("access_token", "id_token", "refresh_token", "scope"):
        if not isinstance(token.get(name), str) or not token[name]:
            raise ProtocolError("missing token field")
    if str(token.get("token_type", "")).lower() != "bearer":
        raise ProtocolError("invalid token type")
    if type(token.get("expires_in")) is not int or token["expires_in"] <= 0:
        raise ProtocolError("invalid expiry")
    if not has_plan_grant(token["scope"]):
        raise ProtocolError("ChatGPT plan permission missing")
    subject = verify_identity(token["id_token"], fields["client_id"], pending.nonce, _json_request(JWKS))
    if expected_subject is not None and subject != expected_subject:
        raise ProtocolError("account identity mismatch")
    return Session(fields["client_id"], subject, token["access_token"], token["id_token"],
                   token["refresh_token"], token["scope"], time.time() + token["expires_in"], refresh_time(token))


def list_models(session):
    if time.time() >= session.expires_at or not has_plan_grant(session.scope):
        raise ProtocolError("session expired or permission missing")
    return visible_models(_json_request(MODELS, token=session.access_token))


def refresh_time(token):
    value=token.get("earliest_refresh_at",0)
    if type(value) in (int,float) and 0<=value<10**11:
        return float(value)
    if isinstance(value,str):
        from datetime import datetime
        try:
            dt=datetime.fromisoformat(value.replace("Z","+00:00"))
            if dt.tzinfo is not None:
                return dt.timestamp()
        except ValueError:
            pass
    raise ProtocolError("invalid refresh time")


def refresh_session(session):
    """Caller must serialize refreshes and atomically save replacement before use."""
    from app.siwc_protocol import RESOURCE
    if not session.refresh_token or not session.client_id or session.client_id=="dynamic_agent_client":
        raise ProtocolError("reauthorization required")
    if time.time()<session.earliest_refresh_at:
        raise ProtocolError("refresh not yet permitted")
    if not has_plan_grant(session.scope):
        raise ProtocolError("ChatGPT plan permission missing")
    token=_json_request(TOKEN,data={"grant_type":"refresh_token","client_id":session.client_id,
        "refresh_token":session.refresh_token,"resource":RESOURCE})
    for name in ("access_token","refresh_token","scope"):
        if not isinstance(token.get(name),str) or not token[name]:
            raise ProtocolError("invalid refresh response; reauthorize")
    if str(token.get("token_type","")).lower()!="bearer" or type(token.get("expires_in")) is not int or token["expires_in"]<=0:
        raise ProtocolError("invalid refresh response; reauthorize")
    if not has_plan_grant(token["scope"]):
        raise ProtocolError("renewed plan permission missing")
    identity=token.get("id_token",session.id_token)
    if "id_token" in token:
        if not isinstance(identity,str) or not identity:
            raise ProtocolError("invalid refreshed identity")
        if verify_identity(identity,session.client_id,None,_json_request(JWKS))!=session.subject:
            raise ProtocolError("refreshed account identity mismatch")
    return Session(session.client_id,session.subject,token["access_token"],identity,
                   token["refresh_token"],token["scope"],time.time()+token["expires_in"],refresh_time(token))
