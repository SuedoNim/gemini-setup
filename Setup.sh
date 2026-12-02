#!/usr/bin/env bash
set -euo pipefail

REPO_NAME="${1:-gemini-dotnet-py-kit}"
VISIBILITY="${2:---private}" # pass --public as 2nd arg if you want it public

mkdir -p "$REPO_NAME"/{.gemini/{policies,hooks,agents},presets,scripts}
cd "$REPO_NAME"

cat <<'EOF' > README.md
# gemini-dotnet-py-kit

Minimal-token, deterministic setup for **Gemini CLI** and **Gemini Code Assist** targeting **.NET 11 (C# 15)** and **Python 3.11+** using **100% local, zero-API-key** skills, hooks, subagents, and MCP servers.

## Prerequisites
- Node.js `v20+` & `@google/gemini-cli`
- Python `3.11+` (`uv`, `ruff`, `pytest`)
- .NET `11.0` SDK (`net11.0` / C# 15; `.NET 8` and `.NET 9` are EOL)
- GitHub CLI (`gh auth login`)

## Debian 12 / 13 Quick Setup
```bash
bash scripts/bootstrap-debian.sh
source ~/.bashrc
