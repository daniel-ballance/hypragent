# Python Toolkit Architecture (Bridging "What" to "How")

This document translates `hypragent`'s prose standards into a concrete, Python-first toolkit architecture—prioritizing strict deterministic signal, cozy Astral/Pydantic/tiangolo ergonomics, and full parity between human editors (`.vscode/`), coding agents, and CI.

## Three Cooperating Layers

Every standard splits cleanly across three layers so mechanical checks never rely on LLM discipline, and agent judgment never gets wasted on grep-able boilerplate:

1. **Deterministic Engine (`hypragent` CLI):** Fast, zero-LLM Python CLI built on `uv`, `typer`, `rich`, and `pydantic`. Reads declarative config from `[tool.hypragent]` inside `pyproject.toml` (consolidating all tool configs in one file to avoid dotfile sprawl) and emits crisp human output or `--json` with deterministic exit codes.
2. **Portable Agent Playbooks (`skills/` + `AGENTS.md` templates):** Repo-agnostic skills for judgment-heavy work (reading upstream changelogs, deciding whether a shim can be retired, pruning low-signal tests, writing/reconciling formal specs, running adversarial live QA, executing "add by subtracting" passes). Every skill invokes the `hypragent` CLI for ground truth.
3. **Editor Parity Sync (`hypragent vscode`):** Derives and verifies `.vscode/settings.json` and `.vscode/extensions.json` directly from the project's declared stack and `pyproject.toml`—ensuring VS Code runs the exact same formatter, linter, type checker, Markdown checker, and test runner as CLI/CI.

## CLI Command Surface

Each subcommand maps cleanly to one practice and plugs into the 5-stage [Delivery Loop](../practices/delivery-loop.md):

| Command | Stage | Status | Responsibility |
| --- | --- | --- | --- |
| `hypragent init` | Bootstrap | **Implemented** | Bootstraps greenfield Python (`uv init`) or TypeScript (`--stack typescript`, `--profile lib\|cli\|api`, optional `--web-framework react\|svelte`), full-stack Python + TypeScript (`--with typescript`), or adopts brownfield repos with consolidated config, `.vscode/` parity, managed hooks, `Makefile`, and lean `AGENTS.md`. |
| `hypragent vscode` | Stage 1 | **Implemented** | `sync` generates/updates `.vscode/{settings,extensions}.json`; `check` fails CI/gates if editor settings drifted from `pyproject.toml` or `package.json`. |
| `hypragent commits` | Stage 1 | **Implemented** | Canonical Conventional Commits 1.0.0 + policy validator (`[tool.hypragent.commits]` or `package.json["hypragent"]["commits"]`: `check --file/--message/--range`, `prepare` for `git revert` rewrites). |
| `hypragent hooks` | Stage 1 | **Implemented** | `sync` writes thin `.githooks/{commit-msg,prepare-commit-msg}` wrappers and sets `core.hooksPath` safely; `check` detects hook drift. |
| `hypragent deps` | Stage 0 | *Planned* | Read-only PyPI latest-GA check, OSV vulnerability scan, `uv lock --upgrade --dry-run` downgrade/warning detector, and automatic join against active `SHIM(...)` tags. |
| `hypragent shims` | Stage 0 / 1 | *Planned* | Live index of `SHIM(<pkg>):` tags; validates `Remove when:` notes, `_shims/` quarantine, and tagged escape hatches (`object.__setattr__` / monkeypatches). |
| `hypragent hygiene` | Stage 1 | *Planned* | Downward-only ratchets (`file_loc`, `function_loc`, `nesting`, `private_imports` with `--update-ratchet` and `--previous-ratchet`), package boundary guards, banned-library checks, centralized env-config checks, PEP 810 `lazy import` leaf guards, and dead-code check orchestration. |
| `hypragent tests` | Stage 1 | *Planned* | Antimicrobial test-signal audit: bans source-scraping and cross-test imports, flags sleep-polling and determinism smells, checks test-duration budgets, and runs scoped mutation checks on changed files. |
| `hypragent verify` | Stage 2 | *Planned* | Source-revision sync-drift checker (generalized from `Synced to commit <sha>` skill headers), pinned deterministic TLA+/TLC runner (extensible to `Quint`/`everystate` and `Bend`/`Lean`), and property-suite runner. |
| `hypragent perf` | Stage 4 | *Planned* | Deterministic `sys.modules` startup checks, `python -X importtime` forbidden-eager-import gate, CLI cold-start timings, scaling linearity checks, and dual-threshold (`>threshold_pct` AND `>min_delta_ms`) JSON baseline diffing. |
| `hypragent gate` | Stages 0–4 | *Planned* | Ordered runner chaining the 5-stage pipeline (`--stage`, `--strict`, `--json`) locally and in CI. |

