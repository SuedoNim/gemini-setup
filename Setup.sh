#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="$(pwd)"
PRESETS=""
RUN_BOOTSTRAP=false
GLOBAL_MODE=false
INSTALL_SKILLS=false

usage() {
  cat <<'EOF'
Usage: ./Setup.sh [OPTIONS]

Options:
  --target DIR          Target project directory (default: current directory)
  --global              Deploy configuration, MCP servers, tools, and skills globally to ~/.gemini
  --presets LIST        Comma-separated presets to merge into settings.json
                        (dotnet,python,local-docs,context7,task-cache,local-llm,serena,repomix,ast-grep,codetree,jcodemunch,python-refactoring,debugpy or all)
  --install-skills      Run scripts/install-skills.sh to install SKILL.md packages into ~/.gemini/skills
  --bootstrap           Run scripts/bootstrap-debian.sh before configuring target
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET_DIR="$2"
      shift 2
      ;;
    --global)
      GLOBAL_MODE=true
      shift
      ;;
    --presets)
      PRESETS="$2"
      shift 2
      ;;
    --install-skills)
      INSTALL_SKILLS=true
      shift
      ;;
    --bootstrap)
      RUN_BOOTSTRAP=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

ensure_global_mcp_tools() {
  if [[ "${SKIP_GLOBAL_TOOL_INSTALL:-0}" == "1" ]]; then
    return 0
  fi
  export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:$HOME/.dotnet/tools:$PATH"
  if command -v npm >/dev/null 2>&1; then
    local npm_prefix="$HOME/.local"
    if [[ -d "$HOME/.npm-global" ]]; then
      npm_prefix="$HOME/.npm-global"
    fi
    if ! command -v repomix >/dev/null 2>&1; then
      echo "Installing global tool 'repomix' via npm..."
      NPM_CONFIG_PREFIX="$npm_prefix" npm install -g --prefix "$npm_prefix" repomix || \
        echo "Warning: failed to install 'repomix' via npm; continuing." >&2
    fi
    if ! command -v context7-mcp >/dev/null 2>&1; then
      echo "Installing global tool 'context7-mcp' via npm..."
      NPM_CONFIG_PREFIX="$npm_prefix" npm install -g --prefix "$npm_prefix" @upstash/context7-mcp || \
        echo "Warning: failed to install '@upstash/context7-mcp' via npm; continuing." >&2
    fi
  fi

  if ! command -v uv >/dev/null 2>&1; then
    echo "Warning: uv not found on PATH; skipping global Python MCP tool check." >&2
    return 0
  fi

  local py_ver="3.13"
  uv python install "$py_ver" >/dev/null 2>&1 || true

  ensure_bin() {
    local bin_name="$1"
    local pkg_spec="$2"
    shift 2
    if ! command -v "$bin_name" >/dev/null 2>&1; then
      echo "Installing global tool '$bin_name' ($pkg_spec)..."
      uv tool install --python "$py_ver" "$@" "$pkg_spec" || \
        echo "Warning: failed to install '$bin_name' ($pkg_spec); continuing." >&2
    fi
  }

  ensure_bin ruff ruff
  ensure_bin ast-grep ast-grep-cli
  ensure_bin debugpy-adapter debugpy
  ensure_bin mcp-server-analyzer mcp-server-analyzer
  ensure_bin codetree mcp-server-codetree
  ensure_bin jcodemunch-mcp jcodemunch-mcp
  ensure_bin mcpdoc mcpdoc --with "mcp<2"
  ensure_bin free-search-mcp free-search-mcp --with "mcp<2"
  ensure_bin serena serena-agent --from "git+https://github.com/oraios/serena"
  ensure_bin ast-grep-server "git+https://github.com/ast-grep/ast-grep-mcp" --with ast-grep-cli
  ensure_bin mcp-python-refactoring "git+https://github.com/slamer59/mcp-python-refactoring.git"
}

if [[ "$RUN_BOOTSTRAP" == true ]]; then
  bash "$SCRIPT_DIR/scripts/bootstrap-debian.sh"
fi

if [[ "$GLOBAL_MODE" == true ]]; then
  ensure_global_mcp_tools
  TARGET_GEMINI="$HOME/.gemini"
  TARGET_MCP="$HOME/.gemini/mcp"
  mkdir -p "$TARGET_GEMINI" "$TARGET_MCP" "$HOME/.local/bin"

  EXISTING_SETTINGS=""
  if [[ -f "$TARGET_GEMINI/settings.json" ]]; then
    EXISTING_SETTINGS="$(cat "$TARGET_GEMINI/settings.json")"
  fi

  cp -R "$SCRIPT_DIR/.gemini/." "$TARGET_GEMINI/"
  cp -R "$SCRIPT_DIR/mcp/." "$TARGET_MCP/"
  cp "$SCRIPT_DIR/GEMINI.md" "$TARGET_GEMINI/GEMINI.md"
  cp "$SCRIPT_DIR/.geminiignore" "$TARGET_GEMINI/.geminiignore"
  ln -sf "$SCRIPT_DIR/scripts/token-report.py" "$HOME/.local/bin/gemini-token-report"
  chmod +x "$SCRIPT_DIR/scripts/token-report.py" "$TARGET_MCP/"*.py
  if [[ "${SKIP_REMOTE_SKILLS:-0}" == "1" ]]; then
    SKIP_REMOTE_SKILLS=1 bash "$SCRIPT_DIR/scripts/install-skills.sh"
  else
    bash "$SCRIPT_DIR/scripts/install-skills.sh" || \
      echo "Warning: remote skill sync skipped or failed; bundled skills remain active." >&2
  fi
