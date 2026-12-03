#!/usr/bin/env python3
"""Tests for token metrics recording, cross-repo token-report, and global Setup.sh."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "mcp"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import local_llm_server  # noqa: E402
import task_cache_server  # noqa: E402


class TokenReportAndGlobalSetupTests(unittest.TestCase):
    def test_metrics_recorded_by_task_cache_and_local_llm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.db"
            conn = task_cache_server.init_db(db_path)
            try:
                cmd = "python3 -c 'print(\"x\" * 4000)'"
                task_cache_server.save_task(conn, "big-log", "Emit 4000 chars", [cmd])
                task_cache_server.run_task(conn, "big-log")
            finally:
                conn.close()

            fake_payload = json.dumps(
                {"choices": [{"message": {"content": "- short bullet"}}]}
            ).encode("utf-8")

            class _FakeResp(io.BytesIO):
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    self.close()

            with (
                mock.patch.dict(os.environ, {"TASK_CACHE_DB": str(db_path)}),
                mock.patch(
                    "urllib.request.urlopen", return_value=_FakeResp(fake_payload)
                ),
            ):
                local_llm_server.local_summarize("A" * 2000)

            check = sqlite3.connect(str(db_path))
            try:
                rows = check.execute(
                    "SELECT source, raw_chars, returned_chars FROM token_metrics ORDER BY id"
                ).fetchall()
            finally:
                check.close()

            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0][0], "task-cache")
            self.assertGreater(rows[0][1], rows[0][2])
            self.assertEqual(rows[1][0], "local-llm")
            self.assertEqual(rows[1][1], 2000)
            self.assertLess(rows[1][2], 50)

            repo_dir = Path(tmp) / "other-repo"
            (repo_dir / "src").mkdir(parents=True)
            (repo_dir / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")
            (repo_dir / "bin").mkdir()
            (repo_dir / "bin" / "dump.bin").write_text("Z" * 4000, encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts" / "token-report.py"),
                    str(repo_dir),
                    "--db",
                    str(db_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn(".geminiignore", proc.stdout)
            self.assertIn("task-cache", proc.stdout)
            self.assertIn("local-llm", proc.stdout)

    def test_setup_global_rewrites_paths(self) -> None:
        with tempfile.TemporaryDirectory() as fake_home:
            env = {
                **os.environ,
                "HOME": fake_home,
                "SKIP_GLOBAL_TOOL_INSTALL": "1",
                "SKIP_REMOTE_SKILLS": "1",
            }
            subprocess.run(
                ["bash", str(REPO_ROOT / "Setup.sh"), "--global", "--presets", "all"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            gemini_dir = Path(fake_home) / ".gemini"
            settings = json.loads(
                (gemini_dir / "settings.json").read_text(encoding="utf-8")
            )

            self.assertEqual(
                settings["mcpServers"]["task-cache"]["args"],
                [str((gemini_dir / "mcp" / "task_cache_server.py").resolve())],
            )
            hook_cmd = settings["hooks"]["AfterTool"][0]["hooks"][0]["command"]
            self.assertIn(
                str((gemini_dir / "hooks" / "lint_after_edit.py").resolve()), hook_cmd
            )
            self.assertTrue(
                (
                    Path(fake_home) / ".local" / "bin" / "gemini-token-report"
                ).is_symlink()
            )

            agy_mcp = json.loads(
                (gemini_dir / "config" / "mcp_config.json").read_text(encoding="utf-8")
            )
            self.assertTrue(
                {
                    "serena",
                    "codetree",
                    "jcodemunch",
                    "ast-grep",
                    "python-refactoring",
                    "docs",
                    "context7",
                    "debugpy",
                    "py-analyzer",
                    "task-cache",
                    "local-llm",
                }
                <= set(agy_mcp["mcpServers"])
            )
            for srv_cfg in agy_mcp["mcpServers"].values():
                self.assertNotIn("includeTools", srv_cfg)
            self.assertTrue((gemini_dir / "config" / "skills.json").is_file())
            self.assertTrue(
                (
                    gemini_dir / "config" / "plugins" / "gemini-setup" / "plugin.json"
                ).is_file()
            )
            self.assertTrue(
                (
                    gemini_dir / "config" / "plugins" / "gemini-setup" / "hooks.json"
                ).is_file()
            )


if __name__ == "__main__":
    unittest.main()
