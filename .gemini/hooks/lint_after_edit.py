import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _extract_file_path(payload: dict) -> str:
    # Gemini CLI AfterTool format
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        fp = tool_input.get("file_path") or tool_input.get("Path") or ""
        if fp:
            return str(fp)
    # Antigravity PostToolUse format (camelCase protojson)
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        if isinstance(args, dict):
            fp = args.get("Path") or args.get("file_path") or ""
            if fp:
                return str(fp)
    return ""


def _find_bin(name: str) -> str | None:
    extra = f"{Path.home() / '.local' / 'bin'}:{Path.home() / '.dotnet' / 'tools'}:{os.environ.get('PATH', '')}"
    return shutil.which(name, path=extra)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        print("{}")
        return

    if not isinstance(payload, dict):
        print("{}")
        return

    file_path = _extract_file_path(payload)
    if not file_path or not Path(file_path).exists():
        print("{}")
        return

    ext = Path(file_path).suffix.lower()
    cmd = None

    ruff_bin = _find_bin("ruff")
    dotnet_bin = _find_bin("dotnet")
    if ext == ".py" and ruff_bin:
        cmd = [ruff_bin, "check", "--output-format", "concise", "--no-fix", file_path]
    elif ext == ".cs" and dotnet_bin:
        cmd = [
            dotnet_bin,
            "format",
            "--verify-no-changes",
            "--no-restore",
            "--include",
            file_path,
        ]

    if not cmd:
        print("{}")
        return

    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=14, check=False
        )
    except subprocess.TimeoutExpired:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "additionalContext": f"LINT TIMEOUT ({file_path}): command timed out after 14s"
                    }
                }
            )
        )
        return

    if res.returncode == 0:
        print("{}")
    else:
        err = (res.stdout + "\n" + res.stderr).strip()[:1500]
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "additionalContext": f"LINT FAILED ({file_path}):\n{err}"
                    }
                }
            )
        )


if __name__ == "__main__":
    main()
