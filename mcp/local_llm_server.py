#!/usr/bin/env python3
"""Minimal stdio MCP server for offloading work to an OpenAI-compatible local LLM."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "local-llm", "version": "0.1.0"}


DEFAULT_MIN_SUMMARIZE_CHARS = 800


def get_config() -> tuple[str, str, str, int]:
    base_url = os.environ.get("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1").rstrip(
        "/"
    )
    model = os.environ.get("LOCAL_LLM_MODEL", "ibm-granite/granite-4.0-micro-GGUF")
    api_key = os.environ.get("LOCAL_LLM_API_KEY", "")
    timeout = int(os.environ.get("LOCAL_LLM_TIMEOUT", "60"))
    return base_url, model, api_key, timeout


def get_min_summarize_chars() -> int:
    return max(
        0,
        int(
            os.environ.get(
                "LOCAL_LLM_MIN_SUMMARIZE_CHARS", str(DEFAULT_MIN_SUMMARIZE_CHARS)
            )
        ),
    )


def local_complete(
    prompt: str,
    system: str = "",
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> str:
    base_url, model, api_key, timeout = get_config()
    messages: list[dict[str, str]] = []
    if system.strip():
        messages.append({"role": "system", "content": system.strip()})
    messages.append({"role": "user", "content": prompt})

    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "stream": False,
        }
    ).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Local LLM HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Local LLM unreachable at {base_url}: {exc.reason}"
        ) from exc

    choices = payload.get("choices") or []
    if not choices:
        raise RuntimeError("Local LLM returned no choices.")
    content = choices[0].get("message", {}).get("content")
    if content is None:
        raise RuntimeError("Local LLM returned empty message content.")
    return str(content).strip()


def _record_metric(source: str, raw_chars: int, returned_chars: int) -> None:
    db_path = Path(
        os.environ.get("TASK_CACHE_DB", str(Path.home() / ".gemini" / "task-cache.db"))
    ).expanduser()
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        try:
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
            conn.execute(
                "INSERT INTO token_metrics (source, raw_chars, returned_chars, created_at) VALUES (?, ?, ?, ?)",
                (
                    source,
                    int(raw_chars),
                    int(returned_chars),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def local_summarize(
    text: str,
    instruction: str = "Summarize concisely in <=5 bullets",
) -> str:
    stripped = text.strip()
    if len(stripped) < get_min_summarize_chars():
        _record_metric("local-llm-bypass", len(text), len(stripped))
        return stripped

    result = local_complete(
        prompt=f"{instruction}\n\n---\n{text}",
        system="You compress logs, diffs, and docs into concise factual output.",
        max_tokens=512,
        temperature=0.0,
    )
    _record_metric("local-llm", len(text), len(result))
    return result


TOOLS: list[dict[str, Any]] = [
    {
        "name": "local_complete",
        "description": "Offload a completion, boilerplate draft, or classification prompt to a local LLM.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "system": {"type": "string", "default": ""},
                "max_tokens": {"type": "integer", "default": 1024},
                "temperature": {"type": "number", "default": 0.0},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "local_summarize",
        "description": (
            "Summarize large logs, diffs, or documentation (>=800 chars / ~20+ lines) locally "
            "before returning to the main agent; short snippets return immediately without LLM cold-start."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "instruction": {
                    "type": "string",
                    "default": "Summarize concisely in <=5 bullets",
                },
            },
            "required": ["text"],
        },
    },
]


def dispatch_tool(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "local_complete":
        return local_complete(
            prompt=args["prompt"],
            system=args.get("system", ""),
            max_tokens=args.get("max_tokens", 1024),
            temperature=args.get("temperature", 0.0),
        )
    if tool_name == "local_summarize":
        return local_summarize(
            text=args["text"],
            instruction=args.get("instruction", "Summarize concisely in <=5 bullets"),
        )
    raise ValueError(f"Unknown tool: {tool_name}")


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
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
            text = dispatch_tool(tool_name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": text}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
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

        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
