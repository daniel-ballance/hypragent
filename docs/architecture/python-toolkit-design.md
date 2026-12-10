# Python Toolkit Architecture (Bridging "What" to "How")

This document translates `hypragent`'s prose standards into a concrete toolkit architecture—prioritizing strict deterministic signal, cozy Astral/Pydantic/tiangolo ergonomics, and full parity between human editors (`.vscode/`), coding agents, and CI.

## Three Cooperating Layers

Every standard splits cleanly across three layers so mechanical checks never rely on LLM discipline, and agent judgment never gets wasted on grep-able boilerplate:

1. **Deterministic Engine (`hypragent` CLI):** Fast, zero-LLM Python CLI built on `uv`, `typer`, `rich`, and `pydantic`. Reads declarative config from `[tool.hypragent]` inside `pyproject.toml` (or `package.json["hypragent"]` in standalone TypeScript repos) and emits crisp human output or `--json` with deterministic exit codes (`0` pass, `1` drift/violation, `2` usage/config error).
2. **Agent Guidance (`AGENTS.md` + future portable skills):** Lean orientation and hard invariants pointing agents directly at deterministic `hypragent` commands for ground truth.
3. **Editor Parity Sync (`hypragent vscode`):** Derives and verifies `.vscode/settings.json` and `.vscode/extensions.json` directly from the project's declared stack—ensuring VS Code runs the exact same formatter, linter, type checker, Markdown checker, and test runner as CLI/CI.

## CLI Command Surface

Each subcommand maps cleanly to one practice and plugs into the 5-stage [Delivery Loop](../practices/delivery-loop.md):

| Command | Stage | Status | Responsibility |
| --- | --- | --- | --- |
| `hypragent init` | Bootstrap | **Implemented** | Plan-then-apply bootstrapper for greenfield Python (`uv init --lib`) or TypeScript (`--stack typescript`, `--profile lib\|cli\|api`, optional `--web-framework react\|svelte`), full-stack Python + TypeScript (`--with typescript`, `--web-dir`), or brownfield repos with JSONC-tolerant merges, `.vscode/` parity, managed hooks, `Makefile`, lean `AGENTS.md`, and unified Stage 1 verification. |
| `hypragent vscode` | Stage 1 | **Implemented** | `sync` generates/updates `.vscode/{settings,extensions}.json`; `check` fails CI/gates if editor settings drifted from `pyproject.toml` or `package.json`. Honors `vscode.sync = false`. |
| `hypragent commits` | Stage 1 | **Implemented** | Canonical Conventional Commits 1.0.0 + policy validator (`[tool.hypragent.commits]` or `package.json["hypragent"]["commits"]`: `check --file/--message/--range/--rev-range`, `prepare` for `git revert`/`Reapply` rewrites). |
| `hypragent hooks` | Stage 1 | **Implemented** | `sync` writes thin `.githooks/{commit-msg,prepare-commit-msg}` wrappers (protecting unmanaged `.githooks/` and existing `.git/hooks/` unless `--force`) and activates `core.hooksPath` only at the repository root (safe across nested packages and worktrees); `check` detects hook drift and inactive hooks. |
| `hypragent hygiene` | Stage 1 | **Implemented** | Downward-only ratchets (`file_loc`, `svelte_file_loc`, `test_file_loc`, `function_loc`, `nesting`, per-location `private_imports` with one-time `--baseline` and downward `--update-ratchet`), `forbid_imports` boundaries, `source_dirs`/flat-layout discovery, and test-hygiene bans (source-scraping & cross-test imports). |
| `hypragent shims` | Stage 0 / 1 | **Implemented** | Live index of `SHIM(<pkg>):` tags across Python and TypeScript source roots; validates `Remove when:` notes, `_shims/` quarantine, and AST-verified `object.__setattr__` escape hatches. |
| `hypragent deps` | Stage 0 | **Implemented** | Parses `uv.lock` and `pnpm-lock.yaml` (root importers + packages), joins direct, dev, and transitive shim-referenced packages against active `SHIM(<pkg>):` tags, and queries PyPI/npm latest GA releases (`--offline`, `--strict`). |
| `hypragent gate` | Stages 0–4 | **Implemented** | Streaming ordered pipeline runner (`--from-stage`, `--through`, `--full`) executing Stage 0 (`deps`), Stage 1 (`ruff`, `ty`, `deptry`, `vulture`, `rumdl`, `pytest`, `cargo`, `pnpm`, `vscode check`, `hooks check`, `hygiene`, `shims`, `tests`, `git diff --check`), Stage 2 (`verify`), Stage 3 (`live`), and Stage 4 (`perf`) with `[tool.hypragent.gate] skip`, `--sync`, `--fail-fast/--no-fail-fast`, and `--json`. |
| `hypragent tests` | Stage 1 | **Implemented** | Deterministic test-signal audit: catches bare `time.sleep`/`asyncio.sleep`/`anyio.sleep`/`setTimeout` sync smells, Python `inspect.getsource` & `src/` source-scraping, and optional `--durations` slow-test outliers (`max_test_duration_ms`). |
| `hypragent verify` | Stage 2 | **Implemented** | Model-to-source sync-drift checker (`Covers:` + `Synced-To: <sha>` across committed & uncommitted diffs), thin checker dispatch (`TLA+`/`Quint`/`Bend`/`Lean`/property harnesses), isolated `--check-bite` mutation checks, and `--mark-synced` stamping. |
| `hypragent live` | Stage 3 | **Implemented** | Deterministic live smoke runner for real CLIs, ephemeral loopback APIs/web servers (with readiness polling and process-group teardown), artifact capture (`.hypragent/live/`), and explicit honest `uncovered_layers` reporting. |
| `hypragent perf` | Stage 4 | **Implemented** | Declarative `sys.modules` lazy-import budgets with automatic `-X importtime` culprit attribution, TypeScript `dist/` raw/gzip bundle ceilings, offline median benchmarks with dual-threshold baseline diffing (`--record-baseline`), and `--profile-imports`. |
| `hypragent skills` | Stage 2–4 | **Implemented** | Bundled portable agent skills (`list`, `sync`, `check`) for adversarial live QA (`live-qa`), targeted formal verification (`formal-verify`), and measure-first profiling (`perf-profile`), with unmanaged-file protection and drift detection. |

