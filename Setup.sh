#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="$(pwd)"
PRESETS=""
RUN_BOOTSTRAP=false
GLOBAL_MODE=false

usage() {
  cat <<'EOF'
Usage: ./Setup.sh [OPTIONS]

Options:
  --target DIR          Target project directory (default: current directory)
  --global              Deploy configuration globally to ~/.gemini and install gemini-token-report
  --presets LIST        Comma-separated presets to merge into settings.json
                        (dotnet,python,local-docs,task-cache,local-llm or all)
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

if [[ "$RUN_BOOTSTRAP" == true ]]; then
  bash "$SCRIPT_DIR/scripts/bootstrap-debian.sh"
fi

if [[ "$GLOBAL_MODE" == true ]]; then
  TARGET_GEMINI="$HOME/.gemini"
  TARGET_MCP="$HOME/.gemini/mcp"
  mkdir -p "$TARGET_GEMINI" "$TARGET_MCP" "$HOME/.local/bin"
  cp -R "$SCRIPT_DIR/.gemini/." "$TARGET_GEMINI/"
  cp -R "$SCRIPT_DIR/mcp/." "$TARGET_MCP/"
  cp "$SCRIPT_DIR/GEMINI.md" "$TARGET_GEMINI/GEMINI.md"
  cp "$SCRIPT_DIR/.geminiignore" "$TARGET_GEMINI/.geminiignore"
  ln -sf "$SCRIPT_DIR/scripts/token-report.py" "$HOME/.local/bin/gemini-token-report"
  chmod +x "$SCRIPT_DIR/scripts/token-report.py"
else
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
fi

python3 - "$SCRIPT_DIR" "$TARGET_GEMINI" "$TARGET_MCP" "$PRESETS" <<'PY'
import json
import sys
from pathlib import Path

script_dir = Path(sys.argv[1])
target_gemini = Path(sys.argv[2]).resolve()
target_mcp = Path(sys.argv[3]).resolve()
presets_arg = sys.argv[4]

settings_path = target_gemini / "settings.json"
settings = json.loads(settings_path.read_text(encoding="utf-8"))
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

for cfg in mcp_servers.values():
    args = cfg.get("args")
    if isinstance(args, list):
        new_args = []
        for a in args:
            if isinstance(a, str) and a.startswith("mcp/"):
                new_args.append(str(target_mcp / a.removeprefix("mcp/")))
            else:
                new_args.append(a)
        cfg["args"] = new_args

for matcher_entry in settings.get("hooks", {}).get("AfterTool", []):
    for hook in matcher_entry.get("hooks", []):
        cmd = hook.get("command", "")
        if ".gemini/hooks/lint_after_edit.py" in cmd:
            hook["command"] = f"python3 {target_gemini / 'hooks' / 'lint_after_edit.py'}"

settings_path.write_text(json.dumps(settings, indent=4) + "\n", encoding="utf-8")
PY

echo "Setup complete in $TARGET_GEMINI"
