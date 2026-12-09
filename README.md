# hypragent

A practical engineering doctrine and deterministic CLI toolkit for high-signal **agentic software development**.

## Thesis

Coding agents amplify whatever structure is already in a repository—and their reliability scales directly with the **deterministic signal** you give them.

Without clear boundaries and strict feedback loops, agents are entropy multipliers: they append to god-files, invent duplicate libraries, hack around upstream bugs inline, write bloated mock tests to declare victory, and leave dead code behind. With strict static checks, cozy standardized toolsets, isolated shims, high-signal tests, targeted proofs, and live validation, agents get fast, unambiguous signal—and become force multipliers.

## Quickstart

Install or run directly with `uv`:

```bash
# Bootstrap a Python project (lib, cli, or api)
uv run hypragent init my-lib
uv run hypragent init my-cli --profile cli
uv run hypragent init my-api --profile api

# Bootstrap a standalone TypeScript project (pure TS, or add React / Svelte)
uv run hypragent init my-ts-lib --stack typescript
uv run hypragent init my-ts-cli --stack typescript --profile cli
uv run hypragent init my-ts-api --stack typescript --profile api
uv run hypragent init my-web --stack typescript --web-framework svelte

# Bootstrap a full-stack Python API + companion TypeScript package (web/)
uv run hypragent init my-app --profile api --with typescript --web-framework svelte

# Adopt an existing Python or TypeScript repo (auto-detects manifest, safe --dry-run)
uv run hypragent init . --dry-run
```

Implemented commands: `init`, `vscode (sync|check)`, `hooks (sync|check)`, `commits (check|prepare)`, `hygiene`, `shims`, `deps`, `gate`, and `version`. All check commands support `--json`.

## Scope

Language-agnostic principles come first, paired with language-specific golden stacks (**Python**, **Rust via PyO3 + Maturin**, and **TypeScript** with optional **React** or **Svelte**), plus workspace-level editor parity (`.vscode/`) so your IDE runs the exact same checks as your agents and CI.

## Map

- **Doctrine**
  - [Philosophy](docs/philosophy.md) — Boring code, deterministic signal, KISS/DRY/YAGNI, "add by subtracting", and cozy defaults (the Rule of Two).
- **Practices**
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
