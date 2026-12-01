"""Bounded public Responses SSE transport for an explicit connection probe."""
import json
import time
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError
from app.siwc_protocol import RESPONSES, ProtocolError, has_plan_grant, ordinary_provider_egress, consume_accounted_dispatch
from app.siwc_login import NoRedirect

MAX_LINE = 2 * 1024 * 1024
MAX_STREAM = 8 * 1024 * 1024
KNOWN_ERRORS = {
    "subscription_sharing_usage_limit_exceeded",
    "subscription_sharing_usage_unavailable",
    "subscription_sharing_user_not_eligible",
    "subscription_sharing_unsupported_capability",
    "subscription_sharing_route_not_supported",
    "subscription_sharing_invalid_user",
    "subscription_sharing_user_unavailable",
    "chatpass_v2_scope_not_authorized",
    "chatpass_v2_invalid_authorization_context",
}


def completed_response(stream, deadline, first_line=None, on_delta=lambda _:None, stopped=lambda:False):
    """Parse complete SSE frames, preserving the final output for future tool replay."""
    parts, size = [], 0
    while True:
        if stopped(): raise ProtocolError("stopped during stream; result not committed")
        if time.monotonic() >= deadline:
            raise ProtocolError("stream deadline exceeded")
        if first_line is not None:
            raw, first_line = first_line, None
        else:
            raw = stream.readline(MAX_LINE + 1)
        size += len(raw)
        if len(raw) > MAX_LINE or size > MAX_STREAM:
            raise ProtocolError("stream size limit exceeded")
        if not raw:
            raise ProtocolError("stream ended without completion")
        if not raw.endswith(b"\n"):
            raise ProtocolError("truncated SSE line")
        line = raw.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            parts.append(line[5:].lstrip(b" "))
        elif not line and parts:
            try:
                event = json.loads(b"\n".join(parts))
            except (ValueError, UnicodeError):
                raise ProtocolError("invalid SSE event") from None
            parts.clear()
            if not isinstance(event, dict):
                raise ProtocolError("invalid SSE event")
            kind = event.get("type")
            response = event.get("response")
            if kind == "response.output_text.delta" and isinstance(event.get("delta"),str):
                on_delta(event["delta"])
            if kind == "response.completed":
                if (not isinstance(response, dict) or response.get("status") != "completed"
                        or not isinstance(response.get("output"), list)):
                    raise ProtocolError("invalid completed response")
                return response
            if kind in ("response.failed", "response.incomplete", "error"):
                error = response.get("error") if isinstance(response, dict) else None
                code = error.get("code") if isinstance(error, dict) else event.get("code")
                if isinstance(code, str) and code in KNOWN_ERRORS:
                    raise ProtocolError(code)
                raise ProtocolError("terminal event: " + kind)


def unexpected_response(stream):
    # Report only fixed categories and known error codes, never raw headers/body.
    media = stream.headers.get_content_type() if stream.headers.get("Content-Type") else "missing"
    allowed = {"application/json", "application/problem+json", "text/plain",
               "text/html", "application/octet-stream", "application/x-ndjson",
               "application/jsonl", "text/event-stream", "missing"}
    category = media if media in allowed else "other"
    status = stream.getcode()
    status = str(status) if type(status) is int and 100 <= status <= 599 else "unknown"
    detail = "uninspected"
    if media in ("application/json", "application/problem+json"):
        detail = "invalid_or_oversized_json"
        try:
            body = stream.read(65537)
            if len(body) <= 65536:
                obj = json.loads(body)
                detail = "json_other"
                if isinstance(obj, dict):
                    err = obj.get("error")
                    if isinstance(err, dict):
                        code = err.get("code")
                        detail = code if isinstance(code, str) and code in KNOWN_ERRORS else "json_error_other"
                    elif obj.get("object") == "response":
                        state = obj.get("status")
                        detail = "json_response_" + state if state in ("completed","failed","incomplete","in_progress","queued") else "json_response_other"
        except (ValueError, OSError):
            pass
    return "expected SSE response; HTTP=" + status + "; content_type=" + category + "; body=" + detail


