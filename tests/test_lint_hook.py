import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK_PATH = (
    Path(__file__).resolve().parents[1] / ".gemini" / "hooks" / "lint_after_edit.py"
)


class LintHookTests(unittest.TestCase):
    def run_hook(self, payload: str) -> dict:
        proc = subprocess.run(
            [sys.executable, str(HOOK_PATH)],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout.strip())

    def test_invalid_json_returns_empty_object(self) -> None:
        self.assertEqual(self.run_hook("not json"), {})

    def test_missing_file_returns_empty_object(self) -> None:
        payload = json.dumps({"tool_input": {"file_path": "/nonexistent/file.py"}})
        self.assertEqual(self.run_hook(payload), {})

    def test_valid_python_file_passes_or_skips_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            py_file = Path(tmp) / "ok.py"
            py_file.write_text("x = 1\n", encoding="utf-8")
            payload = json.dumps({"tool_input": {"file_path": str(py_file)}})
            self.assertEqual(self.run_hook(payload), {})

    def test_antigravity_post_tool_use_payload_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            py_file = Path(tmp) / "ok_agy.py"
            py_file.write_text("y = 2\n", encoding="utf-8")
            payload = json.dumps(
                {"toolCall": {"name": "edit_file", "args": {"Path": str(py_file)}}}
            )
            self.assertEqual(self.run_hook(payload), {})


if __name__ == "__main__":
    unittest.main()
