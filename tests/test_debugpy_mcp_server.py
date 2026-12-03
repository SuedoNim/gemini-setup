"""Unit and integration tests for mcp/debugpy_mcp_server.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_PATH = REPO_ROOT / "mcp" / "debugpy_mcp_server.py"


class DebugpyMcpServerTests(unittest.TestCase):
    def _rpc(self, proc: subprocess.Popen[str], req_id: int, method: str, params: dict | None = None) -> dict:
        if proc.stdin is None or proc.stdout is None:
            raise RuntimeError("Missing stdio pipes")
        payload: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())

    def test_launch_breakpoint_inspect_evaluate_and_continue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "target.py"
            sample.write_text(
                "def calc(x: int, y: int) -> int:\n"
                "    acc = x + y\n"
                "    doubled = acc * 2\n"
                "    return doubled\n\n"
                "print(calc(3, 7))\n",
                encoding="utf-8",
            )

            proc = subprocess.Popen(
                [sys.executable, str(SERVER_PATH)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                init = self._rpc(proc, 1, "initialize")
                self.assertEqual(init["result"]["serverInfo"]["name"], "debugpy-mcp")

                tools_resp = self._rpc(proc, 2, "tools/list")
                tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
                self.assertTrue(
                    {"debug_launch", "debug_set_breakpoints", "debug_inspect", "debug_step", "debug_evaluate"}
                    <= tool_names
                )

                launch_resp = self._rpc(
                    proc,
                    3,
                    "tools/call",
                    {
                        "name": "debug_launch",
                        "arguments": {
                            "program": str(sample),
                            "breakpoints": {str(sample): [3]},
                        },
                    },
                )
                self.assertFalse(launch_resp["result"]["isError"])
                launch_data = json.loads(launch_resp["result"]["content"][0]["text"])
                self.assertEqual(launch_data["status"], "stopped")
                self.assertEqual(launch_data["state"]["locals"]["acc"], "10")
                self.assertEqual(launch_data["state"]["frames"][0]["line"], 3)

                eval_resp = self._rpc(
                    proc,
                    4,
                    "tools/call",
                    {"name": "debug_evaluate", "arguments": {"expression": "acc * 5"}},
                )
                eval_data = json.loads(eval_resp["result"]["content"][0]["text"])
                self.assertEqual(eval_data["result"], "50")

                cont_resp = self._rpc(
                    proc,
                    5,
                    "tools/call",
                    {"name": "debug_step", "arguments": {"action": "continue"}},
                )
                cont_data = json.loads(cont_resp["result"]["content"][0]["text"])
                self.assertIn(cont_data["status"], {"exited", "terminated"})
                self.assertIn("20", cont_data.get("output", ""))
            finally:
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
