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

Every commit message follows [Conventional Commits 1.0.0](https://www.conventionalcommits.org/) (`<type>[optional (scope)][optional !]: <description>`), with clear separation between **spec MUST rules** and **configurable project policy**:

- **Spec MUST rules (always enforced):** `<type>[(scope)][!]: <description>` header, blank line before body (Rule 6), git trailer footers separated from the body by a blank line (Rules 8–10; trailing footer-paragraph runs such as `BREAKING CHANGE:` followed by `Signed-off-by:` are accepted), uppercase `BREAKING CHANGE: <description>` or `BREAKING-CHANGE: <description>` (Rules 12 & 16; never `#` separator, never empty).
- **Project policy (configurable under `[tool.hypragent.commits]` or `package.json["hypragent"]["commits"]`):** Curated lowercase type list (including `revert` per the spec FAQ), lowercase scopes, no trailing period on the subject, line-length caps, bare uppercase `BREAKING CHANGE` detection, and flagging mid-body `BREAKING CHANGE:` lines placed before non-footer body paragraphs.
- **Git-accurate hook behavior:** Detect merges via `MERGE_HEAD` (never `"Merge "` text), respect `core.commentString`/`core.commentChar`, `>8` scissors, and `commit.cleanup` (`strip`, `scissors`, `whitespace`, `verbatim`, plus `GIT_EDITOR=:` non-interactive defaults), rewrite default `git revert` / `Reapply` / `revert.reference` messages via `prepare-commit-msg` into `revert: <subject>` + `Refs: <sha>`, and allow `fixup!`/`squash!`/`amend!` in the local hook while **rejecting** them in range/CI checks so autosquash commits never land.
- **One implementation, enforced in CI:** Hooks are thin wrappers around `hypragent commits check` (drift-checked via `hypragent hooks check`), because local hooks are only a convenience (`--no-verify` bypasses them). CI enforces commit ranges against the PR merge-base (never falling back to full history) and checks PR titles for squash-merge repos.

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
- **Derived, not hand-drifted:** `.vscode/` configuration stays mechanically synchronized with the project's declared stack via `hypragent vscode sync` and verified in CI via `hypragent vscode check`.

## Anti-Patterns to Reject

- Running slow live UI or benchmark passes before static checks and unit tests are green.
- Maintaining a sprawling `AGENTS.md` that repeats implementation details instead of invariants and commands.
- Leaving editor configuration tribal ("just install whatever extensions you like") so humans and agents format or type-check differently.
- Letting `.vscode/settings.json` hardcode machine-specific absolute paths instead of workspace-relative paths (`${workspaceFolder}`).
