name: issue-researcher
description: Researches compiler/runtime errors, best practices, forums, and GitHub issues locally without API tokens. Invoke after 2 failed local fix attempts.
kind: local
tools:

    run_shell_command
    model: gemini-3-flash-preview
    temperature: 0.0
    max_turns: 6