import unittest
from unittest.mock import patch
from app.github_mcp_bridge import GitHubReadBridge
from dev_siwc_github_probe import run_roundtrip, OWNER, REPO, REF, PATH, EXPECTED
from dev_github_mcp_bridge_test import SCHEMA

class LiveProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_requests(self):
        b=GitHubReadBridge(OWNER,REPO,REF)
        b.bind([SCHEMA])
        call={"type":"function_call","name":"get_file_contents","namespace":"github","status":"completed",
              "call_id":"call_test","arguments":'{"path":"'+PATH+'"}'}
        responses=[{"status":"completed","output":[call]},
            {"status":"completed","output":[{"type":"message","role":"assistant",
              "content":[{"type":"output_text","text":EXPECTED}]}]}]
        report={"requests":0}
        async def invoke(name,args):
            self.assertEqual(args["path"],PATH)
            return {"content":[{"type":"resource","resource":{"text":EXPECTED+"\n"}}]}
        with patch("dev_siwc_github_probe.infer_once",side_effect=responses) as infer:
            await run_roundtrip(None,[{"slug":"x","display_name":"X"}],"x",b,invoke,report)
        self.assertTrue(report["ok"])
        self.assertEqual(infer.call_count,2)
        first,second=[c.args[1] for c in infer.call_args_list]
        self.assertNotIn(EXPECTED,str(first))
        self.assertEqual(second["input"][-1]["call_id"],"call_test")

    async def test_no_second_request_when_wrong_file(self):
        b=GitHubReadBridge(OWNER,REPO,REF)
        b.bind([SCHEMA])
        call={"type":"function_call","name":"get_file_contents","namespace":"github","status":"completed",
              "call_id":"call_test","arguments":'{"path":"README.md"}'}
        async def invoke(*args):
            self.fail("unexpected read")
        from app.siwc_protocol import ProtocolError
        with patch("dev_siwc_github_probe.infer_once",return_value={"status":"completed","output":[call]}) as infer:
            with self.assertRaises(ProtocolError):
                await run_roundtrip(None,[{"slug":"x","display_name":"X"}],"x",b,invoke,{"requests":0})
        self.assertEqual(infer.call_count,1)


class TokenInputTests(unittest.TestCase):
    def test_normalize(self):
        from dev_siwc_github_probe import normalize_token
        self.assertEqual(normalize_token("  synthetic-token \n"), "synthetic-token")

    def test_invalid_and_cancel_redacted(self):
        from dev_siwc_github_probe import normalize_token
        from app.siwc_protocol import ProtocolError
        for value in (None, "", " ", "synthetic secret", "synthetic\x00secret", "日本語"):
            with self.assertRaises(ProtocolError) as exc:
                normalize_token(value)
            self.assertNotIn("synthetic", str(exc.exception))
