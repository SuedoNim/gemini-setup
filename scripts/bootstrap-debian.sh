#!/usr/bin/env bash
set -euo pipefail

. /etc/os-release
DEBIAN_VER="${VERSION_ID:-13}"
echo "Detected Debian

        
DEBIANVER(

      

{VERSION_CODENAME:-unknown})"
1. Base dependencies + Python 3

sudo apt-get update
sudo apt-get install -y curl wget git gnupg ca-certificates
python3 python3-venv python3-pip pipx
2. Node.js 20+ (Debian 13 ships 20.19.x; Debian 12 uses extrepo for Node 22/20)

if [[ "$DEBIAN_VER" == "13" ]]; then
sudo apt-get install -y nodejs npm
else
sudo apt-get install -y extrepo
sudo extrepo enable nodejs_22 || sudo extrepo enable nodejs_20
sudo apt-get update
sudo apt-get install -y nodejs
fi

mkdir -p "

        
HOME/.npm−global"npmconfigsetprefix"
HOME/.npm−global"npmconfigsetprefix"

      

HOME/.npm-global"
export PATH="

        
HOME/.npm−global/bin:
HOME/.npm−global/bin:

      

PATH"
grep -qxF 'export PATH="

        
HOME/.npm−global/bin:
HOME/.npm−global/bin:

      

PATH"' "

        
HOME/.bashrc"∣∣ echo′exportPATH="
HOME/.bashrc"∣∣ echo′exportPATH="

      

HOME/.npm-global/bin:

        
PATH"′>>"
PATH"′>>"

      

HOME/.bashrc"
3. Gemini CLI

npm install -g @google/gemini-cli
4. uv + ruff (avoids PEP 668 system pip errors)

curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="

        
HOME/.local/bin:
HOME/.local/bin:

      

PATH"
uv tool install ruff
5. .NET 11 SDK (try Microsoft Debian APT feed first, fall back to official dotnet-install.sh)

if wget -q "https://packages.microsoft.com/config/debian/${DEBIAN_VER}/packages-microsoft-prod.deb" -O /tmp/packages-microsoft-prod.deb; then
sudo dpkg -i /tmp/packages-microsoft-prod.deb
rm -f /tmp/packages-microsoft-prod.deb
sudo apt-get update
fi

if apt-cache show dotnet-sdk-11.0 >/dev/null 2>&1; then
sudo apt-get install -y dotnet-sdk-11.0
else
echo "dotnet-sdk-11.0 not in Debian APT feed yet; installing via Microsoft dotnet-install.sh..."
curl -sSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh
bash /tmp/dotnet-install.sh --channel 11.0 --install-dir "

        
HOME/.dotnet"rm−f/tmp/dotnet−install.shexportDOTNETROOT="
HOME/.dotnet"rm−f/tmp/dotnet−install.shexportDOTNETR​OOT="

      

HOME/.dotnet"
export PATH="

        
HOME/.dotnet:
HOME/.dotnet:

      

PATH"
grep -qxF 'export DOTNET_ROOT="

        
HOME/.dotnet"′"
HOME/.dotnet"′"

      

HOME/.bashrc" ||
echo 'export DOTNET_ROOT="

        
HOME/.dotnet"′>>"
HOME/.dotnet"′>>"

      

HOME/.bashrc"
grep -qxF 'export PATH="

        
HOME/.dotnet:
HOME/.dotnet:

      

PATH"' "

        
HOME/.bashrc"∣∣ echo′exportPATH="
HOME/.bashrc"∣∣ echo′exportPATH="

      

HOME/.dotnet:

        
PATH"′>>"
PATH"′>>"

      

HOME/.bashrc"
fi
Install Roslyn MCP with --allow-roll-forward so it runs on .NET 11 hosts

dotnet tool install -g --allow-roll-forward CWM.RoslynNavigator ||
dotnet tool update -g --allow-roll-forward CWM.RoslynNavigator
export PATH="

        
HOME/.dotnet/tools:
HOME/.dotnet/tools:

      

PATH"
grep -qxF 'export PATH="

        
HOME/.dotnet/tools:
HOME/.dotnet/tools:

      

PATH"' "

        
HOME/.bashrc"∣∣ echo′exportPATH="
HOME/.bashrc"∣∣ echo′exportPATH="

      

HOME/.dotnet/tools:

        
PATH"′>>"
PATH"′>>"

      

HOME/.bashrc"
6. Official GitHub CLI

sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg |
sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" |
sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
sudo apt-get update
sudo apt-get install -y gh
7. Pre-built Agent Skills

bash "

        
(dirname"
(dirname"

      

0")/install-skills.sh"

echo "Bootstrap complete. Run: source ~/.bashrc && gh auth login && gemini"
EOF

chmod +x scripts/install-skills.sh scripts/bootstrap-debian.sh

git init -b main
git add .
git commit -m "Initial .NET 11 + Python token-optimized Gemini CLI kit"

if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
gh repo create "

        
REPONAME""
REPON​AME""

      

VISIBILITY" --source=. --remote=origin --push
--description "Token-optimized, deterministic Gemini CLI kit for .NET 11 and Python"
else
echo "Repo created locally at $(pwd)."
echo "Run 'gh auth login' then:"
echo " gh repo create $REPO_NAME $VISIBILITY --source=. --remote=origin --push"
fi