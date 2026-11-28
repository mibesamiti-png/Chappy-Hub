"""First-stage Codex app-server probe. No inference, login or browser access."""
import json
import queue
import subprocess
import threading
import time

MAX_LINE = 2 * 1024 * 1024


class ProbeError(RuntimeError):
    pass



def native_executable(value):
    """Validate an explicitly chosen installed executable; no shell wrapper."""
    import os
    import pathlib
    if not isinstance(value, str) or not value.strip():
        raise ProbeError("missing executable")
    path = pathlib.Path(value).resolve()
    if not path.is_file() or path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        raise ProbeError("native executable required")
    if os.name == "nt" and path.suffix.lower() != ".exe":
        raise ProbeError("native executable required")
    return path


class CodexProbe:
    """Bounded JSONL stdio handshake; only allow read-only startup RPCs."""
    def __init__(self, argv, timeout=15):
        self.argv = list(argv)
        self.timeout = timeout
        self.process = None
        self.messages = queue.Queue(maxsize=128)
        self.stop = threading.Event()
        self.next_id = 0
        self.initialized = False

    def __enter__(self):
        self.process = subprocess.Popen(
            self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False,
        )
        threading.Thread(target=self._read, daemon=True).start()
        return self

    def _put(self, item):
        while not self.stop.is_set():
            try:
                self.messages.put(item, timeout=0.1)
                return
            except queue.Full:
                pass

    def _read(self):
        try:
            while not self.stop.is_set():
                line = self.process.stdout.readline(MAX_LINE + 1)
                if not line:
                    self._put(None)
                    return
                if len(line) > MAX_LINE or not line.endswith(b"\n"):
                    self._put(ProbeError("invalid frame size"))
                    return
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError):
                    self._put(ProbeError("invalid JSON frame"))
                    return
                if not isinstance(message, dict):
                    self._put(ProbeError("invalid message"))
                    return
                self._put(message)
        except (OSError, ValueError):
            self._put(None)

    def _send(self, message):
        try:
            self.process.stdin.write(
                (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise ProbeError("server connection closed") from None

    def _request(self, method, params):
        allowed = {"account/read", "model/list"}
        if method == "initialize":
            if self.initialized or self.next_id:
                raise ProbeError("already initialized")
        elif not self.initialized or method not in allowed:
            raise ProbeError("method not permitted in connection probe")
        self.next_id += 1
        rid = self.next_id
        self._send({"id": rid, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProbeError("RPC timeout: " + method)
            try:
                msg = self.messages.get(timeout=remaining)
            except queue.Empty:
                raise ProbeError("RPC timeout: " + method) from None
            if msg is None:
                raise ProbeError("server exited")
            if isinstance(msg, ProbeError):
                raise msg
            # Never auto-approve a server-initiated request.
            if "method" in msg and "id" in msg:
                raise ProbeError("server requested unsupported interaction")
            if msg.get("id") != rid or "method" in msg:
                continue
            if "error" in msg:
                raise ProbeError("RPC rejected: " + method)
            if not isinstance(msg.get("result"), dict):
                raise ProbeError("invalid RPC result")
            return msg["result"]

    def initialize(self):
        self._request("initialize", {"clientInfo": {
            "name": "chappy_hub", "title": "Chappy Hub", "version": "0.14.0-dev"}})
        self._send({"method": "initialized", "params": {}})
        self.initialized = True

    def summary(self):
        if not self.initialized:
            raise ProbeError("not initialized")
        info = self._request("account/read", {"refreshToken": False})
        account = info.get("account")
        kind = account.get("type") if isinstance(account, dict) else None
        if kind not in ("chatgpt", "apiKey"):
            kind = "none_or_other"
        catalog = self._request("model/list", {"limit": 100, "includeHidden": False})
        rows = catalog.get("data")
        if not isinstance(rows, list):
            raise ProbeError("invalid model catalog")
        return {
            "scope": "codex_startup_probe",
            "initialized": True,
            "account_type": kind,
            "requires_openai_auth": info.get("requiresOpenaiAuth") is True,
            "catalog_count": len(rows),
            "catalog_has_more": bool(catalog.get("nextCursor")),
            "inference_verified": False,
        }

    def __exit__(self, *exc):
        self.stop.set()
        if self.process is None:
            return
        p = self.process
        try:
            p.stdin.close()
            p.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            p.terminate()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        finally:
            p.stdout.close()
