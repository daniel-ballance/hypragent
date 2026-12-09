# Delivery Loop, `AGENTS.md` & Editor Parity

## Goal

Compose every practice into one predictable, ordered verification loop—and ensure the human's editor, the agent's CLI, and CI all enforce the exact same rules with zero drift.

## The Agentic Failure Mode

Even when individual practices exist, teams lose leverage in three ways:

1. **Running expensive checks out of order:** Spending 10 minutes on browser QA or benchmarks while basic linting, typing, or dependency shims are still broken.
2. **Bloated, stale `AGENTS.md` files:** Turning repo instructions into a 1,500-line wiki that duplicates code, contradicts reality, and wastes context window on every turn.
3. **Human IDE ↔ Agent CLI mismatch:** The agent formats with `ruff` and checks types with `ty`, while the human's editor saves with Black/Pylance or ignores `rumdl`, causing endless formatting diffs and inconsistent diagnostics.

## What Good Looks Like

### The 5-stage ordered pipeline

Run quality and polish checks in strict order so fast, foundational issues settle before spending time on heavier verification:

```text
Stage 0: Deps, Vulns & Shims
   ↓
Stage 1: Hygiene, Strict Static & Code Tests
   ↓
Stage 2: Formal Verification
   ↓
Stage 3: Live Validation
   ↓
Stage 4: Performance
```

- **Stage 0 — Dependencies, Vulnerabilities & Shims:** Audit latest compatible GA versions, security advisories, and active `SHIM(...)` retirement triggers first. Upgrade or retire shims cleanly before validating downstream layers.
- **Stage 1 — Hygiene, Strict Static & Code Tests:** Fast (~seconds), zero-LLM deterministic gate: formatting, strict linting (`ruff`, `oxlint`, `rumdl`, `clippy`), strict typing (`ty`, `tsc`/`svelte-check`), dead code (`knip`, Python dead-code check), architecture/ratchet rules, unit tests, and builds. **Never advance while Stage 1 is red.**
- **Stage 2 — Formal Verification:** Check model-to-source sync drift first, then run model checkers (`TLA+`/`Quint`/`everystate`), property-based suites (`hypothesis`, `fast-check`, `proptest`), and any proof-backed laws (`Bend`, `Lean`).
- **Stage 3 — Live Validation:** Run deterministic live smoke checks (real CLI/server, `tmux`, Playwright) followed by tiered adversarial QA (iOS Simulators, Computer Use) with honest uncovered-layer reporting and inspected evidence.
- **Stage 4 — Performance:** Run offline regression benchmarks (startup, importtime, scaling, test speed, bundle size) and profile any flagged hotspots before shipping.

During ordinary feature work, Stages 1–2 run continuously in the inner loop; the full 0 → 4 pass serves as a pre-release / polish gate.

### Conventional Commits

Every commit message follows [Conventional Commits](https://www.conventionalcommits.org/) (`<type>[optional (scope)][optional !]: <description>`):

- Allowed types: `feat`, `fix`, `refactor`, `docs`, `test`, `perf`, `chore`, `ci`, `build`, `style`.
- Keep the subject concise, imperative, and focused on *why* or *what changed*—one logical change per commit.
- Machine-readable commit history gives both humans and coding agents fast, unambiguous signal when scanning `git log`, diagnosing regressions, or generating releases.
- **Deterministic enforcement without bloat:** Track a lightweight POSIX `.githooks/commit-msg` hook activated via `make hooks` (`git config core.hooksPath .githooks`), and pair it with a `make check-commits` target so both local commits and CI enforce the format with zero external hook frameworks.

### Lean, high-signal `AGENTS.md`

Every repository maintains a short, sharp `AGENTS.md` (prefer reading real code over duplicating prose):

- **Orientation map:** Package boundaries and where major subsystems live.
- **Hard invariants:** Non-obvious architectural constraints, banned libraries, lazy-import leaf modules, and shim rules.
- **Exact verification commands:** The one-line commands for hygiene, tests, shims, verification, and builds.
- **Delivery loop:** How changes are verified and shipped cleanly.

### Editor parity (`.vscode/`)

Human editors and coding agents must live in the exact same reality:

- **Checked-in workspace config:** Every repository ships a complementary `.vscode/settings.json` and `.vscode/extensions.json` aligned to the repo's exact toolchain configs (`pyproject.toml`, `tsconfig.json`, `Cargo.toml`).
- **One formatter, one linter, one type checker per language:** Explicitly bind the project's blessed extensions (`charliermarsh.ruff`, `astral-sh.ty`, `rvben.rumdl`, `oxc.oxc-vscode`, `rust-lang.rust-analyzer`, `svelte.svelte-vscode`) and disable competing defaults (for example, setting `"python.languageServer": "None"` when `ty` is active so Pylance never fights `ty`).
- **Same feedback on save as in CI:** Format-on-save, auto-fix-on-save, line endings (`\n`), final newline, and test discovery match the CLI/CI gates—eliminating whitespace/formatting ping-pong between human saves and agent commits.
- **Derived, not hand-drifted:** As `hypragent` grows into tooling, `.vscode/` configuration should stay mechanically synchronized with the project's declared stack.

## Anti-Patterns to Reject

- Running slow live UI or benchmark passes before static checks and unit tests are green.
- Maintaining a sprawling `AGENTS.md` that repeats implementation details instead of invariants and commands.
- Leaving editor configuration tribal ("just install whatever extensions you like") so humans and agents format or type-check differently.
- Letting `.vscode/settings.json` hardcode machine-specific absolute paths instead of workspace-relative paths (`${workspaceFolder}`).