## `hypragent init` & `sync` Lifecycle

Instead of static template engines (Cookiecutter / Copier) that drift after day one and break on existing repositories, `hypragent init` composes directly on top of `uv init` and stays idempotent across greenfield and brownfield repos:

1. **Delegate base scaffolding to `uv init` (greenfield only):** Runs `uv init --package` (with `uv_build`) when no `pyproject.toml` exists so `uv` owns `.python-version`, `src/` layout, and base metadata.
2. **Merge strict config into `pyproject.toml` via `tomlkit`:** Format-preserving merges consolidate `[dependency-groups] dev`, `[tool.ruff]`, `[tool.ty]`, `[tool.pytest.ini_options]`, `[tool.rumdl]`, and `[tool.hypragent]` into **one file** without clobbering comments or user sections.
3. **Strict separation of *seed-once* vs. *managed* files:**
   - **Seed-once** (written only if absent): `AGENTS.md`, `.gitignore`, `README.md`, starter `src/` & `tests/test_smoke.py`, `.github/workflows/ci.yml`.
   - **Managed** (kept aligned via `hypragent vscode sync` / `hypragent sync`): `.vscode/settings.json` (merging only hypragent-owned keys so user overrides survive), `.vscode/extensions.json`, and bundled skills.
4. **Cozy profiles & safe adoption:**
   - `--profile lib` (default), `--profile cli` (`typer` + `rich` + `pydantic-settings` + lazy-safe entrypoint), `--profile api` (`fastapi` + `uvicorn` + `pydantic-settings`, optional `--with db` for `sqlmodel`).
   - `--dry-run` previews every create/update without touching disk; `--verify` runs `uv sync` + Stage 1 checks (`ruff`, `ty`, `rumdl`, `pytest`, `hypragent vscode check`) so greenfield repos start 100% green on second 1.
   - Zero unnecessary files on new repos: no `.rumdl.toml`, `ruff.toml`, `pytest.ini`, or empty ratchet file until legacy debt actually exists.

## Declarative Config Surface (`[tool.hypragent]`)

Instead of copying 600-line custom hygiene scripts across repositories, each repo declares its project-specific facts in `pyproject.toml`:

```toml
[tool.hypragent]
stacks = ["python"] # optional: "rust-pyo3", "typescript" (alias: "typescript-web")
ratchet_file = ".hypragent/ratchet.json"

[tool.hypragent.caps]
file_loc = 650
test_file_loc = 750
function_loc = 120
nesting = 6
private_imports = 0

[tool.hypragent.boundaries]
# Example: keep core UI-framework-free and standalone packages isolated
forbid_imports = [
  { from = "myapp-core", forbid = ["textual", "myapp.tui"] },
]
settings_module = "myapp/settings.py"
env_prefix = "MYAPP_"

[tool.hypragent.lazy]
leaf_modules = ["myapp.cli", "myapp.settings", "myapp.telemetry"]
forbid_eager = ["pydantic_ai", "textual", "fastapi", "opentelemetry"]

[tool.hypragent.shims]
quarantine_dirs = ["src/myapp/_shims"]
require_remove_when = true
require_tag_on_setattr = true

[tool.hypragent.tests]
forbid_source_scraping = true
forbid_cross_test_imports = true
forbid_bare_sleep = true
max_single_test_ms = 2000

[tool.hypragent.vscode]
sync = true
```

