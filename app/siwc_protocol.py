"""Protocol primitives for the public SIWC Responses API route.

No token collection, persistence, browser integration or inference at import time.
Real sign-in and transport are intentionally not enabled by this module.
"""
from dataclasses import dataclass, field
import base64
import hashlib
import hmac
import secrets
from urllib.parse import urlencode, urlsplit, parse_qs
import uuid

AUTH = "https://auth.openai.com/api/accounts/authorize"
TOKEN = "https://auth.openai.com/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
MODELS = RESOURCE + "/models"
RESPONSES = RESOURCE + "/responses"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"


class ProtocolError(ValueError):
    pass


# Shared process-local inference boundary. Ordinary calls retain their
# existing concurrency. Strict accounting must own the whole reservation /
# dispatch / settlement interval exclusively, not just the HTTP stream.
from contextlib import contextmanager
import threading

_egress_lock=threading.Lock()
_ordinary_in_flight=0
_strict_in_flight=False
_strict_owner=None
_dispatch_permit=None

@contextmanager
def ordinary_provider_egress():
    global _ordinary_in_flight
    with _egress_lock:
        if _strict_in_flight:raise ProtocolError("STRICT_PROVIDER_EGRESS_BUSY")
        _ordinary_in_flight+=1
    try:yield
    finally:
        with _egress_lock:_ordinary_in_flight-=1

@contextmanager
def strict_provider_egress():
    global _strict_in_flight,_strict_owner
    with _egress_lock:
        if _strict_in_flight or _ordinary_in_flight:
            raise ProtocolError("PROVIDER_EGRESS_BUSY")
        _strict_in_flight=True
        _strict_owner=threading.get_ident()
    try:yield
    finally:
        with _egress_lock:
            _strict_in_flight=False
            _strict_owner=None


@contextmanager
def accounted_provider_dispatch(provider,body,authorized):
    """Internal one-shot permit after durable accounting claim, not a grant."""
    global _dispatch_permit
    if provider not in ("GPT","DeepSeek") or type(body) is not bytes:
        raise ProtocolError("ACCOUNTED_DISPATCH_BINDING")
    if authorized() is not True:raise ProtocolError("ACCOUNTED_DISPATCH_DENIED")
    permit=dict(provider=provider,digest=hashlib.sha256(body).digest(),
                authorized=authorized,used=False)
    with _egress_lock:
        if not _strict_in_flight or _strict_owner!=threading.get_ident() or _dispatch_permit is not None:
            raise ProtocolError("ACCOUNTED_DISPATCH_UNAVAILABLE")
        _dispatch_permit=permit
    try:yield
    finally:
        with _egress_lock:
            if _dispatch_permit is permit:_dispatch_permit=None


def consume_accounted_dispatch(provider,body):
    """Consume on owning thread before opening the existing transport."""
    with _egress_lock:
        permit=_dispatch_permit
        if (not _strict_in_flight or _strict_owner!=threading.get_ident()
                or permit is None or permit["used"] or permit["provider"]!=provider
                or type(body) is not bytes
                or not hmac.compare_digest(permit["digest"],hashlib.sha256(body).digest())):
            raise ProtocolError("ACCOUNTED_DISPATCH_UNAVAILABLE")
        permit["used"]=True
    if permit["authorized"]() is not True:raise ProtocolError("ACCOUNTED_DISPATCH_DENIED")



def new_host_id():
    # Caller must persist once per installation, not regenerate on every login.
    return "urn:uuid:" + str(uuid.uuid4())


