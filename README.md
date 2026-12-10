# hypragent

A practical engineering doctrine and deterministic CLI toolkit for high-signal **agentic software development**.

## Quickstart

Install `hypragent` as a standalone CLI tool with `uv`:

```bash
uv tool install git+https://github.com/daniel-ballance/hypragent.git
# Or from a local checkout:
uv tool install .
```

Bootstrap a new repo, preview adoption on an existing repo, or run the Stage 1 gate:

```bash
# Bootstrap Python (lib, cli, or api) or standalone TypeScript (with optional React / Svelte)
hypragent init my-lib
hypragent init my-cli --profile cli
hypragent init my-ts-lib --stack typescript
hypragent init my-app --profile api --with typescript --web-framework svelte

# Preview brownfield adoption safely with unified diffs (no files modified)
hypragent init . --dry-run

# Baseline legacy size/complexity debt once, then run Stage 1 or full Stage 0-4 gate
hypragent hygiene --baseline
hypragent gate
hypragent gate --full

# Sync bundled portable agent skills (live-qa, formal-verify, perf-profile)
hypragent skills sync
```

Implemented commands across all 5 stages: `init`, `vscode (sync|check)`, `hooks (sync|check)`, `commits (check|prepare)`, `deps` (`--offline` / `--strict`), `hygiene` (`--baseline` / `--update-ratchet`), `shims`, `tests` (`--durations`), `verify` (`--drift-only` / `--check-bite` / `--mark-synced`), `live` (`--target`), `perf` (`--record-baseline` / `--profile-imports`), `skills (list|sync|check)`, `gate` (`--from-stage` / `--through` / `--full`), and `version`. All check commands support `--json`.

Configure per-project stacks, caps, boundaries, commit policy, `source_dirs`, skipped gate steps (`[tool.hypragent.gate]`), and Stage 1–4 targets (`tests`, `verify`, `live`, `perf`, `skills`) in `pyproject.toml` or `package.json["hypragent"]`.

## Thesis

Coding agents amplify whatever structure is already in a repository—and their reliability scales directly with the **deterministic signal** you give them.

Without clear boundaries and strict feedback loops, agents are entropy multipliers: they append to god-files, invent duplicate libraries, hack around upstream bugs inline, write bloated mock tests to declare victory, and leave dead code behind. With strict static checks, cozy standardized toolsets, isolated shims, high-signal tests, targeted proofs, and live validation, agents get fast, unambiguous signal—and become force multipliers.

## Scope

Language-agnostic principles come first, paired with language-specific golden stacks (**Python**, **Rust via PyO3 + Maturin**, and **TypeScript** with optional **React** or **Svelte**), plus workspace-level editor parity (`.vscode/`) so your IDE runs the exact same checks as your agents and CI.

## Map

- **Doctrine**
  - [Philosophy](docs/philosophy.md) — Boring code, deterministic signal, KISS/DRY/YAGNI, "add by subtracting", and cozy defaults (the Rule of Two).
- **Practices** *(Enforced across Stages 0–4 by the CLI and bundled agent skills)*
  - [Architecture & Hygiene](docs/practices/architecture-and-hygiene.md) — Strict static configs, anti-monolith boundaries, dead code removal, encapsulation, and downward-only debt ratchets.
  - [Testing](docs/practices/testing.md) — Signal over volume; antimicrobial to test bloat, source-scraping, and flakiness.
  - [Dependencies & Shims](docs/practices/dependencies-and-shims.md) — Running the latest compatible releases and isolating workarounds so they can be retired cleanly.
  - [Formal Verification](docs/practices/formal-verification.md) — Targeted ladder (`hypothesis`/`fast-check` → `TLA+`/`Quint`/`everystate` → `Bend`/`Lean`) kept strictly in sync with code.
  - [Performance](docs/practices/performance.md) — Treating speed, startup, lazy loading, and profiling as first-class across both app code and tests.
  - [Live Validation](docs/practices/live-validation.md) — Driving the real artifact in its real environment (tmux, Playwright, simulators, Computer Use).
  - [Delivery Loop & Editor Parity](docs/practices/delivery-loop.md) — The 5-stage ordered gate, lean `AGENTS.md`, and `.vscode/` parity between humans and agents.
- **Golden Stacks**
  - [Python](docs/stacks/python.md) — Stdlib-first + Astral, Pydantic, and tiangolo defaults.
  - [Rust + PyO3 + Maturin](docs/stacks/rust-pyo3.md) — Narrow, typed FFI seams and strict Rust hygiene when profiling justifies native code.
  - [TypeScript (with optional React & Svelte)](docs/stacks/typescript-web.md) — Strict standalone TS (`pnpm`/`vite`/`vitest`/`oxlint`/`oxfmt`/`knip`/`fast-check`) plus optional thin React or Svelte UI shells.
- **Architecture**
  - [Python Toolkit Design](docs/architecture/python-toolkit-design.md) — Deterministic CLI engine, `[tool.hypragent]` config surface, Stage 1 gate, and `.vscode/` sync.
  - [TypeScript & Web Toolkit Design](docs/architecture/web-toolkit-design.md) — Standalone pure TypeScript (`lib`/`cli`/`api`), optional React/Svelte web apps, full-stack Python + TypeScript topologies, 3-file TS config, and `.vscode/` sync.
