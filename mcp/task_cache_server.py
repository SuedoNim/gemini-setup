#!/usr/bin/env python3
"""Minimal stdio MCP server providing a local SQLite task cache."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "task-cache", "version": "0.1.0"}
MAX_OUTPUT_CHARS = 1500


def get_db_path() -> Path:
    default_path = Path.home() / ".gemini" / "task-cache.db"
    return Path(os.environ.get("TASK_CACHE_DB", str(default_path))).expanduser()


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            name TEXT PRIMARY KEY,
            description TEXT NOT NULL,
            commands_json TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS token_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            raw_chars INTEGER NOT NULL,
            returned_chars INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def record_metric(conn: sqlite3.Connection, source: str, raw_chars: int, returned_chars: int) -> None:
    conn.execute(
        "INSERT INTO token_metrics (source, raw_chars, returned_chars, created_at) VALUES (?, ?, ?, ?)",
        (source, int(raw_chars), int(returned_chars), datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def save_task(
    conn: sqlite3.Connection,
    name: str,
    description: str,
    commands: list[str],
    tags: str = "",
    notes: str = "",
) -> dict[str, Any]:
    if not name.strip():
        raise ValueError("Task name must not be empty.")
    if not isinstance(commands, list) or not commands or not all(isinstance(c, str) and c.strip() for c in commands):
        raise ValueError("commands must be a non-empty list of command strings.")

    updated_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO tasks (name, description, commands_json, tags, notes, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            description = excluded.description,
            commands_json = excluded.commands_json,
            tags = excluded.tags,
            notes = excluded.notes,
            updated_at = excluded.updated_at
        """,
        (name.strip(), description.strip(), json.dumps(commands), tags.strip(), notes.strip(), updated_at),
    )
    conn.commit()
    return {"status": "saved", "name": name.strip(), "updated_at": updated_at}


def search_tasks(conn: sqlite3.Connection, query: str, limit: int = 5) -> list[dict[str, str]]:
    pattern = f"%{query.strip()}%"
    rows = conn.execute(
        """
        SELECT name, description, tags
        FROM tasks
        WHERE name LIKE ? COLLATE NOCASE
           OR description LIKE ? COLLATE NOCASE
           OR tags LIKE ? COLLATE NOCASE
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (pattern, pattern, pattern, max(1, int(limit))),
    ).fetchall()
    return [{"name": r["name"], "description": r["description"], "tags": r["tags"]} for r in rows]


def get_task(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT name, description, commands_json, tags, notes, updated_at FROM tasks WHERE name = ?",
        (name.strip(),),
    ).fetchone()
    if row is None:
        return None
    return {
        "name": row["name"],
        "description": row["description"],
        "commands": json.loads(row["commands_json"]),
        "tags": row["tags"],
        "notes": row["notes"],
        "updated_at": row["updated_at"],
    }


def list_tasks(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute("SELECT name, description FROM tasks ORDER BY updated_at DESC").fetchall()
    return [{"name": r["name"], "description": r["description"]} for r in rows]


def run_task(
    conn: sqlite3.Connection,
    name: str,
    cwd: str | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    task = get_task(conn, name)
    if task is None:
        raise ValueError(f"Task '{name}' not found.")

    outputs: list[str] = []
    last_rc = 0
    work_dir = cwd or None

    for cmd in task["commands"]:
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout)),
            )
        except subprocess.TimeoutExpired:
            outputs.append(f"$ {cmd}\n[TIMEOUT after {timeout}s]")
            last_rc = 124
            break

        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        outputs.append(f"$ {cmd}\n{combined}" if combined else f"$ {cmd}")
        last_rc = proc.returncode
        if proc.returncode != 0:
            break

    raw_merged = "\n".join(outputs).strip()
    merged = raw_merged
    if len(merged) > MAX_OUTPUT_CHARS:
        merged = merged[:MAX_OUTPUT_CHARS] + "\n...[truncated]"
    record_metric(conn, "task-cache", len(raw_merged), len(merged))
    return {"name": task["name"], "returncode": last_rc, "output": merged}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "save_task",
        "description": "Save or update a repeatable shell workflow in the local SQLite cache.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Unique short task identifier."},
                "description": {"type": "string", "description": "Concise description of what the task does."},
                "commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered shell commands to execute.",
                },
                "tags": {"type": "string", "description": "Comma-separated tags.", "default": ""},
                "notes": {"type": "string", "description": "Optional caveats or notes.", "default": ""},
            },
            "required": ["name", "description", "commands"],
        },
    },
    {
        "name": "search_tasks",
        "description": "Search cached tasks by name, description, or tags.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Case-insensitive search text."},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_task",
        "description": "Fetch full details and commands for a cached task.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "run_task",
        "description": "Execute a cached task's commands sequentially and return truncated output.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "cwd": {"type": "string", "description": "Optional working directory."},
                "timeout": {"type": "integer", "default": 60},
            },
            "required": ["name"],
        },
    },
    {
        "name": "list_tasks",
        "description": "List all cached task names and descriptions.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def dispatch_tool(conn: sqlite3.Connection, tool_name: str, args: dict[str, Any]) -> Any:
    if tool_name == "save_task":
        return save_task(
            conn,
            name=args["name"],
            description=args["description"],
            commands=args["commands"],
            tags=args.get("tags", ""),
            notes=args.get("notes", ""),
        )
    if tool_name == "search_tasks":
        return search_tasks(conn, query=args["query"], limit=args.get("limit", 5))
    if tool_name == "get_task":
        task = get_task(conn, name=args["name"])
        if task is None:
            raise ValueError(f"Task '{args['name']}' not found.")
        return task
    if tool_name == "run_task":
        return run_task(
            conn,
            name=args["name"],
            cwd=args.get("cwd"),
            timeout=args.get("timeout", 60),
        )
    if tool_name == "list_tasks":
        return list_tasks(conn)
    raise ValueError(f"Unknown tool: {tool_name}")


def handle_request(conn: sqlite3.Connection, req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = req.get("params") or {}
        tool_name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            result = dispatch_tool(conn, tool_name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    conn = init_db(get_db_path())
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
                continue

            resp = handle_request(conn, req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
