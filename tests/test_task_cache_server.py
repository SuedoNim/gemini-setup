import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))

import task_cache_server as tcs  # noqa: E402


class TaskCacheServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "cache.db"
        self.conn = tcs.init_db(self.db_path)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_save_search_get_list_and_run(self) -> None:
        saved = tcs.save_task(
            self.conn,
            name="hello-py",
            description="Print greeting via python3",
            commands=[f"{sys.executable} -c \"print('hello-cache')\""],
            tags="python,smoke",
            notes="smoke test",
        )
        self.assertEqual(saved["status"], "saved")

        hits = tcs.search_tasks(self.conn, "smoke")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["name"], "hello-py")

        listed = tcs.list_tasks(self.conn)
        self.assertEqual(len(listed), 1)

        task = tcs.get_task(self.conn, "hello-py")
        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual(task["notes"], "smoke test")

        res = tcs.run_task(self.conn, "hello-py")
        self.assertEqual(res["returncode"], 0)
        self.assertIn("hello-cache", res["output"])

    def test_stdio_protocol_roundtrip(self) -> None:
        env = dict(os.environ, TASK_CACHE_DB=str(self.db_path))
        requests = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "save_task",
                            "arguments": {
                                "name": "t1",
                                "description": "desc",
                                "commands": ["echo ok"],
                            },
                        },
                    }
                ),
            ]
        ) + "\n"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "mcp" / "task_cache_server.py")],
            input=requests,
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]["id"], 1)
        self.assertEqual(len(lines[1]["result"]["tools"]), 5)
        self.assertFalse(lines[2]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
