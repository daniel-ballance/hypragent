# AGENTS.md

Engineering orientation and invariants for `hypragent`.

## Orientation

- [README.md](README.md) — Thesis, scope, and document map.
- [docs/philosophy.md](docs/philosophy.md) — Core doctrine: boring code, deterministic signal, KISS/YAGNI/DRY, "add by subtracting", cozy defaults.
- [docs/practices/](docs/practices/) — Language-agnostic engineering standards (`architecture-and-hygiene`, `testing`, `dependencies-and-shims`, `formal-verification`, `performance`, `live-validation`, `delivery-loop`).
- [docs/stacks/](docs/stacks/) — Opinionated golden stacks (`python`, `rust-pyo3`, `typescript-web`).
- [docs/architecture/](docs/architecture/) — Toolkit design specifications bridging the "what" to the "how".
- [src/hypragent/](src/hypragent/) — Python CLI package (`cli.py`, `config.py`, `fs.py`, `commits.py`, `git_commits.py`, `hooks.py`, `vscode.py`, `pyproject_merge.py`, `ts_merge.py`, `init_project.py`, `init_ts.py`, `templates.py`, `ts_templates.py`).
- [tests/](tests/) — Behavioral, startup-budget, and Hypothesis property tests (`test_commits.py`, `test_vscode.py`, `test_init.py`, `test_ts_init.py`, `test_startup.py`).
- [pyproject.toml](pyproject.toml), [Makefile](Makefile), [.githooks/](.githooks/) & [.vscode/](.vscode/) — Consolidated tooling config, verification targets, managed Conventional Commits hooks, and workspace editor parity.

## Invariants

1. **Prose and code earn their space:** Keep every document and module tight, boring, and high-signal. Cut filler and speculative abstractions.
2. **Keep leaf imports lazy:** `src/hypragent/__init__.py` must never eagerly import `typer`, `rich`, `pydantic`, or `tomlkit`.
3. **Conventional Commits (single source of truth):** Enforce Conventional Commits 1.0.0 plus project policy configured under `[tool.hypragent.commits]` via `uv run hypragent commits check`, thin managed hooks (`make hooks` / `hypragent hooks check`), and `make check-commits`.
4. **Editor and CLI parity:** Keep [.vscode/settings.json](.vscode/settings.json) and [.vscode/extensions.json](.vscode/extensions.json) synced with [pyproject.toml](pyproject.toml) via `uv run hypragent vscode sync`—never hardcode machine-specific paths.
5. **Verify before finishing:** Run `make check` (or all commands below) with zero warnings or errors:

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
git diff --check
```