def _b64url(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


@dataclass
class PendingSignIn:
    host_id: str
    port: int
    saved_client_id: str = ""
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32), init=False, repr=False)
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32), init=False, repr=False)
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(48), init=False, repr=False)
    used: bool = field(default=False, init=False)

    def __post_init__(self):
        try:
            if not self.host_id.startswith("urn:uuid:") or uuid.UUID(self.host_id[9:]).version != 4:
                raise ValueError()
        except (ValueError, AttributeError):
            raise ProtocolError("invalid host id") from None
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ProtocolError("invalid callback port")
        if self.saved_client_id == "dynamic_agent_client":
            raise ProtocolError("issued client id required")

    @property
    def callback(self):
        return "http://127.0.0.1:%d/auth/callback" % self.port

    def authorization_url(self):
        if self.used:
            raise ProtocolError("authorization already consumed")
        params = {
            "client_id": self.saved_client_id or "dynamic_agent_client",
            "ext_agent_host_id": self.host_id,
            "response_type": "code",
            "redirect_uri": self.callback,
            "scope": SCOPES,
            "resource": RESOURCE,
            "state": self.state,
            "nonce": self.nonce,
            "code_challenge_method": "S256",
            "code_challenge": _b64url(hashlib.sha256(self.verifier.encode("ascii")).digest()),
        }
        if not self.saved_client_id:
            params["agent_name_hint"] = "Chappy Hub"
        return AUTH + "?" + urlencode(params)

    def exchange_fields(self, callback_url):
        """Return form fields only after validating a one-use callback.
        Caller must then validate signed ID token, nonce, identity and grant.
        """
        if self.used:
            raise ProtocolError("authorization already consumed")
        try:
            parsed = urlsplit(callback_url)
            origin_path = parsed._replace(query="", fragment="").geturl()
            params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=32)
        except ValueError:
            raise ProtocolError("invalid callback") from None
        if origin_path != self.callback or parsed.fragment:
            raise ProtocolError("invalid callback target")
        if any(len(v) != 1 for v in params.values()):
            raise ProtocolError("duplicate callback field")
        def get(name):
            return params.get(name, [""])[0]
        if not hmac.compare_digest(get("state").encode("utf-8"), self.state.encode("ascii")):
            raise ProtocolError("state mismatch")
        self.used = True
        if "error" in params:
            raise ProtocolError("authorization declined or failed")
        issued = get("client_id") or self.saved_client_id
        if not issued or issued == "dynamic_agent_client":
            raise ProtocolError("missing issued client id")
        if self.saved_client_id and issued != self.saved_client_id:
            raise ProtocolError("client id mismatch")
        if not get("code"):
            raise ProtocolError("missing authorization code")
        return {"grant_type": "authorization_code", "client_id": issued,
                "code": get("code"), "code_verifier": self.verifier,
                "redirect_uri": self.callback, "resource": RESOURCE}


def has_plan_grant(scope):
    return isinstance(scope, str) and {"resource.invoke", "chatgpt.tokens.use.direct"} <= set(scope.split())


def visible_models(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
        raise ProtocolError("invalid model catalog")
    result = []
    seen = set()
    for row in payload["models"]:
        if not isinstance(row, dict) or row.get("visibility") != "list":
            continue
        slug, name = row.get("slug"), row.get("display_name")
        if not isinstance(slug, str) or not slug or not isinstance(name, str) or not name:
            raise ProtocolError("invalid visible model")
        if slug in seen:
            raise ProtocolError("duplicate model slug")
        seen.add(slug)
        result.append({"slug": slug, "display_name": name})
    return result


def text_request(model, history, catalog):
    """Build HTTP request body for text-only conversation using current catalog."""
    if model not in {m["slug"] for m in catalog}:
        raise ProtocolError("model not in current catalog")
    if not isinstance(history, list) or not history:
        raise ProtocolError("history required")
    items = []
    for msg in history:
        if not isinstance(msg, dict) or msg.get("role") not in ("developer", "user", "assistant"):
            raise ProtocolError("unsupported message role")
        if not isinstance(msg.get("content"), str) or not msg["content"].strip():
            raise ProtocolError("nonempty text required")
        items.append({"role": msg["role"], "content": msg["content"]})
    if items[-1]["role"] != "user":
        raise ProtocolError("last item must be a user message")
    return {"model": model, "input": items, "store": False, "stream": True}


class TextStream:
    """Collect decoded SSE events; no network, automatic retries, or tool execution."""
    def __init__(self):
        self.parts = []
        self.status = "pending"
        self.reason = None

    def accept(self, event):
        if self.status != "pending":
            raise ProtocolError("event after terminal state")
        kind = event.get("type")
        if kind == "response.output_text.delta":
            delta = event.get("delta")
            if not isinstance(delta, str):
                raise ProtocolError("invalid text delta")
            self.parts.append(delta)
        elif kind == "response.completed":
            self.status = "completed"
        elif kind in ("response.failed", "response.incomplete", "error"):
            self.status = {"response.failed": "failed", "response.incomplete": "incomplete", "error": "failed"}[kind]
            response = event.get("response")
            error = response.get("error") if isinstance(response, dict) else None
            code = error.get("code") if isinstance(error, dict) else event.get("code")
            self.reason = code if code in (
                "subscription_sharing_usage_limit_exceeded",
                "subscription_sharing_usage_unavailable",
                "subscription_sharing_user_not_eligible",
            ) else "request_not_completed"

    def finish(self):
        if self.status == "pending":
            self.status = "interrupted"
            self.reason = "missing_completion_event"
        return {"status": self.status, "reason": self.reason,
                "text": "".join(self.parts), "can_continue": self.status == "completed"}
