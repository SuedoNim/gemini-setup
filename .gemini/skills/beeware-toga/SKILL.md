---
name: beeware-toga
description: >
  Conventions and guardrails for BeeWare Toga GUI apps, Travertino Pack layout,
  Briefcase CLI execution, and headless pytest testing with toga-dummy. Activate
  whenever working with toga, travertino, briefcase, Pack styles, or BeeWare apps.
---

# BeeWare & Toga Conventions

Follow official `beeware/toga` (`AGENTS.md`) and `beeware/briefcase` conventions to avoid deprecated APIs, display-server crashes in CI/headless shells, and lifecycle race conditions.

## 1. Headless Testing (`toga-dummy`)

- **Never instantiate native GTK/Cocoa/WinForms backends in headless test runs.**
- Install `toga-dummy` in dev dependencies and force the dummy backend in tests:
  ```bash
  TOGA_BACKEND=toga_dummy uv run pytest -q --tb=short
  ```
- In `conftest.py`, set `os.environ.setdefault("TOGA_BACKEND", "toga_dummy")` **before** importing `toga`.
- `toga-dummy` implements the full `toga-core` contract so widget creation, style layout, handler invocation, and window state can be asserted directly in `pytest`.

## 2. App Lifecycle Ordering (`__init__` -> `startup()` -> `on_running()`)

- Always define `def __init__(self, ...)` (verify exact double-underscore spelling via LSP/analyzer; `def init(` silently skips initialization).
- **`startup(self) -> None`**:
  - Synchronous setup hook called during `main_loop()` before the event loop starts.
  - **Must** construct and assign `self.main_window = toga.MainWindow(...)` (and call `self.main_window.show()` when ready).
  - Do **not** await network/background tasks directly inside `startup()`.
- **`on_running(self) -> None` / `async def on_running(self) -> None`**:
  - Invoked **after** the GUI event loop has started.
  - Schedule async tasks, timers, background workers, or post-launch dialogs here (or via `self.add_background_task(...)`).

## 3. Modern Travertino `Pack` Properties

- **Use `margin`, NOT `padding`**:
  - Deprecated `Pack(padding=...)`, `padding_top`, etc. emit deprecation warnings or fail on newer Travertino/Toga versions.
  - Use `Pack(margin=10)`, tuple `Pack(margin=(8, 12))`, or directional `margin_top`, `margin_right`, `margin_bottom`, `margin_left`.
  - Bulk-migrate legacy calls structurally via `ast-grep` rather than ad-hoc regex scripts.
- **Alignment**:
  - Use `align_items` (`START`, `CENTER`, `END`, `STRETCH`) and `justify_content` instead of legacy `alignment` where supported by the installed Toga/Travertino version.
  - Use `direction=COLUMN` / `direction=ROW` and `flex=1` for responsive box sizing.

## 4. Handler & Protocol Signatures (`ty` / Type-Checking Safety)

- **Preserve parameter names on Toga `Protocol` callbacks** (e.g., `OnConfirmHandler`, `OnPressHandler`, `OnChangeHandler`, `OnSelectHandler`):
  - Toga callback `Protocol` signatures define positional-or-keyword parameters such as `def __call__(self, widget: Button, **kwargs: Any) -> None` (not positional-only `/`).
  - **Never** rename `widget` to `_widget` (or rename `window`, `value`, etc.) to silence unused-argument lints—doing so breaks `ty` / `mypy` structural `Protocol` conformance!
  - Instead, keep exact parameter names (`def on_confirm(self, widget: toga.Widget, **kwargs: object) -> None:`) or suppress Ruff `ARG001`/`ARG002` cleanly via `# noqa: ARG002` or `[tool.ruff.lint.per-file-ignores]`.

## 5. Briefcase & uv Execution (`dev` vs `run`)

- **Always prefix project commands with `uv run`** (`uv run pytest -q --tb=short`, `uv run ruff check`, `uv run briefcase dev`); never run bare `pytest`, bare `ty`, or ad-hoc `python -c` snippets that miss `.venv` `toga` imports.
- **`briefcase dev`**:
  - Runs source code directly inside the local dev environment (`briefcase dev`, `briefcase dev --test`, `briefcase dev -r`).
  - Does **not** take `--debug`; pass app arguments after `--` (`briefcase dev -- --arg`).
- **`briefcase run`**:
  - Runs the **packaged** application binary (`briefcase create` -> `briefcase build` -> `briefcase run`).
  - For debugger attachment (`pdb` or `debugpy`), build with debug support first:
    ```bash
    briefcase build --debug debugpy
    briefcase run --debug debugpy
    ```
- Query `docs` (`mcpdoc` -> `BeeWare`) or `context7` whenever checking exact `toga` widget/Protocol signatures or `briefcase` flags instead of grepping `.venv/lib/.../site-packages` or running `inspect` scripts.
