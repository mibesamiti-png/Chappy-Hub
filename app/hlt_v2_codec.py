"""CQ2 G1 candidate codec. No transport, journal, provider or permission activation.

Frozen G0 manifest defines outer v2 bytes. Existing v1 stage identifiers and
semantic validators are reused explicitly; no v1 fallback or record migration.
"""
import hashlib
import hmac
import json
import re
from app import hlt_local as legacy

PROFILE_SHA256 = "3867576122e5775d84b4084f80399326696ca36e25f59a8250ca1111d285a22a"
FRAME_BYTES = 65536
PAYLOAD_BYTES = 32768
MAX_DEPTH = 32
REQ = legacy.REQ_KEYS | {"profile_sha256"}
RES = legacy.RES_KEYS | {"profile_sha256"}
REQUEST_DOMAIN = b"CQ01-HLT-V2-REQUEST"
RESPONSE_DOMAIN = b"CQ01-HLT-V2-RESPONSE"
REQUEST_ID_DOMAIN = b"CQ01-HLT-V2-REQUEST-ID"
JOURNAL_RESULT_DOMAIN = b"CQ01-HLT-V2-JOURNAL-RESULT"


class CodecError(ValueError):
    def __init__(self, category, detail):
        self.category = category
        self.detail = detail
        super().__init__(category + ":" + detail)


def require(condition, category, detail):
    if not condition:
        raise CodecError(category, detail)


def _shape(value, depth=0):
    t = type(value)
    if t in (dict, list):
        require(depth < MAX_DEPTH, "MALFORMED", "DEPTH")
        if t is dict:
            for k, v in value.items():
                require(type(k) is str, "MALFORMED", "KEY")
                _shape(k, depth + 1)
                _shape(v, depth + 1)
        else:
            for v in value:
                _shape(v, depth + 1)
    elif t is str:
        require(not any(0xD800 <= ord(c) <= 0xDFFF for c in value),
                "MALFORMED", "SURROGATE")
    elif t is int:
        require(-(2**63) <= value < 2**63, "MALFORMED", "INT64")
    else:
        require(value is None or t is bool, "MALFORMED", "TYPE")


def canonical(value):
    _shape(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":")).encode("utf-8")


def _depth_scan(raw):
    # ASCII structural bytes cannot appear inside a UTF-8 multibyte sequence.
    quoted = escaped = False
    depth = 0
    for ch in raw:
        if quoted:
            if escaped:
                escaped = False
            elif ch == 92:
                escaped = True
            elif ch == 34:
                quoted = False
        elif ch == 34:
            quoted = True
        elif ch in (91, 123):
            depth += 1
            require(depth <= MAX_DEPTH, "MALFORMED", "DEPTH")
        elif ch in (93, 125):
            depth -= 1
            require(depth >= 0, "MALFORMED", "STRUCTURE")
    require(depth == 0 and not quoted, "MALFORMED", "STRUCTURE")


def decode(raw, *, ceiling=FRAME_BYTES):
    require(type(raw) is bytes and type(ceiling) is int and 0 < ceiling <= FRAME_BYTES,
            "MALFORMED", "RAW")
    require(0 < len(raw) <= ceiling, "CAPACITY", "RAW_BYTES")
    _depth_scan(raw)
    def unique(items):
        out = {}
        for k, v in items:
            require(k not in out, "MALFORMED", "DUPLICATE_KEY")
            out[k] = v
        return out
    def no_number(_):
        raise CodecError("MALFORMED", "FLOAT_OR_NONFINITE")
    def int64(s):
        require(len(s) <= 20, "MALFORMED", "INT64")
        n = int(s)
        require(-(2**63) <= n < 2**63, "MALFORMED", "INT64")
        return n
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                           parse_float=no_number, parse_constant=no_number, parse_int=int64)
    except CodecError:
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise CodecError("MALFORMED", "JSON") from None
    require(canonical(value) == raw, "MALFORMED", "NONCANONICAL")
    return value


def verify_manifest(raw):
    value = decode(raw)
    require(type(value) is dict and hashlib.sha256(raw).hexdigest() == PROFILE_SHA256,
            "PROFILE_MISMATCH", "MANIFEST")
    return value


def _domain_digest(domain, value):
    return hashlib.sha256(domain + b"\0" + canonical(value)).hexdigest()


def request_digest(unsigned):
    return _domain_digest(REQUEST_ID_DOMAIN, unsigned)


def journal_result_digest(result):
    return _domain_digest(JOURNAL_RESULT_DOMAIN, result)


