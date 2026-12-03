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
                        (dotnet,python,local-docs,task-cache,local-llm,serena,ast-grep,codetree,debugpy or all)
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
  export PATH="$HOME/.local/bin:$HOME/.dotnet/tools:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "Warning: uv not found on PATH; skipping global MCP tool check." >&2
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
  ensure_bin mcpdoc mcpdoc --with "mcp<2"
  ensure_bin free-search-mcp free-search-mcp --with "mcp<2"
  ensure_bin serena "git+https://github.com/oraios/serena"
  ensure_bin ast-grep-server "git+https://github.com/ast-grep/ast-grep-mcp" --with ast-grep-cli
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
  bash "$SCRIPT_DIR/scripts/install-skills.sh" || \
    echo "Warning: remote skill sync skipped or failed; bundled skills remain active." >&2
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

extra_path = f"{Path.home() / '.local' / 'bin'}:{Path.home() / '.dotnet' / 'tools'}:{os.environ.get('PATH', '')}"

def resolve_mcp_arg(arg: str) -> str:
    if arg.startswith("mcp/"):
        return str(target_mcp / arg.removeprefix("mcp/"))
    if ":mcp/" in arg:
        prefix, rel = arg.split(":mcp/", 1)
        return f"{prefix}:{target_mcp / rel}"
    return arg

for cfg in mcp_servers.values():
    cmd = cfg.get("command")
    if global_mode and isinstance(cmd, str) and not cmd.startswith("/"):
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
PY

echo "Setup complete in $TARGET_GEMINI"
