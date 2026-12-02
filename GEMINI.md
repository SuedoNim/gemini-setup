# Rules

- [ ] Scope: .NET 11 (net11.0 / C# 15) and Python (3.11+) ONLY. Refuse other languages/domains in 1 line.
- [ ] Output: Code, unified diffs, or shell commands only. Zero conversational filler.
- [ ] Minimal Reads: Find targets via grep_search (names_only: true, total_max_matches: 20) or Roslyn/analyzer MCPs. Read only needed line ranges (start_line, end_line). Never dump full files or directories.
- [ ] Verification: Prefer installed skills (modern-python, test-driven-development, code-review-and-quality, csharp-coding-standards). Run concise tests (pytest -q --tb=short or dotnet test --nologo --verbosity quiet).
- [ ] Escalation: Only delegate to @issue-researcher after 2 failed local fix attempts.
