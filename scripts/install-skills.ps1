$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$TargetRoot = Join-Path $HOME ".gemini\skills"
$AgyConfigRoot = Join-Path $HOME ".gemini\config"
New-Item -ItemType Directory -Force -Path $TargetRoot | Out-Null
New-Item -ItemType Directory -Force -Path $AgyConfigRoot | Out-Null

$SkillsManifest = @{
    entries = @(
        @{ path = "~/.gemini/skills" }
    )
} | ConvertTo-Json -Depth 4
Set-Content -Path (Join-Path $AgyConfigRoot "skills.json") -Value $SkillsManifest -Encoding UTF8

$BundledRoot = Join-Path $RepoRoot ".gemini\skills"
if (Test-Path $BundledRoot) {
    Get-ChildItem -Path $BundledRoot -Directory | ForEach-Object {
        $DestDir = Join-Path $TargetRoot $_.Name
        if (Test-Path $DestDir) {
            Remove-Item -Recurse -Force $DestDir
        }
        Copy-Item -Recurse -Force $_.FullName $DestDir
        Write-Host "Installed bundled skill: $($_.Name) -> $DestDir"
    }
}

npx -y skills add addyosmani/agent-skills --skill test-driven-development --agent gemini-cli -g -y
npx -y skills add addyosmani/agent-skills --skill code-review-and-quality --agent gemini-cli -g -y
npx -y skills add addyosmani/agent-skills --skill git-workflow-and-versioning --agent gemini-cli -g -y
npx -y skills add trailofbits/skills --skill modern-python --agent gemini-cli -g -y
npx -y skills add anthropics/skills --skill mcp-builder --agent gemini-cli -g -y
npx -y skills add LambdaTest/agent-skills --skill pytest-skill --agent gemini-cli -g -y
npx -y skills add Aaronontheweb/dotnet-skills --skill csharp-coding-standards --agent gemini-cli -g -y
npx -y skills add dotnet/skills --skill analyzing-dotnet-performance --agent gemini-cli -g -y
