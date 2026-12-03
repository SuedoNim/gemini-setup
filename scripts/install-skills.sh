#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SKILLS=(
  "addyosmani/agent-skills:test-driven-development"
  "addyosmani/agent-skills:code-review-and-quality"
  "addyosmani/agent-skills:git-workflow-and-versioning"
  "trailofbits/skills:modern-python"
  "anthropics/skills:mcp-builder"
  "LambdaTest/agent-skills:pytest-skill"
  "Aaronontheweb/dotnet-skills:csharp-coding-standards"
  "dotnet/skills:analyzing-dotnet-performance"
)

TARGET_ROOT="$HOME/.gemini/skills"
AGY_CONFIG_ROOT="$HOME/.gemini/config"
mkdir -p "$TARGET_ROOT" "$AGY_CONFIG_ROOT"

sync_antigravity_skills_manifest() {
  cat > "$AGY_CONFIG_ROOT/skills.json" <<EOF
{
  "entries": [
    {
      "path": "$TARGET_ROOT"
    }
  ]
}
EOF
}

install_bundled_skills() {
  local bundled_root="$REPO_ROOT/.gemini/skills"
  if [[ -d "$bundled_root" ]]; then
    for src_dir in "$bundled_root"/*; do
      [[ -d "$src_dir" ]] || continue
      local skill_name
      skill_name="$(basename "$src_dir")"
      local dest_dir="$TARGET_ROOT/$skill_name"
      rm -rf "$dest_dir"
      cp -R "$src_dir" "$dest_dir"
      echo "Installed bundled skill: $skill_name -> $dest_dir"
    done
  fi
}

install_bundled_skills
sync_antigravity_skills_manifest

if [[ "${SKIP_REMOTE_SKILLS:-0}" == "1" ]]; then
  exit 0
fi

NODE_MAJOR=0
if command -v node >/dev/null 2>&1; then
  NODE_MAJOR="$(node -p "process.versions.node.split('.')[0]" 2>/dev/null || echo 0)"
fi

if [[ "$NODE_MAJOR" -ge 22 ]]; then
  for entry in "${SKILLS[@]}"; do
    repo="${entry%%:*}"
    skill="${entry##*:}"
    npx -y skills add "$repo" --skill "$skill" --agent gemini-cli -g -y
  done
  exit 0
fi

# Fallback for Node < 22 (fs/promises lacks glob in Node 20)
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

for entry in "${SKILLS[@]}"; do
  repo="${entry%%:*}"
  skill="${entry##*:}"
  slug="${repo//\//__}"
  clone_dir="$TMP_DIR/$slug"

  if [[ ! -d "$clone_dir" ]]; then
    git clone --depth 1 --quiet "https://github.com/${repo}.git" "$clone_dir"
  fi

  skill_md="$(find "$clone_dir" -type f -name "SKILL.md" -path "*/${skill}/SKILL.md" | head -n 1 || true)"
  if [[ -z "$skill_md" ]]; then
    echo "Skill not found in $repo: $skill" >&2
    exit 1
  fi

  src_dir="$(dirname "$skill_md")"
  dest_dir="$TARGET_ROOT/$skill"
  rm -rf "$dest_dir"
  cp -R "$src_dir" "$dest_dir"
  echo "Installed skill: $skill -> $dest_dir"
done
