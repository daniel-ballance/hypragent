# Architecture & Hygiene

## Goal

Keep codebases modular, legible, and free of rot so both humans and agents can reason about a change locally without loading the entire repository into context.

## The Agentic Failure Mode

Monoliths rarely appear overnight; they accumulate one "small" edit at a time. When an agent fixes a bug or adds a feature, the path of least resistance is to add another method to an existing facade, reach into another module's private helper (`_foo`), or leave the old implementation around "just in case." Over a few dozen iterations, files bloat past 1,500 lines, packages leak across architectural boundaries, and half the helpers have no live callers.

## What Good Looks Like

### Strict static configurations (deterministic signal)

- **Strict typing & strict linting by default:** Enable strict static type checking, high-signal lint rules (unused code, bugbear/correctness, import discipline, simplification), banned-API enforcement for the golden stack, and treat warnings as errors.
- **Keep docs and agent instructions clean too:** Lint and format Markdown (`README.md`, `AGENTS.md`, `SKILL.md`, `docs/`)—including fenced code blocks—so prose and examples don't quietly rot.
- **Keep signal crisp:** Every enabled rule should correspond to a real bug class, clarity hazard, or boundary violation—not stylistic bikeshedding—so agents trust every diagnostic and fix it immediately rather than ignoring warnings.

### Anti-monolith boundaries

- **Small, cohesive files and functions:** Modules, components, and functions stay within explicit size and nesting ceilings. When a facade grows, extract focused collaborators rather than piling on methods—this applies equally during feature work *and* bugfix/review passes.
- **Explicit package boundaries:** Core domain logic stays decoupled from UI frameworks, transports, and optional integrations. Boundary rules are stated explicitly so accidental cross-layer imports are caught immediately.
- **Single source of truth for shared contracts:** Wire formats, protocol constants, and configuration schemas live in one canonical place (or are verified to stay in lockstep across language boundaries such as Python ↔ TypeScript or Python ↔ Rust).

### Respect encapsulation

- Cross-module imports target public interfaces, not private (`_...`) symbols.
- If a private helper is genuinely needed by two modules, promote it to a deliberate, named internal/shared module rather than quietly reaching across module boundaries.
- Configuration and environment variables flow through a centralized settings boundary instead of scattered raw `os.getenv` lookups.

### Downward-only debt ratchets

Real repositories inherit legacy debt. The right response is neither ignoring the standard nor stopping all work for a giant rewrite:

- New code must meet the strict ceilings from day one.
- Existing violations—size caps, private imports, or per-file type-checker overrides (e.g., `[[tool.ty.overrides]]`)—are recorded in an explicit baseline whose ceilings may **only move downward**.
- Whenever a refactor shrinks an exception, the ratchet tightens behind it so debt can never creep back.

### Dead code identification & "add by subtracting"

- Unused functions, classes, exports, dependencies, CSS/TUI selectors, config flags, and stale feature branches are actively hunted and deleted—not commented out or left behind "in case we need it."
- Version control is the archive; the working tree should contain only live, intentional code.
- Periodic subtraction passes treat net negative lines of code (with equal or stronger behavior) as a win.

## Anti-Patterns to Reject

- **God facades:** A central runtime, store, or app shell accumulating every feature's state and handlers.
- **Compatibility ghosts:** Keeping deprecated internal helpers or unused branches alive when no caller requires them.
- **Boundary creep:** Importing heavy optional dependencies or UI frameworks inside core or leaf modules.
- **Permanent exceptions:** Allowing a debt baseline to grow upward or silently exempting whole directories.
