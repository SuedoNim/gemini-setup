import json
import shutil
import subprocess
import sys
from pathlib import Path

def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return

    file_path = payload.get("tool_input", {}).get("file_path", "")
    if not file_path or not Path(file_path).exists():
        print("{}")
        return

    ext = Path(file_path).suffix.lower()
    cmd = None

    if ext == ".py" and shutil.which("ruff"):
        cmd = ["ruff", "check", "--output-format", "concise", "--no-fix", file_path]
    elif ext == ".cs" and shutil.which("dotnet"):
        cmd = [
            "dotnet",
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
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=14)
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