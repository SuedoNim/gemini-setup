import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))

import local_llm_server as lls  # noqa: E402


class _MockLLMHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        user_msg = body["messages"][-1]["content"]
        resp = {"choices": [{"message": {"content": f"mock-reply:{len(user_msg)}"}}]}
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class LocalLLMServerTests(unittest.TestCase):
    def test_complete_and_summarize_against_mock_server(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), _MockLLMHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        prev_url = os.environ.get("LOCAL_LLM_BASE_URL")
        os.environ["LOCAL_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
        try:
            out = lls.local_complete("hello")
            self.assertEqual(out, "mock-reply:5")

            short_summary = lls.local_summarize("short snippet", instruction="short")
            self.assertEqual(short_summary, "short snippet")

            long_text = "line of log output\n" * 60
            summary = lls.local_summarize(long_text, instruction="short")
            self.assertTrue(summary.startswith("mock-reply:"))

            resp = lls.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "local_complete", "arguments": {"prompt": "hi"}},
                }
            )
            assert resp is not None
            self.assertFalse(resp["result"]["isError"])
            self.assertEqual(resp["result"]["content"][0]["text"], "mock-reply:2")
        finally:
            if prev_url is None:
                os.environ.pop("LOCAL_LLM_BASE_URL", None)
            else:
                os.environ["LOCAL_LLM_BASE_URL"] = prev_url
            server.shutdown()
            server.server_close()

    def test_unreachable_server_returns_error(self) -> None:
        prev_url = os.environ.get("LOCAL_LLM_BASE_URL")
        os.environ["LOCAL_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
        try:
            resp = lls.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "local_complete", "arguments": {"prompt": "hi"}},
                }
            )
            assert resp is not None
            self.assertTrue(resp["result"]["isError"])
            self.assertIn("unreachable", resp["result"]["content"][0]["text"])
        finally:
            if prev_url is None:
                os.environ.pop("LOCAL_LLM_BASE_URL", None)
            else:
                os.environ["LOCAL_LLM_BASE_URL"] = prev_url


if __name__ == "__main__":
    unittest.main()
