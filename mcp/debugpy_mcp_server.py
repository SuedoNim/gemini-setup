#!/usr/bin/env python3
"""Local stdio MCP server bridging debugpy (DAP) for breakpoints and frame inspection."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "debugpy-mcp", "version": "0.1.0"}


def _resolve_debugpy_adapter() -> list[str]:
    override = os.environ.get("DEBUGPY_ADAPTER_CMD", "").strip()
    if override:
        return override.split()

    adapter_bin = shutil.which("debugpy-adapter")
    if adapter_bin:
        return [adapter_bin]

    uv_tool_py = Path.home() / ".local" / "share" / "uv" / "tools" / "debugpy" / "bin" / "python"
    if uv_tool_py.exists():
        return [str(uv_tool_py), "-m", "debugpy.adapter"]

    return [sys.executable, "-m", "debugpy.adapter"]


def _resolve_target_python(python_path: str = "") -> str:
    if python_path.strip():
        return python_path.strip()

    venv_py = Path.cwd() / ".venv" / "bin" / "python"
    if venv_py.exists():
        return str(venv_py)

    for candidate in ("python3.13", "python3.12", "python3.11", "python3"):
        found = shutil.which(candidate)
        if found:
            return found

    return sys.executable


class DapSession:
    """Manages a single debugpy.adapter subprocess over DAP stdio."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen[bytes] | None = None
        self.seq = 0
        self.pending: dict[int, queue.Queue[dict[str, Any]]] = {}
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.breakpoints: dict[str, list[int]] = {}
        self.stopped_thread_id: int | None = None
        self.last_stop: dict[str, Any] = {}
        self.output_tail: list[str] = []
        self.terminated = False
        self._lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        proc = self.proc
        self.proc = None
        self.stopped_thread_id = None
        self.terminated = True
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _reader_loop(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        stream = proc.stdout
        while True:
            headers: dict[str, str] = {}
            while True:
                raw = stream.readline()
                if not raw:
                    self.terminated = True
                    return
                line = raw.decode("ascii", errors="replace")
                if line in ("\r\n", "\n"):
                    break
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            length = int(headers.get("content-length", "0"))
            if length <= 0:
                continue
            payload = stream.read(length)
            if not payload:
                self.terminated = True
                return
            msg = json.loads(payload.decode("utf-8", errors="replace"))
            msg_type = msg.get("type")

            if msg_type == "response":
                req_seq = int(msg.get("request_seq", -1))
                with self._lock:
                    waiter = self.pending.pop(req_seq, None)
                if waiter is not None:
                    waiter.put(msg)
            elif msg_type == "event":
                event_name = msg.get("event")
                body = msg.get("body") or {}
                if event_name == "output":
                    out = str(body.get("output", ""))
                    if out and body.get("category") in (None, "stdout", "stderr"):
                        self.output_tail.append(out)
                        if len(self.output_tail) > 40:
                            self.output_tail = self.output_tail[-40:]
                elif event_name == "stopped":
                    self.stopped_thread_id = body.get("threadId")
                    self.last_stop = body
                elif event_name in ("terminated", "exited"):
                    self.terminated = True
                self.events.put(msg)

    def request(
        self,
        command: str,
        arguments: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if not self.active or self.proc is None or self.proc.stdin is None:
            raise RuntimeError("No active debugpy session.")

        waiter: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        with self._lock:
            self.seq += 1
            seq = self.seq
            self.pending[seq] = waiter
            msg: dict[str, Any] = {"seq": seq, "type": "request", "command": command}
            if arguments is not None:
                msg["arguments"] = arguments
            encoded = json.dumps(msg).encode("utf-8")
            frame = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded
            self.proc.stdin.write(frame)
            self.proc.stdin.flush()

        try:
            resp = waiter.get(timeout=timeout)
        except queue.Empty as exc:
            with self._lock:
                self.pending.pop(seq, None)
            raise TimeoutError(f"DAP request '{command}' timed out after {timeout}s") from exc

        if not resp.get("success", False):
            raise RuntimeError(f"DAP '{command}' failed: {resp.get('message', 'unknown error')}")
        return resp.get("body") or {}

    def wait_for_event(self, names: set[str], timeout: float = 15.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                ev = self.events.get(timeout=min(0.5, remaining))
            except queue.Empty:
                if not self.active and self.terminated:
                    return {"event": "terminated", "body": {}}
                continue
            if ev.get("event") in names:
                return ev
        raise TimeoutError(f"Timed out waiting for DAP event in {sorted(names)}")

    def sync_breakpoints(self, file_path: str) -> list[dict[str, Any]]:
        abs_path = str(Path(file_path).resolve())
        lines = sorted(set(self.breakpoints.get(abs_path, [])))
        if not self.active:
            return [{"line": ln, "verified": False} for ln in lines]
        body = self.request(
            "setBreakpoints",
            {
                "source": {"path": abs_path},
                "breakpoints": [{"line": ln} for ln in lines],
            },
        )
        return body.get("breakpoints") or []

    def launch(
        self,
        program: str,
        args: list[str] | None = None,
        cwd: str = "",
        python_path: str = "",
        stop_on_entry: bool = False,
        breakpoints: dict[str, list[int]] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        self.stop()
        self.pending.clear()
        while not self.events.empty():
            self.events.get_nowait()
        self.output_tail.clear()
        self.last_stop = {}
        self.stopped_thread_id = None
        self.terminated = False

        if breakpoints is not None:
            self.breakpoints = {
                str(Path(path).resolve()): sorted({int(ln) for ln in lines})
                for path, lines in breakpoints.items()
            }

        program_abs = str(Path(program).resolve())
        work_dir = str(Path(cwd).resolve()) if cwd.strip() else str(Path(program_abs).parent)
        target_py = _resolve_target_python(python_path)
        adapter_cmd = _resolve_debugpy_adapter()

        self.proc = subprocess.Popen(
            adapter_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=work_dir,
        )
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

        self.request(
            "initialize",
            {
                "adapterID": "debugpy",
                "clientID": "debugpy-mcp",
                "pathFormat": "path",
                "linesStartAt1": True,
                "columnsStartAt1": True,
                "supportsVariableType": True,
            },
            timeout=timeout,
        )

        launch_Waiter: dict[str, Any] = {}

        def _send_launch() -> None:
            try:
                self.request(
                    "launch",
                    {
                        "name": "debugpy-mcp",
                        "type": "python",
                        "request": "launch",
                        "program": program_abs,
                        "args": list(args or []),
                        "cwd": work_dir,
                        "python": target_py,
                        "console": "internalConsole",
                        "justMyCode": True,
                        "stopOnEntry": bool(stop_on_entry),
                    },
                    timeout=timeout,
                )
            except Exception as exc:  # noqa: BLE001 - surfaced via launch_Waiter
                launch_Waiter["error"] = str(exc)

        launch_thread = threading.Thread(target=_send_launch, daemon=True)
        launch_thread.start()

        self.wait_for_event({"initialized"}, timeout=timeout)
        verified: dict[str, Any] = {}
        for bp_file in list(self.breakpoints):
            verified[bp_file] = self.sync_breakpoints(bp_file)
        self.request("configurationDone", {}, timeout=timeout)
        launch_thread.join(timeout=timeout)
        if "error" in launch_Waiter:
            raise RuntimeError(launch_Waiter["error"])

        ev = self.wait_for_event({"stopped", "terminated", "exited"}, timeout=timeout)
        state = self.inspect_state() if ev.get("event") == "stopped" else {}
        return {
            "status": ev.get("event", "unknown"),
            "python": target_py,
            "program": program_abs,
            "breakpoints": verified,
            "state": state,
            "output": "".join(self.output_tail)[-1500:],
        }

    def inspect_state(self, max_frames: int = 8, max_locals: int = 25) -> dict[str, Any]:
        if not self.active:
            return {"status": "terminated", "output": "".join(self.output_tail)[-1500:]}

        thread_id = self.stopped_thread_id
        if thread_id is None:
            threads = self.request("threads").get("threads") or []
            if not threads:
                return {"status": "running"}
            thread_id = int(threads[0]["id"])

        frames_raw = (
            self.request("stackTrace", {"threadId": thread_id, "startFrame": 0, "levels": max_frames}).get(
                "stackFrames"
            )
            or []
        )
        frames = [
            {
                "id": f["id"],
                "name": f.get("name"),
                "file": (f.get("source") or {}).get("path"),
                "line": f.get("line"),
            }
            for f in frames_raw
        ]

        locals_map: dict[str, str] = {}
        if frames:
            top_frame_id = int(frames[0]["id"])
            scopes = self.request("scopes", {"frameId": top_frame_id}).get("scopes") or []
            local_scope = next(
                (s for s in scopes if str(s.get("name", "")).lower().startswith("local")),
                scopes[0] if scopes else None,
            )
            if local_scope and local_scope.get("variablesReference"):
                vars_raw = (
                    self.request("variables", {"variablesReference": int(local_scope["variablesReference"])}).get(
                        "variables"
                    )
                    or []
                )
                for item in vars_raw[:max_locals]:
                    name = str(item.get("name", ""))
                    if not name.startswith("__"):
                        locals_map[name] = str(item.get("value", ""))[:300]

        return {
            "reason": self.last_stop.get("reason", "stopped"),
            "thread_id": thread_id,
            "frames": frames,
            "locals": locals_map,
            "output": "".join(self.output_tail)[-1500:],
        }

    def step_or_continue(self, command: str, timeout: float = 15.0) -> dict[str, Any]:
        if not self.active:
            raise RuntimeError("No active debugpy session.")
        thread_id = self.stopped_thread_id or 1
        self.stopped_thread_id = None
        self.request(command, {"threadId": int(thread_id)}, timeout=timeout)
        ev = self.wait_for_event({"stopped", "terminated", "exited"}, timeout=timeout)
        if ev.get("event") == "stopped":
            return {"status": "stopped", **self.inspect_state()}
        return {"status": ev.get("event", "terminated"), "output": "".join(self.output_tail)[-1500:]}

    def evaluate(self, expression: str, frame_id: int | None = None) -> dict[str, Any]:
        if not self.active:
            raise RuntimeError("No active debugpy session.")
        if frame_id is None:
            state = self.inspect_state(max_frames=1, max_locals=0)
            frames = state.get("frames") or []
            if frames:
                frame_id = int(frames[0]["id"])
        args: dict[str, Any] = {"expression": expression, "context": "repl"}
        if frame_id is not None:
            args["frameId"] = int(frame_id)
        body = self.request("evaluate", args)
        return {"result": str(body.get("result", ""))[:1500], "type": body.get("type", "")}


SESSION = DapSession()

TOOLS: list[dict[str, Any]] = [
    {
        "name": "debug_launch",
        "description": "Launch a Python script under debugpy DAP, set breakpoints, and return first stop/exit state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "program": {"type": "string", "description": "Path to Python script to debug."},
                "args": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"},
                "python_path": {"type": "string"},
                "stop_on_entry": {"type": "boolean", "default": False},
                "breakpoints": {
                    "type": "object",
                    "description": "Map of file paths to arrays of 1-based line numbers.",
                    "additionalProperties": {"type": "array", "items": {"type": "integer"}},
                },
            },
            "required": ["program"],
        },
    },
    {
        "name": "debug_set_breakpoints",
        "description": "Set or replace all breakpoints (1-based line numbers) for a Python source file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string"},
                "lines": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["file_path", "lines"],
        },
    },
    {
        "name": "debug_inspect",
        "description": "Inspect current stack frames, top-frame local variables, and recent stdout/stderr.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_frames": {"type": "integer", "default": 8},
                "max_locals": {"type": "integer", "default": 25},
            },
        },
    },
    {
        "name": "debug_step",
        "description": "Advance execution: continue, next (step over), stepIn, or stepOut.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["continue", "next", "stepIn", "stepOut"],
                }
            },
            "required": ["action"],
        },
    },
    {
        "name": "debug_evaluate",
        "description": "Evaluate a Python expression in the current paused stack frame.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "expression": {"type": "string"},
                "frame_id": {"type": "integer"},
            },
            "required": ["expression"],
        },
    },
    {
        "name": "debug_stop",
        "description": "Terminate the active debugpy session.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def dispatch_tool(name: str, args: dict[str, Any]) -> Any:
    if name == "debug_launch":
        return SESSION.launch(
            program=args["program"],
            args=args.get("args"),
            cwd=args.get("cwd", ""),
            python_path=args.get("python_path", ""),
            stop_on_entry=bool(args.get("stop_on_entry", False)),
            breakpoints=args.get("breakpoints"),
        )
    if name == "debug_set_breakpoints":
        abs_path = str(Path(args["file_path"]).resolve())
        SESSION.breakpoints[abs_path] = sorted({int(ln) for ln in args.get("lines", [])})
        return {"file": abs_path, "breakpoints": SESSION.sync_breakpoints(abs_path)}
    if name == "debug_inspect":
        return SESSION.inspect_state(
            max_frames=int(args.get("max_frames", 8)),
            max_locals=int(args.get("max_locals", 25)),
        )
    if name == "debug_step":
        action = str(args["action"])
        if action not in {"continue", "next", "stepIn", "stepOut"}:
            raise ValueError(f"Unsupported step action: {action}")
        return SESSION.step_or_continue(action)
    if name == "debug_evaluate":
        return SESSION.evaluate(
            expression=str(args["expression"]),
            frame_id=args.get("frame_id"),
        )
    if name == "debug_stop":
        SESSION.stop()
        return {"status": "stopped"}
    raise ValueError(f"Unknown tool: {name}")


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
        tool_name = str(params.get("name", ""))
        args = params.get("arguments") or {}
        try:
            payload = dispatch_tool(tool_name, args)
            text = payload if isinstance(payload, str) else json.dumps(payload, indent=2)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                sys.stdout.write(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": f"Parse error: {exc}"},
                        }
                    )
                    + "\n"
                )
                sys.stdout.flush()
                continue

            resp = handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
    finally:
        SESSION.stop()


if __name__ == "__main__":
    main()
