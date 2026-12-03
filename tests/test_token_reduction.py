#!/usr/bin/env python3
"""Benchmark and unit tests measuring token-usage reduction from this setup."""

from __future__ import annotations

import fnmatch
import io
import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "mcp"))

import local_llm_server  # noqa: E402
import task_cache_server  # noqa: E402


def estimate_tokens(text: str) -> int:
    """Approximate LLM token count (~4 chars/token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def load_ignore_patterns(ignore_path: Path) -> list[str]:
    patterns: list[str] = []
    for raw in ignore_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            patterns.append(line)
    return patterns


def is_ignored(rel_path: str, patterns: list[str]) -> bool:
    parts = Path(rel_path).parts
    for pat in patterns:
        if pat.endswith("/"):
            dir_name = pat.rstrip("/")
            if rel_path.startswith(pat) or dir_name in parts[:-1]:
                return True
        elif fnmatch.fnmatch(Path(rel_path).name, pat) or fnmatch.fnmatch(
            rel_path, pat
        ):
            return True
    return False


def measure_geminiignore_reduction() -> tuple[int, int]:
    patterns = load_ignore_patterns(REPO_ROOT / ".geminiignore")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = {
            "src/app.py": "def add(a: int, b: int) -> int:\n    return a + b\n" * 6,
            "src/Program.cs": 'Console.WriteLine("hello");\n' * 6,
            "bin/app.dll.txt": "BINARY_METADATA\n" * 180,
            "obj/project.assets.json": '{"libraries": {"pkg": "1.0.0"}}\n' * 160,
            ".venv/lib/site.py": "# stdlib site stub\n" * 220,
            "__pycache__/app.cpython-311.pyc": "PYC_CACHE\n" * 120,
            ".gemini/cache/data.db": "SQLITE_CACHE\n" * 120,
        }
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        baseline = sum(estimate_tokens(content) for content in files.values())
        optimized = sum(
            estimate_tokens(content)
            for rel, content in files.items()
            if not is_ignored(rel, patterns)
        )
        return baseline, optimized


def measure_task_cache_reduction() -> tuple[int, int]:
    verbose_line = "INFO compiling module and running suite item..." * 1
    raw_output = "\n".join(f"{i:03d}: {verbose_line}" for i in range(130))
    baseline = estimate_tokens(raw_output)

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "cache.db"
        conn = task_cache_server.init_db(db_path)
        try:
            cmd = (
                'python3 -c \'print("\\n".join(f"{i:03d}: '
                f"{verbose_line}\" for i in range(130)))'"
            )
            task_cache_server.save_task(
                conn, "noisy-build", "Emit 6000+ char log", [cmd]
            )
            res = task_cache_server.run_task(conn, "noisy-build")
            optimized = estimate_tokens(res["output"])
        finally:
            conn.close()
    return baseline, optimized


def measure_local_llm_reduction() -> tuple[int, int]:
    raw_log = "\n".join(
        [
            f"FAIL test_case_{i}: AssertionError expected 200 got 500 at handler.py:{i}"
            for i in range(120)
        ]
    )
    baseline = estimate_tokens(raw_log)
    summary = (
        "- 120 tests failed in handler.py with HTTP 500 instead of 200\n"
        "- Root cause: missing auth header in test fixture\n"
        "- Fix: inject mock token in setUp()"
    )
    fake_payload = json.dumps({"choices": [{"message": {"content": summary}}]}).encode(
        "utf-8"
    )

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    with mock.patch("urllib.request.urlopen", return_value=_FakeResp(fake_payload)):
        out = local_llm_server.local_summarize(raw_log)
    return baseline, estimate_tokens(out)


class TokenReductionTests(unittest.TestCase):
    def test_geminiignore_context_reduction(self) -> None:
        baseline, optimized = measure_geminiignore_reduction()
        saved_pct = (baseline - optimized) / baseline * 100
        self.assertGreaterEqual(saved_pct, 70.0)

    def test_task_cache_output_reduction(self) -> None:
        baseline, optimized = measure_task_cache_reduction()
        saved_pct = (baseline - optimized) / baseline * 100
        self.assertGreaterEqual(saved_pct, 65.0)

    def test_local_llm_summarize_reduction(self) -> None:
        baseline, optimized = measure_local_llm_reduction()
        saved_pct = (baseline - optimized) / baseline * 100
        self.assertGreaterEqual(saved_pct, 80.0)

    def test_settings_and_policy_token_guards(self) -> None:
        settings = json.loads(
            (REPO_ROOT / ".gemini" / "settings.json").read_text(encoding="utf-8")
        )
        self.assertFalse(settings["context"]["includeDirectoryTree"])
        self.assertTrue(settings["ui"]["compactToolOutput"])
        self.assertLessEqual(settings["model"]["compressionThreshold"], 0.4)
        self.assertLessEqual(settings["tools"]["truncateToolOutputThreshold"], 12000)

        thinking = settings["modelConfigs"]["customAliases"]["deterministic-dev"][
            "modelConfig"
        ]["generateContentConfig"]["thinkingConfig"]
        self.assertFalse(thinking["includeThoughts"])

        policy = tomllib.loads(
            (REPO_ROOT / ".gemini" / "policies" / "token-trim.toml").read_text(
                encoding="utf-8"
            )
        )
        denied = {
            name
            for rule in policy.get("rule", [])
            if rule.get("decision") == "deny" and isinstance(rule.get("toolName"), list)
            for name in rule["toolName"]
        }
        self.assertTrue(
            {"google_web_search", "web_fetch", "codebase_investigator"} <= denied
        )

        mcp_servers = settings["mcpServers"]
        self.assertTrue(
            {
                "serena",
                "repomix",
                "ast-grep",
                "codetree",
                "jcodemunch",
                "python-refactoring",
                "context7",
                "debugpy",
                "py-analyzer",
                "docs",
            }
            <= set(mcp_servers)
        )
        self.assertEqual(
            mcp_servers["serena"],
            {
                "command": "serena",
                "args": [
                    "start-mcp-server",
                    "--enable-web-dashboard",
                    "false",
                    "--open-web-dashboard",
                    "false",
                    "--project-from-cwd",
                ],
            },
        )
        self.assertEqual(
            mcp_servers["repomix"],
            {"command": "repomix", "args": ["--mcp"]},
        )
        self.assertEqual(
            mcp_servers["jcodemunch"],
            {"command": "jcodemunch-mcp", "args": ["serve"]},
        )
        self.assertEqual(
            mcp_servers["python-refactoring"],
            {"command": "mcp-python-refactoring", "args": ["server"]},
        )
        self.assertEqual(
            mcp_servers["context7"],
            {"command": "context7-mcp", "args": []},
        )
        self.assertTrue(
            {"ruff-format", "analyze-code", "ty-check"}
            <= set(mcp_servers["py-analyzer"]["includeTools"])
        )
        docs_args = " ".join(mcp_servers["docs"]["args"])
        self.assertIn("BeeWare:", docs_args)
        self.assertTrue(
            (REPO_ROOT / ".gemini" / "skills" / "beeware-toga" / "SKILL.md").is_file()
        )

        rules_text = (REPO_ROOT / "GEMINI.md").read_text(encoding="utf-8")
        self.assertIn("list_tasks", rules_text)
        self.assertIn("run_workflow", rules_text)
        self.assertIn("OnConfirmHandler", rules_text)
        self.assertIn(">=800 chars", rules_text)


def print_report() -> None:
    rows = [
        (".geminiignore scan", *measure_geminiignore_reduction()),
        ("task-cache truncation", *measure_task_cache_reduction()),
        ("local-llm summarize", *measure_local_llm_reduction()),
    ]
    total_base = sum(b for _, b, _ in rows)
    total_opt = sum(o for _, _, o in rows)
    total_pct = (total_base - total_opt) / total_base * 100

    print("Category               | Baseline Tokens | Optimized Tokens | Saved %")
    print("-----------------------+-----------------+------------------+--------")
    for name, base, opt in rows:
        pct = (base - opt) / base * 100
        print(f"{name:<22} | {base:>15} | {opt:>16} | {pct:>6.1f}%")
    print("-----------------------+-----------------+------------------+--------")
    print(f"{'Total':<22} | {total_base:>15} | {total_opt:>16} | {total_pct:>6.1f}%\n")


if __name__ == "__main__":
    print_report()
    unittest.main()