def _keys(value, expected):
    return type(value) is dict and set(value) == expected


def _hex(value, n):
    return type(value) is str and re.fullmatch("[0-9a-f]{%d}" % n, value) is not None


def _mac(domain, key, value):
    require(type(key) is bytes and len(key) == 32, "UNAUTHENTICATED", "KEY")
    return hmac.new(key, domain + b"\0" + canonical(value), hashlib.sha256).hexdigest()


def _binding(unsigned, role):
    fields = REQ if role == "request" else RES
    require(_keys(unsigned, fields) and type(unsigned["v"]) is int and unsigned["v"] == 2
            and unsigned["kind"] == role, "MALFORMED", "ENVELOPE")
    require(unsigned["profile_sha256"] == PROFILE_SHA256,
            "PROFILE_MISMATCH", "PROFILE")
    require(all(_hex(unsigned[k], 32) for k in ("pairing_id", "session_id", "request_id"))
            and type(unsigned["op"]) is str and unsigned["op"] in legacy.OPS
            and type(unsigned["body"]) is dict, "MALFORMED", "BINDING")


def _request_shape(unsigned, pairing_id, session_id, now):
    _binding(unsigned, "request")
    require(unsigned["pairing_id"] == pairing_id and unsigned["session_id"] == session_id,
            "UNAUTHENTICATED", "SESSION")
    require(type(now) is int and type(unsigned["issued"]) is int
            and 0 < unsigned["issued"] < 2**63, "MALFORMED", "CLOCK")
    require(abs(now - unsigned["issued"]) <= 60, "STALE", "CLOCK")
    # Reuse the unchanged stage/operation shapes without signing or sending v1.
    old = {k: v for k, v in unsigned.items() if k != "profile_sha256"}
    old["v"] = 1
    try:
        legacy.validate_request(old, pairing_id, session_id, now)
    except (legacy.HLTError, TypeError, KeyError):
        raise CodecError("MALFORMED", "REQUEST_BODY") from None
    if unsigned["op"] == "tick" and unsigned["body"]["response"] is not None:
        payload = unsigned["body"]["response"]["payload"]
        require(len(canonical(payload)) <= PAYLOAD_BYTES, "CAPACITY", "DECISION_PAYLOAD")


def _signed(unsigned, key, role):
    _binding(unsigned, role)
    domain = REQUEST_DOMAIN if role == "request" else RESPONSE_DOMAIN
    raw = canonical(dict(unsigned, mac=_mac(domain, key, unsigned)))
    require(len(raw) <= FRAME_BYTES, "CAPACITY", "SIGNED_FRAME")
    return raw


def _verified(raw, key, role):
    obj = decode(raw)
    fields = REQ if role == "request" else RES
    require(_keys(obj, fields | {"mac"}), "MALFORMED", "ENVELOPE")
    unsigned = dict(obj)
    tag = unsigned.pop("mac")
    domain = REQUEST_DOMAIN if role == "request" else RESPONSE_DOMAIN
    require(_hex(tag, 64) and hmac.compare_digest(tag, _mac(domain, key, unsigned)),
            "UNAUTHENTICATED", "MAC")
    _binding(unsigned, role)
    return unsigned


def sign_request(unsigned, key, *, pairing_id, session_id, now):
    _request_shape(unsigned, pairing_id, session_id, now)
    return _signed(unsigned, key, "request")


def verify_request(raw, key, *, pairing_id, session_id, now):
    unsigned = _verified(raw, key, "request")
    _request_shape(unsigned, pairing_id, session_id, now)
    return unsigned


def sign_response(request, body, key):
    # Caller must independently authorize release and commit. No authority here.
    _binding(request, "request")
    unsigned = dict(v=2, kind="response", profile_sha256=PROFILE_SHA256,
                    request_sha256=request_digest(request), body=body,
                    **{k: request[k] for k in ("pairing_id","session_id","request_id","op","seq")})
    return _signed(unsigned, key, "response")


def verify_response_envelope(raw, key, request):
    _binding(request, "request")
    unsigned = _verified(raw, key, "response")
    require(all(type(unsigned[k]) is type(request[k]) and unsigned[k] == request[k]
                for k in ("pairing_id","session_id","request_id","op","seq"))
            and _hex(unsigned["request_sha256"], 64)
            and hmac.compare_digest(unsigned["request_sha256"], request_digest(request)),
            "UNAUTHENTICATED", "RESPONSE_BINDING")
    return unsigned["body"]