else
  EXISTING_SETTINGS=""
  mkdir -p "$TARGET_DIR"
  TARGET_ABS="$(cd "$TARGET_DIR" && pwd)"
  TARGET_GEMINI="$TARGET_ABS/.gemini"
  TARGET_MCP="$TARGET_ABS/mcp"

  if [[ "$TARGET_ABS" != "$SCRIPT_DIR" ]]; then
    mkdir -p "$TARGET_GEMINI" "$TARGET_MCP"
    cp -R "$SCRIPT_DIR/.gemini/." "$TARGET_GEMINI/"
    cp -R "$SCRIPT_DIR/mcp/." "$TARGET_MCP/"
    cp "$SCRIPT_DIR/GEMINI.md" "$TARGET_ABS/GEMINI.md"
    cp "$SCRIPT_DIR/.geminiignore" "$TARGET_ABS/.geminiignore"
  fi

  if [[ "$INSTALL_SKILLS" == true ]]; then
    bash "$SCRIPT_DIR/scripts/install-skills.sh"
  fi
fi

EXISTING_SETTINGS_JSON="$EXISTING_SETTINGS" python3 - "$SCRIPT_DIR" "$TARGET_GEMINI" "$TARGET_MCP" "$PRESETS" "$GLOBAL_MODE" <<'PY'
import json
import os
import shutil
import sys
from pathlib import Path

script_dir = Path(sys.argv[1])
target_gemini = Path(sys.argv[2]).resolve()
target_mcp = Path(sys.argv[3]).resolve()
presets_arg = sys.argv[4]
global_mode = sys.argv[5].lower() == "true"

settings_path = target_gemini / "settings.json"
settings = json.loads(settings_path.read_text(encoding="utf-8"))

existing_raw = os.environ.get("EXISTING_SETTINGS_JSON", "").strip()
existing_settings = {}
if existing_raw:
    try:
        existing_settings = json.loads(existing_raw)
    except json.JSONDecodeError:
        existing_settings = {}

mcp_servers = settings.setdefault("mcpServers", {})

if presets_arg:
    preset_dir = script_dir / "presets"
    if presets_arg == "all":
        preset_files = sorted(preset_dir.glob("*.mcp.json"))
    else:
        preset_files = []
        for name in (p.strip() for p in presets_arg.split(",") if p.strip()):
            path = preset_dir / f"{name}.mcp.json"
            if not path.exists():
                raise SystemExit(f"Preset not found: {name} ({path})")
            preset_files.append(path)

    for preset_file in preset_files:
        data = json.loads(preset_file.read_text(encoding="utf-8"))
        for server_name, cfg in data.items():
            mcp_servers[server_name] = json.loads(json.dumps(cfg))

# Preserve existing custom env overrides (e.g. local LLM model path or cache DB) on global re-runs
existing_mcp = existing_settings.get("mcpServers", {}) if isinstance(existing_settings, dict) else {}
for server_name, cfg in mcp_servers.items():
    prev_cfg = existing_mcp.get(server_name)
    if isinstance(prev_cfg, dict) and isinstance(prev_cfg.get("env"), dict):
        merged_env = dict(cfg.get("env") or {})
        merged_env.update(prev_cfg["env"])
        cfg["env"] = merged_env

extra_path = (
    f"{Path.home() / '.local' / 'bin'}:"
    f"{Path.home() / '.npm-global' / 'bin'}:"
    f"{Path.home() / '.dotnet' / 'tools'}:"
    f"{os.environ.get('PATH', '')}"
)

def resolve_mcp_arg(arg: str) -> str:
    if arg.startswith("mcp/"):
        return str(target_mcp / arg.removeprefix("mcp/"))
    if ":mcp/" in arg:
        prefix, rel = arg.split(":mcp/", 1)
        return f"{prefix}:{target_mcp / rel}"
    return arg

for server_name, cfg in mcp_servers.items():
    cmd = cfg.get("command")
    if global_mode and isinstance(cmd, str) and not cmd.startswith("/") and server_name not in {"serena", "repomix"}:
        resolved_cmd = shutil.which(cmd, path=extra_path)
        if resolved_cmd:
            cfg["command"] = resolved_cmd

    args = cfg.get("args")
    if isinstance(args, list):
        cfg["args"] = [resolve_mcp_arg(a) if isinstance(a, str) else a for a in args]

