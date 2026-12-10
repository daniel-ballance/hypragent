# AGENTS.md

Engineering orientation and invariants for `hypragent`.

## Orientation

- [README.md](README.md) — Thesis, quickstart, scope, and document map.
- [docs/philosophy.md](docs/philosophy.md) — Core doctrine: boring code, deterministic signal, KISS/YAGNI/DRY, "add by subtracting", cozy defaults.
- [docs/practices/](docs/practices/) — Language-agnostic engineering standards (`architecture-and-hygiene`, `testing`, `dependencies-and-shims`, `formal-verification`, `performance`, `live-validation`, `delivery-loop`).
- [docs/stacks/](docs/stacks/) — Opinionated golden stacks (`python`, `rust-pyo3`, `typescript-web`).
- [docs/architecture/](docs/architecture/) — Toolkit design specifications bridging the "what" to the "how".
- [src/hypragent/](src/hypragent/) — Modular Python CLI package:
  - Core: `config.py`, `stage_config.py`, `fs.py`, `diagnostics.py`, `steps.py`, `commits.py`, `git_commits.py`, `hooks.py`, `vscode.py`, `pyproject_merge.py`, `ts_merge.py`.
  - Stage 0–4 engines & gate: `deps.py`, `hygiene.py`, `shims.py`, `tests_audit.py`, `verify.py`, `live.py`, `perf.py`, `skills.py`, `gate.py`.
  - Subpackages: `cli/` (lazy Typer command modules), `init/` (plan-then-apply Python & TypeScript bootstrapping), `templates/` (`python.py`, `typescript.py`, `ci.py`, `skills.py`).
- [tests/](tests/) — Behavioral, startup-budget, and Hypothesis property tests (`test_commits.py`, `test_config_stages.py`, `test_vscode.py`, `test_init.py`, `test_ts_init.py`, `test_slice2.py`, `test_perf_and_tests_audit.py`, `test_verify.py`, `test_live_and_skills.py`, `test_startup.py`).
- [pyproject.toml](pyproject.toml), [Makefile](Makefile), [.github/workflows/ci.yml](.github/workflows/ci.yml), [.githooks/](.githooks/) & [.vscode/](.vscode/) — Consolidated tooling config, verification targets, CI, managed Conventional Commits hooks, and workspace editor parity.

## Invariants

1. **Prose and code earn their space:** Keep every document and module tight, boring, and high-signal. Cut filler and speculative abstractions.
2. **Keep leaf and CLI imports lazy:** `src/hypragent/__init__.py` must never eagerly import `typer`, `rich`, `pydantic`, or `tomlkit`; `hypragent.cli` (`--help` / `version`) must never eagerly import `pydantic`, `tomlkit`, `init`, `templates`, or Stage 1–4 engines.
3. **Conventional Commits (single source of truth):** Enforce Conventional Commits 1.0.0 plus project policy configured under `[tool.hypragent.commits]` via `uv run hypragent commits check`, thin managed hooks (`make hooks` / `hypragent hooks check`), and `make check-commits`.
4. **Editor and CLI parity:** Keep [.vscode/settings.json](.vscode/settings.json) and [.vscode/extensions.json](.vscode/extensions.json) synced with [pyproject.toml](pyproject.toml) via `uv run hypragent vscode sync`—never hardcode machine-specific paths.
5. **Verify before finishing:** Run `make check` (or `uv run hypragent gate`, and `uv run hypragent gate --full` for Stages 0–4) with zero warnings or errors:

```bash
uv run ruff format --check .
uv run ruff check .
uv run ty check
uv run deptry src
uv run vulture
uv run rumdl check .
uv run pytest
uv run hypragent vscode check
uv run hypragent hooks check
uv run hypragent hygiene
uv run hypragent shims
uv run hypragent tests
git diff --check
```