def parse_http_response(stream, deadline, on_delta=lambda _:None, stopped=lambda:False):
    if stream.headers.get_content_type() == "text/event-stream":
        return completed_response(stream, deadline, on_delta=on_delta, stopped=stopped)
    if stream.headers.get("Content-Type") is not None:
        raise ProtocolError(unexpected_response(stream))
    # A missing header is not proof of a failed stream. Inspect only the
    # first line and require the normal validated SSE completion event.
    raw = stream.readline(MAX_LINE + 1)
    if len(raw) > MAX_LINE:
        raise ProtocolError("missing Content-Type; body=line_too_large")
    if not raw:
        raise ProtocolError("missing Content-Type; body=empty")
    line = raw.lstrip()
    if raw.startswith((b"data:", b"event:", b":", b"id:", b"retry:")):
        try:
            return completed_response(stream, deadline, first_line=raw, on_delta=on_delta, stopped=stopped)
        except ProtocolError as exc:
            raise ProtocolError("missing Content-Type; body=sse_candidate; " + str(exc)) from None
    if line.startswith((b"{", b"[")):
        # Do not accept JSON as completion in this streaming-only flow.
        detail = "json_candidate"
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                err = obj.get("error")
                if isinstance(err, dict):
                    code = err.get("code")
                    detail = code if isinstance(code, str) and code in KNOWN_ERRORS else "json_error_other"
                elif obj.get("object") == "response":
                    detail = "json_response"
        except (ValueError, UnicodeError):
            pass
    elif line.startswith(b"<"):
        detail = "markup_candidate"
    elif not line:
        detail = "blank_first_line"
    else:
        detail = "other"
    raise ProtocolError("missing Content-Type; body=" + detail)


@ordinary_provider_egress()
def infer_once(session, request, on_delta=lambda _:None, stopped=lambda:False):
    return _infer_network(session,request,on_delta,stopped)


def infer_accounted_once(session,body,*,stopped=lambda:False):
    if type(body) is not bytes or len(body)>MAX_STREAM:raise ProtocolError("ACCOUNTED_REQUEST")
    try:request=json.loads(body.decode("utf-8"))
    except (UnicodeError,ValueError):raise ProtocolError("ACCOUNTED_REQUEST") from None
    if (type(request) is not dict or set(request)!={"model","input","store","stream"}
            or type(request.get("input")) is not list or len(request["input"])!=1
            or type(request["input"][0]) is not dict
            or set(request["input"][0])!={"role","content"}
            or request["input"][0]["role"]!="user"
            or type(request["input"][0]["content"]) is not str
            or not request["input"][0]["content"].strip()
            or json.dumps(request,ensure_ascii=False).encode("utf-8")!=body):
        raise ProtocolError("ACCOUNTED_REQUEST")
    if stopped():raise ProtocolError("ACCOUNTED_DISPATCH_DENIED")
    consume_accounted_dispatch("GPT",body)
    return _infer_network(session,request,stopped=stopped)


def _infer_network(session, request, on_delta=lambda _:None, stopped=lambda:False):
    if time.time() >= session.expires_at or not has_plan_grant(session.scope):
        raise ProtocolError("session expired or permission missing")
    if (request.get("store") is not False or request.get("stream") is not True
            or not isinstance(request.get("input"), list)
            or not isinstance(request.get("model"), str)
            or set(request) - {"model", "input", "store", "stream", "tools"}):
        raise ProtocolError("unsupported probe request")
    body = json.dumps(request, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_STREAM:
        raise ProtocolError("request size limit exceeded")
    req = Request(RESPONSES, data=body, method="POST", headers={
        "Authorization": "Bearer " + session.access_token,
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    })
    try:
        with build_opener(NoRedirect()).open(req, timeout=90) as stream:
            return parse_http_response(stream, time.monotonic() + 180,on_delta,stopped)
    except HTTPError as exc:
        code='unknown';shape='other'
        try:
            raw=exc.read(65537)
            obj=json.loads(raw) if len(raw)<=65536 else None
            if isinstance(obj,dict):
                shape='error' if isinstance(obj.get('error'),dict) else 'detail' if 'detail' in obj else 'object'
                candidate=obj.get('error',{}).get('code') if shape=='error' else None
                if isinstance(candidate,str) and candidate in KNOWN_ERRORS:code=candidate
        except (ValueError,OSError):pass
        raise ProtocolError("Responses HTTP status %d; shape=%s; code=%s" % (exc.code,shape,code)) from None
    except (URLError, OSError):
        raise ProtocolError("Responses transport interrupted") from None


def answer_text(response):
    pieces = []
    for item in response["output"]:
        if not isinstance(item, dict):
            raise ProtocolError("invalid output item")
        if item.get("type") != "message":
            continue
        if item.get("role") != "assistant":
            raise ProtocolError("unexpected message role")
        for content in item.get("content", []):
            if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                pieces.append(content["text"])
    return "".join(pieces)