## `hypragent init` Lifecycle

Instead of static template engines (Cookiecutter / Copier) that drift after day one and break on existing repositories, `hypragent init` plans and validates all merges before writing, composes directly on `uv init --lib` for greenfield Python, and stays idempotent across greenfield and brownfield repos:

1. **Snapshot & plan before writes:** Reads existing manifests (including JSONC `tsconfig.json` and `.vscode/*.json`), validates all config merges, and snapshots pre-existing files (`.gitignore`, `src/<pkg>/__init__.py`) so legacy repos are never clobbered.
2. **Delegate base Python scaffolding to `uv init --lib` (greenfield only):** Runs `uv init --lib --build-backend uv` (or `maturin` with `--with rust-pyo3`) when no `pyproject.toml` exists so `uv` owns `.python-version`, `src/` layout, and base metadata.
3. **Merge strict config into `pyproject.toml` via `tomlkit`:** Format-preserving merges consolidate `[dependency-groups] dev`, `[tool.ruff]`, `[tool.ty]`, `[tool.pytest.ini_options]`, `[tool.rumdl]`, `[tool.deptry]`, `[tool.vulture]`, and `[tool.hypragent]` into **one file** without clobbering comments or out-of-order user tables.
4. **Strict separation of *seed-once* vs. *managed* files:**
   - **Seed-once** (written only if absent, or only overwriting freshly generated `uv init` defaults): `.gitignore`, `Makefile`, `AGENTS.md`, `README.md`, starter `src/` & `tests/`, and optional `.github/workflows/ci.yml`.
   - **Managed** (kept aligned via `hypragent vscode sync` / `hypragent hooks sync`): `.vscode/settings.json` (merging only hypragent-owned keys), `.vscode/extensions.json`, and `.githooks/` wrappers (preserving unmanaged user hooks unless `--force`).
5. **Cozy profiles & safe adoption:**
   - `--profile lib` (default), `--profile cli` (`typer` + `rich` + `pydantic-settings` + lazy-safe entrypoint + startup-budget test), `--profile api` (`fastapi` + `uvicorn` + `pydantic-settings`, optional `--with-db` for `sqlmodel`).
   - `--dry-run` previews every create/update—including unified diffs for modified manifests and configs plus planned `core.hooksPath` activation—without touching disk; `--verify` runs the unified Stage 1 `gate` (`uv sync`, `ruff`, `ty`, `deptry`, `vulture`, `rumdl`, `pytest`, `vscode check`, `hooks check`, `hygiene`, `shims`, `git diff --check`) and prints the full action table even on verification failure.

## Declarative Config Surface (`[tool.hypragent]`)

Every key below is implemented and validated strictly (`extra = "forbid"`) by `hypragent`:

```toml
[tool.hypragent]
stacks = ["python"] # supported: "python", "rust-pyo3", "typescript" (alias: "typescript-web")
# web_framework = "svelte" # optional: "react" or "svelte"
# web_dir = "web"          # companion TS directory for full-stack repos
# source_dirs = ["lib"]    # optional explicit scan roots for non-standard layouts
ratchet_file = ".hypragent/ratchet.json"

[tool.hypragent.gate]
# skip = ["vulture", "rumdl"] # optional Stage 1 step names to omit

[tool.hypragent.caps]
file_loc = 650
svelte_file_loc = 700
test_file_loc = 750
function_loc = 120
nesting = 6
private_imports = 0

[tool.hypragent.boundaries]
forbid_source_scraping = true
forbid_cross_test_imports = true
# forbid_imports = [{ from = "src/myapp/core", forbid = ["fastapi"] }]

[tool.hypragent.shims]
quarantine_dirs = ["_shims"]
require_remove_when = true
require_tag_on_setattr = true

[tool.hypragent.vscode]
sync = true

[tool.hypragent.commits]
max_header_length = 100
max_line_length = 100

[tool.hypragent.tests]
forbid_sleep = true
forbid_source_scraping = true
# max_test_duration_ms = 2000

[tool.hypragent.verify]
scan_dirs = ["specs", "formal", "models"]
fail_on_uncommitted_drift = true
# targets = [{ name = "lock", spec = "specs/lock.qnt", command = ["quint", "verify", "specs/lock.qnt"] }]

[tool.hypragent.live]
artifacts_dir = ".hypragent/live"
# targets = [{ name = "health", kind = "api", command = ["uvicorn", "app:app", "--port", "{port}"], ready_url = "http://127.0.0.1:{port}/health" }]

[tool.hypragent.perf]
baseline_file = ".hypragent/perf-baseline.json"
max_regression_pct = 20.0
min_regression_ms = 50.0
# import_budgets = [{ name = "leaf", import_module = "myapp", forbid = ["fastapi"] }]
# benchmarks = [{ name = "version", command = ["uv", "run", "myapp", "version"], max_ms = 500.0 }]

[tool.hypragent.skills]
target_dir = ".agents/skills"
enabled = ["live-qa", "formal-verify", "perf-profile"]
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
  "python.defaultInterpreterPath": "${workspaceFolder}/.venv",
  "python.languageServer": "None",
  "ty.disableLanguageServices": false,
  "python.testing.pytestEnabled": true,
  "python.testing.unittestEnabled": false,
  "[python]": {
    "editor.defaultFormatter": "charliermarsh.ruff",
    "editor.formatOnSave": true,
    "editor.codeActionsOnSave": {
      "source.fixAll.ruff": "explicit",
      "source.organizeImports.ruff": "explicit"
    }
  },
  "[markdown]": {
    "editor.defaultFormatter": "rvben.rumdl",
    "editor.formatOnSave": true,
    "editor.codeActionsOnSave": {
      "source.fixAll.rumdl": "explicit"
    },
    "files.trimTrailingWhitespace": false
  },
  "[toml]": {
    "editor.formatOnSave": true
  }
}
```

Key design rule: `hypragent vscode sync` owns a clean, predictable set of workspace keys without clobbering unrelated user-local VS Code preferences—and `hypragent vscode check` flags drift whenever `pyproject.toml` or `package.json` changes (unless `[tool.hypragent.vscode] sync = false`).

## Phased Implementation Status

1. **Vertical Slice 1 — Bootstrap, Commits, Hooks & Editor Parity (`init`, `vscode`, `commits`, `hooks`) — *Shipped*:**
   Python and standalone/full-stack TypeScript bootstrapping (`lib`/`cli`/`api`, optional React/Svelte), JSONC-tolerant merges, Conventional Commits 1.0.0 engine, managed worktree-safe hooks, and `.vscode/` parity.
2. **Vertical Slice 2 — Hygiene, Shims, Deps & Unified Stage 1 Gate (`hygiene`, `shims`, `deps`, `gate`) — *Shipped*:**
   Downward-only ratchets, AST complexity & boundary checks, `SHIM(<pkg>):` quarantine auditing, `uv.lock`/`pnpm-lock.yaml` + registry shim-join checks, unified Stage 1 step registry, and lazy modular `cli/` + `init/` subpackages.
3. **Vertical Slice 3 — Test Signal, Formal Verification, Live Validation, Performance & Bundled Skills (`tests`, `verify`, `live`, `perf`, `skills`, `gate --full`) — *Shipped*:**
   Sleep/source-scraping/duration test audits, `Covers:`/`Synced-To:` model drift + checker dispatch + isolated mutation-bite checks, deterministic Stage 3 CLI/loopback live smoke with honest `uncovered_layers` reporting, declarative `sys.modules`/`-X importtime`/bundle-size/dual-threshold perf gates, bundled portable agent skills, and unified Stage 0–4 pipeline execution.
