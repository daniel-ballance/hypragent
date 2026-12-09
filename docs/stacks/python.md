# Python Golden Stack

Following [Cozy, ergonomic defaults (the Rule of Two)](../philosophy.md#cozy-ergonomic-defaults-the-rule-of-two): for every recurring Python problem, pick **one** default—preferring the standard library when it is clean and boring, and otherwise leaning first on cohesive, ergonomic ecosystems (**Astral**, **Pydantic**, and **tiangolo**) that pair coziness with strict, deterministic signal.

Entries marked *(confirm)* are open slots where we should settle on a single blessed choice.

## Ecosystem Gravity

When evaluating a Python tool or library, prefer this order:

1. **Python Standard Library** (when it is already clean, safe, and ergonomic).
2. **Astral** (`uv`, `uv_build`, `ruff`, `ty`) — ultra-fast, strict, zero-friction tooling that maximizes deterministic signal.
3. **Pydantic** (`pydantic`, `pydantic-settings`, `pydantic-ai`, `pydantic-evals`, `logfire`) — typed data contracts, configuration, and agentic primitives.
4. **tiangolo** (`typer`, `fastapi`, `sqlmodel`) — cozy, type-driven frameworks with great ergonomics and clear error diagnostics.
5. **Best-of-breed cozy libraries** for gaps outside the above (one per recurring use case).

## Standard Library First

Reach for stdlib before adding any dependency:

| Use case | Go-to | Notes |
|---|---|---|
| Paths & filesystem | `pathlib`, `tempfile`, `shutil` | Never raw string path concatenation; wrap atomic write helpers once per repo. |
| Subprocesses | `subprocess` / `asyncio.create_subprocess_exec` | Prefer argv lists over `shell=True`. |
| TOML (read-only) | `tomllib` | Zero dependencies for reading config/manifests. |
| Lightweight internal structs | `dataclasses` (`slots=True`, `frozen=True`) | For pure internal value objects that don't cross I/O boundaries. |
| Timing & import profiling | `time.perf_counter`, `python -X importtime`, `profiling.sampling` *(3.15+)* | Always the first step before reaching for external profilers. |
| Logging (core) | `logging` | Keep structured formatting and secret redaction centralized in one telemetry/logging module. |

## Blessed External Go-Tos

When stdlib falls short, standardize on one library per category and ban competing duplicates via strict lint rules:

| Use case | Go-to | Avoid / Standardize Away From |
|---|---|---|
| Env, lockfile & workspaces | `uv` + `uv_build` *(Astral)* | `pip`, `poetry`, `pipenv`, `setuptools` (unless forced by legacy build) |
| Linting & formatting | `ruff` *(Astral, strict rules + `C90`, `PLR0912`, `PLR0915`, `PERF`, `TID251`)* | `flake8`, `black`, `isort` |
| Markdown linting & formatting | `rumdl` *(configured in `[tool.rumdl]`, with `ruff` for fenced Python blocks)* | `markdownlint`, unlinted `README`/`AGENTS`/`SKILL` docs |
| Static type checking | `ty` *(Astral, strict config + per-file `[[tool.ty.overrides]]` debt ratchet)* | Untyped code or multiple competing checkers |
| Testing | `pytest` *(strict markers/config)* | `unittest` boilerplate |
| Property-based testing | `hypothesis` | Hand-rolled random fuzz loops |
| Dead code detection | `vulture` | Leaving unused functions, classes, and branches unmonitored |
| Dependency hygiene | `deptry` | Unused, missing, or accidental transitive imports |
| Architecture layer contracts | `import-linter` | Undocumented cross-layer imports leaking between modules |
| CLI & terminal formatting | `typer` *(tiangolo)* + `rich` | `argparse`, raw `click`, `pydantic-settings` `CliApp` *(exception: zero-dep standalone scripts)* |
| Interactive TUI | `textual` | Ad-hoc curses / raw ANSI loops |
| Data validation & wire schemas | `pydantic` (`BaseModel`, `TypeAdapter`, `pydantic_core`) | `dataclasses.asdict` + manual `json` validation, `marshmallow`, `attrs` for I/O schemas |
| Layered configuration | `pydantic-settings` | Scattered `os.getenv()` calls across modules |
| HTTP APIs / web servers | `fastapi` *(tiangolo)* + `uvicorn` (`starlette` when only a bare ASGI layer is needed) | Ad-hoc WSGI stacks or mismatched frameworks |
| Relational database / ORM | `sqlmodel` *(tiangolo)* | Hand-written SQL string assembly or split Pydantic/ORM schemas |
| HTTP client | `httpx2` *(or `httpx` where `httpx2` is unavailable)* | `requests`, `aiohttp`, `urllib.request` |
| Structured async / retries | `anyio`, `tenacity` *(confirm)* | Hand-rolled retry/backoff loops |
| Format-preserving TOML writes | `tomlkit` | Regex-patching or rewriting user TOML files |
| YAML | `pyyaml` (`safe_load` only) | Unsafe loaders |
| Live CPU profiling | `py-spy` | Guessing hotspots without flamegraphs |
| Telemetry & observability (optional) | `opentelemetry` / `logfire` *(Pydantic)* | Always an optional extra—never in core runtime deps |
| Native / CPU-hot extensions | **Rust via PyO3 + Maturin** | C/Cython extensions (see boundary rules below) |

## Python-Specific "What" Invariants

1. **Consolidate tooling config in `pyproject.toml`:**
   - Keep tool configuration (`uv`, `ruff`, `ty`, `pytest`, `rumdl`, `hypragent`) under `[tool.*]` in `pyproject.toml` rather than scattering dotfiles (`ruff.toml`, `pytest.ini`, `.rumdl.toml`, `setup.cfg`) across the repo root.
   - Fewer config files means fewer places for human settings, editor extensions, and coding agents to drift apart.

2. **Strict deterministic configs by default:**
   - Run `ty` in strict mode (`all = "error"`, `error-on-warning = true`), using per-file `[[tool.ty.overrides]]` only as a shrinking brownfield debt ratchet.
   - Run `ruff` at 88-char line length with `E501`, complexity/performance rules (`C90`, `PLR0912`, `PLR0915`, `PERF`), and `TID251` banned-API rules, plus `ruff format --check .`.
   - Run `pytest` with strict config/markers so typos and silent skips fail loudly.
   - Use strict Pydantic models at external boundaries where silent coercion would mask bugs.

3. **Startup & lazy-import hygiene:**
   - Entrypoints (`cli/`) and leaf utility modules must never eagerly import heavy runtime, UI, network, SDK, or telemetry libraries at module top level.
   - Enforce startup budgets deterministically by testing which modules appear in `sys.modules` after importing leaf packages or invoking `--help` (zero timing flakiness), paired with `python -X importtime` and Python 3.15's `profiling.sampling`.
   - On Python 3.14+, drop boilerplate `from __future__ import annotations` (PEP 649 deferred evaluation is native); on Python 3.15+, prefer PEP 810 `lazy import`, `frozendict`, and closed `TypedDict` where they tighten invariants.

4. **Lean core dependencies, explicit extras:**
   - Optional integrations (providers, telemetry, browser/MCP adapters) live in `[project.optional-dependencies]`, never in core `dependencies`.
   - Missing optional dependencies fail with a clear, actionable install message naming the exact extra.

5. **Quarantined shims:**
   - Upstream library workarounds live under `_shims/<upstream>/` (one module per upstream gap).
   - Every shim (quarantined or narrowly co-located) carries a `SHIM(<upstream>):` tag and a `Remove when:` condition within a few lines.
   - Escape hatches like `object.__setattr__` or monkeypatches are only allowed with an adjacent `SHIM(...)` tag.

6. **Centralized configuration:**
   - App environment variables (`<APP>_*`) are read in a single `settings.py` module backed by `pydantic-settings` (with narrow, explicitly documented bootstrap exceptions if needed).

7. **Clean async & cancellation semantics:**
   - Never block the `asyncio` event loop with synchronous CPU or disk work on active paths.
   - Treat teardown and cleanup cancellation carefully (e.g., direct `asyncio.Task.cancel()` can pierce `anyio.CancelScope(shield=True)` during reap/cleanup awaits).

8. **Rust (PyO3 + Maturin) boundary discipline:**
   - Drop to Rust only when profiling proves a real CPU, concurrency, memory, or native-ecosystem need—never prematurely.
   - Keep the Python ↔ Rust FFI seam narrow, boring, and strongly typed (with checked-in `.pyi` stubs so Python callers and agents see exact types).
   - Apply the same principles on the Rust side: strict clippy/compiler lints, property tests (`proptest`), dead-code/unused-dep hygiene, and targeted verification for unsafe or stateful boundaries.

---

*Companion stacks: [Rust + PyO3 + Maturin](rust-pyo3.md) and [TypeScript, React Web & Svelte](typescript-web.md).*
