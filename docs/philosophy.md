# Philosophy

Simplicity, understandability, and maintainability beat cleverness every time.

In agentic development, readability is not just a kindness to future humans—it is an operational constraint. Code that is flat, obvious, and predictable fits inside both human and model working memory. Clever abstractions, deep indirection, and sprawling files degrade agent accuracy faster than almost anything else.

## Core Tenets

### Boring code wins

Prefer plain data structures, explicit control flow, direct function calls, and standard idioms over metaprogramming, magic registries, or framework tricks. If a competent engineer (or an agent reading the file cold) cannot tell what a module does in a single pass, it is too clever.

### KISS — Keep It Simple, Stupid

Solve the actual problem with the minimum number of moving parts. Favor shallow nesting, early returns, and small functions with one clear job. Complexity must pay rent; if a simpler design covers 99% of reality without edge-case gymnastics, take it.

### YAGNI — You Aren't Gonna Need It

Do not build speculative plugin systems, configuration flags, fallback branches, or compatibility layers for hypothetical future requirements. Build for the concrete case in front of you, and keep the code clean enough that changing it later is cheap.

### DRY — Don't Repeat Yourself (with restraint)

Unify **sources of truth** (wire protocols, config schemas, business invariants, validation rules) so a change never has to be remembered in two places. Do *not* over-abstract two superficially similar blocks of code into a twisted shared helper—a small amount of obvious duplication is far healthier than the wrong abstraction.

### Add by subtracting

Deleting code is a first-class feature. Removing an unused option, retiring a shim, collapsing a redundant layer, or deleting three noisy tests makes the whole system faster, safer, and easier to reason about. Every major feature pass should ask: *what can we remove now?*

### Deterministic signal over human guesswork

A huge part of agentic engineering is **giving agents fast, strict, deterministic signal**.

- Prefer strict configurations—strict static typing, strict linting with warnings treated as errors, strict boundary schemas, explicit import/architecture guards, deterministic tests, and machine-checked proofs where warranted.
- Push every mechanical invariant down into the fastest check that catches real errors without noisy false positives. When a type checker, linter, hygiene gate, or proof checker rejects a mistake in milliseconds, the agent fixes it immediately before a human ever spends attention on it.
- Strictness is only valuable when it generates *signal*; disable or refine rules that create ceremony without catching bugs.

### Cozy, ergonomic defaults (the Rule of Two)

Any time you solve the same kind of problem more than twice (CLI parsing, HTTP client, APIs, database models, config loading, data validation, testing, packaging), pick **one** go-to tool—either from the standard library or a blessed external library—and standardize on it.

- Prioritize ecosystems and frameworks that optimize for **ease of use, coziness, and great type ergonomics**: clean APIs, minimal boilerplate, sensible defaults, and clear diagnostics help both humans and agents produce boring, correct code on the first try.
- Eliminates decision churn across sessions and repositories and stops agents from pulling in four overlapping libraries for the same job.
- Concentrates learning, security auditing, performance tuning, and shim curation onto a small, well-understood surface.

Exceptions require a concrete, documented reason—never accidental drift.

## What Agentic Workflows Amplify

Left unchecked, coding agents reliably exhibit a few failure modes:

| Default agent impulse | Counter-principle |
|---|---|
| Append to the nearest large file | Anti-monolith boundaries & extraction |
| Add a speculative wrapper or config knob | YAGNI & boring code |
| Work around a library quirk inline | Isolated, tagged, retireable shims |
| Write dozens of mock-heavy tests to "prove" a change | Behavioral, high-signal testing |
| Mock out the hard boundary instead of running it | Live validation against the real artifact |
| Leave old paths "for backwards compatibility" | Dead code removal & add by subtracting |
| Optimize by guessing (or ignore slowness entirely) | Measure-first performance budgets |

Every practice in `docs/practices/` exists to turn these impulses into explicit, checkable standards.
