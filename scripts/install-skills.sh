#!/usr/bin/env bash
set -euo pipefail

npx -y skills add addyosmani/agent-skills --skill test-driven-development --agent gemini-cli -g -y
npx -y skills add addyosmani/agent-skills --skill code-review-and-quality --agent gemini-cli -g -y
npx -y skills add trailofbits/skills --skill modern-python --agent gemini-cli -g -y
npx -y skills add Aaronontheweb/dotnet-skills --skill csharp-coding-standards --agent gemini-cli -g -y
npx -y skills add dotnet/skills --skill analyzing-dotnet-performance --agent gemini-cli -g -y