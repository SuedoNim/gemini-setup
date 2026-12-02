#!/usr/bin/env bash
set -euo pipefail

SKILLS=(
  "addyosmani/agent-skills:test-driven-development"
  "addyosmani/agent-skills:code-review-and-quality"
  "trailofbits/skills:modern-python"
  "Aaronontheweb/dotnet-skills:csharp-coding-standards"
  "dotnet/skills:analyzing-dotnet-performance"
)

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
TARGET_ROOT="$HOME/.gemini/skills"
mkdir -p "$TARGET_ROOT"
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
