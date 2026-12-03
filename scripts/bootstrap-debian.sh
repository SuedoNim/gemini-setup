#!/usr/bin/env bash
set -euo pipefail

for arg in "$@"; do
  case "$arg" in
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -f /etc/os-release ]]; then
  # shellcheck source=/dev/null
  . /etc/os-release
fi
DEBIAN_VER="${VERSION_ID:-13}"
echo "Detected Debian ${DEBIAN_VER} (${VERSION_CODENAME:-unknown})"

append_bashrc_once() {
  local line="$1"
  touch "$HOME/.bashrc"
  grep -qxF "$line" "$HOME/.bashrc" || echo "$line" >> "$HOME/.bashrc"
}

# 1. Base dependencies + Python 3
sudo apt-get update
sudo apt-get install -y curl wget git gnupg ca-certificates \
  python3 python3-venv python3-pip pipx

# 2. Node.js 20+ (Debian 13 ships 20.x; Debian 12 uses extrepo for Node 22/20)
if [[ "$DEBIAN_VER" == "13" ]]; then
  sudo apt-get install -y nodejs npm
else
  sudo apt-get install -y extrepo
  sudo extrepo enable nodejs_22 || sudo extrepo enable nodejs_20
  sudo apt-get update
  sudo apt-get install -y nodejs
fi

mkdir -p "$HOME/.npm-global"
npm config set prefix "$HOME/.npm-global"
export PATH="$HOME/.npm-global/bin:$PATH"
append_bashrc_once 'export PATH="$HOME/.npm-global/bin:$PATH"'

# 3. Gemini CLI + Repomix & Context7 MCP (install into ~/.npm-global if not already installed)
if ! command -v gemini >/dev/null 2>&1; then
  NPM_CONFIG_PREFIX="$HOME/.npm-global" npm install -g --prefix "$HOME/.npm-global" @google/gemini-cli
fi
if ! command -v repomix >/dev/null 2>&1; then
  NPM_CONFIG_PREFIX="$HOME/.npm-global" npm install -g --prefix "$HOME/.npm-global" repomix
fi
if ! command -v context7-mcp >/dev/null 2>&1; then
  NPM_CONFIG_PREFIX="$HOME/.npm-global" npm install -g --prefix "$HOME/.npm-global" @upstash/context7-mcp
fi

# 4. uv + global tokenless Python tools/MCP servers (pinned to Python 3.13 for C-extension stability)
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
append_bashrc_once 'export PATH="$HOME/.local/bin:$PATH"'

UV_TOOL_PY="3.13"
uv python install "$UV_TOOL_PY" >/dev/null 2>&1 || true

install_uv_tool() {
  local pkg="$1"
  shift
  uv tool install --python "$UV_TOOL_PY" "$@" "$pkg" || \
    uv tool upgrade "$pkg" || \
    uv tool install --python "$UV_TOOL_PY" --force "$@" "$pkg"
}

install_uv_tool ruff
install_uv_tool ast-grep-cli
install_uv_tool debugpy
install_uv_tool mcp-server-analyzer
install_uv_tool mcp-server-codetree
install_uv_tool jcodemunch-mcp
install_uv_tool mcpdoc --with "mcp<2"
install_uv_tool free-search-mcp --with "mcp<2"
install_uv_tool serena-agent --from "git+https://github.com/oraios/serena"
install_uv_tool "git+https://github.com/ast-grep/ast-grep-mcp" --with ast-grep-cli
install_uv_tool "git+https://github.com/slamer59/mcp-python-refactoring.git"

# 5. .NET 11 SDK (try Microsoft Debian APT feed first, fall back to dotnet-install.sh)
if wget -q "https://packages.microsoft.com/config/debian/${DEBIAN_VER}/packages-microsoft-prod.deb" -O /tmp/packages-microsoft-prod.deb; then
  sudo dpkg -i /tmp/packages-microsoft-prod.deb
  rm -f /tmp/packages-microsoft-prod.deb
  sudo apt-get update
fi

if apt-cache show dotnet-sdk-11.0 >/dev/null 2>&1; then
  sudo apt-get install -y dotnet-sdk-11.0
else
  echo "dotnet-sdk-11.0 not in Debian APT feed yet; installing via dotnet-install.sh..."
  curl -sSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh
  bash /tmp/dotnet-install.sh --channel 11.0 --install-dir "$HOME/.dotnet"
  rm -f /tmp/dotnet-install.sh
  export DOTNET_ROOT="$HOME/.dotnet"
  export PATH="$HOME/.dotnet:$PATH"
  append_bashrc_once 'export DOTNET_ROOT="$HOME/.dotnet"'
  append_bashrc_once 'export PATH="$HOME/.dotnet:$PATH"'
fi

# Install Roslyn MCP with --allow-roll-forward so it runs on .NET 11 hosts
dotnet tool install -g --allow-roll-forward CWM.RoslynNavigator || \
  dotnet tool update -g --allow-roll-forward CWM.RoslynNavigator
export PATH="$HOME/.dotnet/tools:$PATH"
append_bashrc_once 'export PATH="$HOME/.dotnet/tools:$PATH"'

# 6. Official GitHub CLI
if ! command -v gh >/dev/null 2>&1; then
  sudo install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | \
    sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
  sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | \
    sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y gh
fi

# 7. Pre-built Agent Skills
bash "$SCRIPT_DIR/install-skills.sh"

echo "Bootstrap complete. Run: source ~/.bashrc && gh auth login && gemini"
