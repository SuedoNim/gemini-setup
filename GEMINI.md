# Rules

- [ ] Scope: .NET 11 (net11.0 / C# 15) and Python (3.11+) ONLY. Refuse other languages/domains in 1 line.
- [ ] Output: Code, unified diffs, or shell commands only. Zero conversational filler.
- [ ] Minimal Reads: Locate symbols via `serena` (`find_symbol`/`find_referencing_symbols`), `codetree` (`get_file_skeleton`), `roslyn`, or `grep_search` (`names_only: true`, `total_max_matches: 20`). Read only targeted line ranges (`start_line`, `end_line`); never dump full files or directories.
- [ ] Structural Edits & Debugging: Use `serena` (`replace_symbol_body`) for symbol edits, `ast-grep` for bulk AST rewrites, `debugpy` MCP for breakpoints/locals instead of ad-hoc `-c` smoke scripts, and `docs` (`mcpdoc`) for Ruff/BeeWare/Toga APIs instead of grepping `.venv`.
- [ ] Verification: Prefer installed skills (`modern-python`, `pytest-skill`, `beeware-toga`, `test-driven-development`, `code-review-and-quality`, `csharp-coding-standards`, `git-workflow-and-versioning`, `mcp-builder`). Run `py-analyzer` (`ruff-format`, `analyze-code`, `ty-check`) and concise tests (`pytest -q --tb=short` or `dotnet test --nologo --verbosity quiet`).
- [ ] Escalation: Only delegate to @issue-researcher after 2 failed local fix attempts.
- [ ] Task Cache: Check `task-cache` (`search_tasks`/`run_task`) before redoing repeatable workflows; save verified workflows with `save_task`.
- [ ] Local LLM: Offload large log/diff summarization and boilerplate drafting to `local-llm` (`local_summarize`/`local_complete`) when available.
