#!/usr/bin/env python3
"""Cross-repo reporter for Gemini CLI configuration status and token savings."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

MAX_SCAN_BYTES = 512 * 1024
DEFAULT_IGNORE = Path(__file__).resolve().parent.parent / ".geminiignore"


def estimate_tokens(char_count: int) -> int:
    if char_count <= 0:
        return 0
    return max(1, (char_count + 3) // 4)


def load_ignore_patterns(repo_dir: Path) -> tuple[list[str], Path | None]:
    candidates = [
        repo_dir / ".geminiignore",
        Path.home() / ".gemini" / ".geminiignore",
        DEFAULT_IGNORE,
    ]
    for path in candidates:
        if path.is_file():
            patterns = [
                line.strip()
                for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            return patterns, path
    return [], None


def is_ignored(rel_path: str, patterns: list[str]) -> bool:
    parts = Path(rel_path).parts
    name = Path(rel_path).name
    for pat in patterns:
        if pat.endswith("/"):
            dir_name = pat.rstrip("/")
            if rel_path.startswith(pat) or dir_name in parts[:-1]:
                return True
        elif fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
            return True
    return False


def scan_repo_tokens(repo_dir: Path, patterns: list[str]) -> tuple[int, int, int, int]:
    total_chars = 0
    kept_chars = 0
    total_files = 0
    kept_files = 0

    for root, dirs, files in os.walk(repo_dir):
        if ".git" in dirs:
            dirs.remove(".git")
        for fname in files:
            fpath = Path(root) / fname
            if fpath.is_symlink():
                continue
            try:
                size = fpath.stat().st_size
            except OSError:
                continue
            sample_size = min(size, MAX_SCAN_BYTES)
            total_chars += sample_size
            total_files += 1
            rel = str(fpath.relative_to(repo_dir)).replace(os.sep, "/")
            if not is_ignored(rel, patterns):
                kept_chars += sample_size
                kept_files += 1

    return (
        estimate_tokens(total_chars),
        estimate_tokens(kept_chars),
        total_files,
        kept_files,
    )


def read_db_metrics(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "token_metrics" not in tables:
            return []
        rows = conn.execute(
            """
            SELECT source,
                   COUNT(*) AS calls,
                   COALESCE(SUM(raw_chars), 0) AS raw_chars,
                   COALESCE(SUM(returned_chars), 0) AS returned_chars
            FROM token_metrics
            GROUP BY source
            ORDER BY source
            """
        ).fetchall()
        return [
            {
                "source": r["source"],
                "calls": r["calls"],
                "baseline_tokens": estimate_tokens(r["raw_chars"]),
                "returned_tokens": estimate_tokens(r["returned_chars"]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def check_settings(settings_path: Path) -> dict[str, Any]:
    if not settings_path.is_file():
        return {"exists": False}
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except Exception:
        return {"exists": True, "valid": False}

    guards = (
        data.get("context", {}).get("includeDirectoryTree") is False
        and data.get("ui", {}).get("compactToolOutput") is True
    )
    servers = list(data.get("mcpServers", {}).keys())
    return {
        "exists": True,
        "valid": True,
        "guards_active": guards,
        "mcp_servers": servers,
    }


def format_report(repo_dir: Path, db_path: Path) -> str:
    patterns, ignore_src = load_ignore_patterns(repo_dir)
    base_tok, opt_tok, total_files, kept_files = scan_repo_tokens(repo_dir, patterns)
    db_rows = read_db_metrics(db_path)

    global_cfg = check_settings(Path.home() / ".gemini" / "settings.json")
    local_cfg = check_settings(repo_dir / ".gemini" / "settings.json")

    lines = [
        f"Repo: {repo_dir}",
        f"Global config (~/.gemini/settings.json): {'ACTIVE' if global_cfg.get('guards_active') else 'INACTIVE/MISSING'}",
        f"Repo config   (.gemini/settings.json):   {'ACTIVE' if local_cfg.get('guards_active') else 'INACTIVE/MISSING'}",
        f"Ignore rules: {ignore_src if ignore_src else 'none'} ({kept_files}/{total_files} files kept)",
        "",
        "Source         | Calls | Baseline Tokens | Returned/Kept | Saved %",
        "---------------+-------+-----------------+---------------+--------",
    ]

    repo_pct = ((base_tok - opt_tok) / base_tok * 100) if base_tok else 0.0
    lines.append(
        f"{'.geminiignore':<14} | {'scan':>5} | {base_tok:>15} | {opt_tok:>13} | {repo_pct:>6.1f}%"
    )

    total_base = base_tok
    total_opt = opt_tok
    for row in db_rows:
        b = row["baseline_tokens"]
        r = row["returned_tokens"]
        total_base += b
        total_opt += r
        pct = ((b - r) / b * 100) if b else 0.0
        lines.append(
            f"{row['source']:<14} | {row['calls']:>5} | {b:>15} | {r:>13} | {pct:>6.1f}%"
        )

    total_pct = ((total_base - total_opt) / total_base * 100) if total_base else 0.0
    lines.append("---------------+-------+-----------------+---------------+--------")
    lines.append(
        f"{'Total':<14} | {'':>5} | {total_base:>15} | {total_opt:>13} | {total_pct:>6.1f}%"
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Report Gemini CLI token savings.")
    parser.add_argument("repo_dir", nargs="?", default=".", help="Repository path to inspect")
    parser.add_argument(
        "--db",
        default=os.environ.get("TASK_CACHE_DB", str(Path.home() / ".gemini" / "task-cache.db")),
        help="Path to task-cache SQLite database",
    )
    args = parser.parse_args()
    repo_dir = Path(args.repo_dir).resolve()
    db_path = Path(args.db).expanduser()
    print(format_report(repo_dir, db_path))


if __name__ == "__main__":
    main()
