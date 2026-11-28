import sys
import unittest

from app.codex_probe import CodexProbe, ProbeError

FAKE = """
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    method = m['method']
    if method == 'initialized':
        continue
    if method == 'initialize':
        result = {'userAgent':'fake'}
    elif method == 'account/read':
        result = {'account':{'type':'chatgpt','email':'secret@example.invalid'},'requiresOpenaiAuth':False}
    elif method == 'model/list':
        result = {'data':[{'id':'synthetic-model'}], 'nextCursor':None}
    else:
        raise AssertionError(method)
    print(json.dumps({'method':'unrelated/event','params':{}}), flush=True)
    print(json.dumps({'id':m['id'],'result':result}), flush=True)
"""


class CodexProbeTests(unittest.TestCase):
    def client(self, source=FAKE, timeout=2):
        return CodexProbe([sys.executable, "-u", "-c", source], timeout)

    def test_handshake_and_summary(self):
        with self.client() as c:
            c.initialize()
            r = c.summary()
            self.assertEqual(r["account_type"], "chatgpt")
            self.assertEqual(r["catalog_count"], 1)
            self.assertFalse(r["inference_verified"])
            self.assertNotIn("secret", repr(r))

    def test_preinit_and_forbidden(self):
        with self.client() as c:
            with self.assertRaises(ProbeError):
                c.summary()
            c.initialize()
            with self.assertRaises(ProbeError):
                c._request("turn/start", {})
            with self.assertRaises(ProbeError):
                c.initialize()

    def test_server_request_stops(self):
        with self.client("import sys; sys.stdin.readline(); print('{\"id\":5,\"method\":\"approval/request\"}',flush=True)") as c:
            with self.assertRaisesRegex(ProbeError, "unsupported interaction"):
                c.initialize()

    def test_invalid_frame(self):
        with self.client("import sys; sys.stdin.readline(); print('not-json',flush=True)") as c:
            with self.assertRaisesRegex(ProbeError, "invalid JSON"):
                c.initialize()

    def test_timeout(self):
        with self.client("import sys,time; sys.stdin.readline(); time.sleep(10)", 0.2) as c:
            with self.assertRaisesRegex(ProbeError, "timeout"):
                c.initialize()

    def test_rpc_error_redacted(self):
        with self.client("import sys; sys.stdin.readline(); print('{\"id\":1,\"error\":{\"message\":\"secret\"}}',flush=True)") as c:
            with self.assertRaisesRegex(ProbeError, "^RPC rejected: initialize$"):
                c.initialize()