py_bin = shutil.which("python3", path=extra_path) or "python3" if global_mode else "python3"
for matcher_entry in settings.get("hooks", {}).get("AfterTool", []):
    for hook in matcher_entry.get("hooks", []):
        cmd = hook.get("command", "")
        if "lint_after_edit.py" in cmd:
            hook["command"] = f"{py_bin} {target_gemini / 'hooks' / 'lint_after_edit.py'}"

settings_path.write_text(json.dumps(settings, indent=4) + "\n", encoding="utf-8")

# Sync Antigravity IDE/CLI global configuration (~/.gemini/config/) when running in --global mode
if global_mode:
    agy_config_dir = target_gemini / "config"
    agy_config_dir.mkdir(parents=True, exist_ok=True)

    # 1. Merge MCP servers into ~/.gemini/config/mcp_config.json (stripping non-AGY keys)
    agy_mcp_path = agy_config_dir / "mcp_config.json"
    existing_agy_mcp = {}
    if agy_mcp_path.exists():
        try:
            existing_agy_mcp = json.loads(agy_mcp_path.read_text(encoding="utf-8")).get("mcpServers", {})
        except json.JSONDecodeError:
            existing_agy_mcp = {}

    allowed_agy_keys = {"command", "args", "env", "cwd", "url", "headers", "disabled", "variables"}
    agy_servers = dict(existing_agy_mcp)
    # Keep free-search gated to Gemini CLI subagent policy unless explicitly configured in AGY
    for server_name, cfg in mcp_servers.items():
        if server_name == "free-search" and server_name not in existing_agy_mcp:
            continue
        entry = {k: json.loads(json.dumps(v)) for k, v in cfg.items() if k in allowed_agy_keys}
        cmd = entry.get("command")
        if isinstance(cmd, str) and not cmd.startswith("/"):
            resolved = shutil.which(cmd, path=extra_path)
            if resolved:
                entry["command"] = resolved
        prev_agy = existing_agy_mcp.get(server_name)
        if isinstance(prev_agy, dict) and isinstance(prev_agy.get("env"), dict):
            merged_env = dict(entry.get("env") or {})
            merged_env.update(prev_agy["env"])
            entry["env"] = merged_env
        agy_servers[server_name] = entry

    agy_mcp_path.write_text(json.dumps({"mcpServers": agy_servers}, indent=2) + "\n", encoding="utf-8")

    # 2. Register ~/.gemini/skills in ~/.gemini/config/skills.json
    skills_dir = target_gemini / "skills"
    if skills_dir.is_dir():
        (agy_config_dir / "skills.json").write_text(
            json.dumps({"entries": [{"path": str(skills_dir)}]}, indent=2) + "\n",
            encoding="utf-8",
        )

    # 3. Sync ~/.gemini/config/plugins/gemini-setup/ bundle (subagents + PostToolUse lint hook)
    plugin_dir = agy_config_dir / "plugins" / "gemini-setup"
    agents_dir = plugin_dir / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {
                "name": "gemini-setup",
                "displayName": "Gemini Setup (.NET 11 & Python Token-Lean Kit)",
                "version": "1.1.0",
                "description": "Token-lean subagents and PostToolUse auto-lint hook synced from gemini-setup.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (plugin_dir / "hooks.json").write_text(
        json.dumps(
            {
                "auto-lint-dotnet-python": {
                    "PostToolUse": [
                        {
                            "matcher": "write_file|edit_file",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": f"{py_bin} {target_gemini / 'hooks' / 'lint_after_edit.py'}",
                                    "timeout": 15,
                                }
                            ],
                        }
                    ]
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (agents_dir / "issue-researcher.md").write_text(
        "---\n"
        "name: issue-researcher\n"
        "description: Researches compiler/runtime errors, best practices, forums, and GitHub issues after 2 failed local fix attempts.\n"
        "subagent: true\n"
        "mainAgent: false\n"
        "tools: [read_file, run_command, manage_task, search_web]\n"
        "---\n\n"
        "Research compiler/runtime errors and docs using search_web or read-only `gh search` / `gh issue view` / `gh pr view` commands. "
        "Return at most 5 concise lines: root cause, exact fix or command, and source reference.\n",
        encoding="utf-8",
    )
    (agents_dir / "test-repair-worker.md").write_text(
        "---\n"
        "name: test-repair-worker\n"
        "description: Runs dotnet test or uv run pytest, isolates failures, patches code, and verifies exit code 0 in an isolated context window.\n"
        "subagent: true\n"
        "mainAgent: false\n"
        "tools: [read_file, edit_file, write_file, run_command, manage_task]\n"
        "---\n\n"
        "Locate symbols structurally and read targeted line ranges (StartLine/EndLine). Patch minimally. "
        "Run `uv run pytest -q --tb=short` or `dotnet test --nologo --verbosity quiet`. "
        "Return at most 3 short lines: root cause, edited file(s), and final test exit status.\n",
        encoding="utf-8",
    )
PY

echo "Setup complete in $TARGET_GEMINI"