## Complementary `.vscode/` Parity Blueprint

When `hypragent vscode sync` runs on a Python project, it writes workspace-relative configuration with zero conflicting extensions or machine-specific paths:

- **Recommended extensions (`.vscode/extensions.json`):**
  - Core Python + Docs: `ms-python.python`, `charliermarsh.ruff`, `astral-sh.ty`, `rvben.rumdl`, `tamasfe.even-better-toml`
  - Added automatically when `rust-pyo3` is enabled: `rust-lang.rust-analyzer`
  - Added automatically when `typescript` (or `typescript-web`) is enabled: `oxc.oxc-vscode`, plus `svelte.svelte-vscode` for Svelte workspaces
- **Workspace settings (`.vscode/settings.json`) for Python + Markdown:**

```json
{
  "files.eol": "\n",
  "files.insertFinalNewline": true,
  "files.trimTrailingWhitespace": true,
  "editor.formatOnSave": true,
  "python.defaultInterpreterPath": "${workspaceFolder}/.venv/bin/python",
  "python.languageServer": "None",
  "ty.disableLanguageServices": false,
  "python.testing.pytestEnabled": true,
  "python.testing.unittestEnabled": false,
  "[python]": {
    "editor.defaultFormatter": "charliermarsh.ruff",
    "editor.codeActionsOnSave": {
      "source.fixAll.ruff": "explicit",
      "source.organizeImports.ruff": "explicit"
    }
  },
  "[markdown]": {
    "editor.defaultFormatter": "rvben.rumdl",
    "editor.codeActionsOnSave": {
      "source.fixAll.rumdl": "explicit"
    },
    "files.trimTrailingWhitespace": false
  }
}
```

Key design rule: `hypragent vscode sync` owns a clean, predictable set of workspace keys without clobbering unrelated user-local VS Code preferences—and `hypragent vscode check` flags drift whenever `pyproject.toml` changes (for example, adding `rust-pyo3` or `typescript-web` to `stacks`).

## Phased Implementation Order

1. **Vertical Slice 1 — Bootstrap & Editor Parity (`init` + `vscode`):**
   Build the `uv` Python package, declarative `[tool.hypragent]` Pydantic config loader, `hypragent vscode sync/check` parity engine, and `hypragent init` (greenfield `uv init` composition + brownfield `tomlkit` merge + `--profile lib|cli|api` + `--dry-run` + `--verify`). Dogfood immediately on `hypragent` itself and smoke-test a real generated project.
2. **Vertical Slice 2 — Hygiene, Shims & Deps (`hygiene` + `shims` + `deps`):**
   Build the downward ratchet engine, AST hygiene checks, shim index + PyPI/OSV/`uv lock --upgrade --dry-run` join. **Litmus test:** run read-only against a real multi-package Python workspace to verify it handles non-trivial boundaries without special-case hacks.
3. **Vertical Slice 3 — Test Signal, Dead Code, Verification & Full Gate (`tests` + `perf` + `verify` + `skills/` + `gate`):**
   Add antimicrobial test checks (anti-flake, duration budgets, scoped mutation hooks), dead-code integration, `-X importtime` + baseline benchmark runner, revision-backed verification sync checking, portable `skills/`, and the 5-stage `gate`.
4. **Vertical Slice 4 — Web & Rust Multi-Stack Parity:**
   Extend `init`, `vscode`, and checks for TypeScript/React/Svelte (`pnpm`, `vite`, `oxlint`, `knip`, `svelte-check`/`tsc`, `vitest`, `fast-check`, Oxc/Svelte `.vscode/` layer) and Rust/PyO3 (`maturin`, `clippy`, `cargo-machete`, `.pyi` stub parity, `rust-analyzer` `.vscode/` layer).
