# Formal Verification

## Goal

Use lightweight, targeted formal methods to prove critical invariants that example-based tests rarely reach—turning verification into a deterministic feedback loop for coding agents while keeping every model small, honest, and synchronized with real code.

Coding agents made writing code cheap, shifting the real bottleneck from *authoring* code to *proving* it works. Historically, formal methods stayed niche because humans disliked fighting specification syntax and tool plumbing. With agents, the division of labor flips: **humans define the high-level promises and invariants, agents absorb the spec syntax and counterexample loop, and checkers/provers act as unforgiving gatekeepers.**

## The Agentic Failure Mode

Formal verification fails in two opposite ways:

1. **Never using it where it actually pays off:** Bugs that happen *between steps*—async interleavings, crashes mid-transition, lock/cancellation races, file-sync conflicts, and subtle serialization edge cases—slip past unit tests because mocks resolve instantly and hardcoded examples only test what the author thought to write.
2. **Over-modeling and letting models drift:** Writing giant, sprawling specs that duplicate whole applications, weakening invariants until the checker turns green, or changing production code while the model silently rots into fiction.

## What Good Looks Like

### Climb the ladder—let the question choose the lane

Keep verification targeted by choosing the lightest tier that actually proves the property you care about:

1. **Level 1 — Property-based testing (`hypothesis`, `fast-check`, `proptest`):**
   *Best for:* pure transforms, parsers, editors, serializers, reducers, and data invariants.
   Generates hundreds of adversarial inputs and event sequences directly against real production functions (Unicode separators, whitespace-padded IDs, reserved keys, nested boundaries, round-trip laws)—with zero model-drift overhead.
2. **Level 2 — Sequence model checking (`TLA+` / TLC, `Quint`, `everystate`):**
   *Best for:* concurrency, cancellation, locks, file-sync/state conflicts, and async lifecycle protocols (~150–350 line protocol specs).
   Exhaustively explores every reachable ordering of events—interleavings, retries, crashes, drain/shutdown races—to verify safety invariants and deadlock freedom before bugs reach production.
3. **Level 3 — Proof-backed code (`Bend`, `Lean`):**
   *Best for:* narrow, high-consequence cores where mathematical certainty across *all* inputs justifies the rigor.
   Pairs executable code directly with machine-checked mathematical proofs—such as **Bend** (`LAWS.bend` with sub-second proof checking built for tight agentic loops) and **Lean** (full deductive theorem proving for critical algorithms and protocols). If an agent's change breaks a stated law, the compiler rejects it deterministically before human review.

Do not hand-model a pure deterministic function in TLA+ when a property test can hammer the real function directly, and never use proof-backed code as ceremony over ordinary glue code.

### Keep models true to the code

- **Feed counterexamples back into the loop:** Treat checker/prover counterexamples as first-class deterministic signal for the agent—never as human-only reading material.
- **Real execution boundaries:** In async/concurrent models, each modeled step maps to a real suspension slice (`await`, lock acquire/release, subprocess/network boundary, direct task cancellation)—not idealized atomic blocks.
- **Replay counterexamples live:** When a model checker finds a violation, replay that exact trace against the real implementation using real processes/sockets and synchronization gates (`Event` barriers), never optimistic mocks. If a trace is impossible in reality, fix the model drift; if it reproduces, treat it as a real product bug.
- **Prove checks can fail (mutation discipline):** Whenever a model or property harness passes for the first time (or after a revision), inject a deliberate bug in an isolated temporary copy and confirm the check actually fails with the expected violation. A verification check that has never been seen to fail is untrusted.
- **Explicit bounds and omissions:** Every spec documents what it proves, the bounds it checked, and what it intentionally leaves out.

### Keep models up to date

- **Track coverage against source revisions:** Every verification artifact declares the exact source files it covers and the commit it was last reconciled against.
- **Detect drift automatically:** Whenever covered production files change, drift is flagged loudly until the model/harness is audited against the diff, reconciled from the code (never from the desired result), re-verified, and re-synced.
- **Never weaken an invariant to force a pass:** If a product promise genuinely changed, cite the explicit design change; otherwise fix the code.

## Anti-Patterns to Reject

- Modeling low-risk CRUD code or duplicating pure transforms in a separate spec language.
- "Write-once" models that aren't tied to covered files and quietly drift out of date.
- Trusting passing checks without verifying they catch a deliberate mutation.
- Dismissing model counterexamples without replaying them against real suspension points.
- Weakening invariants or narrowing input generators to make a red check turn green.

## References

- Warp, [*Formal verification for coding agents, explained*](https://youtu.be/V549brOY5ow) — Three-level ladder (`fast-check` → `TLA+`/`Quint`/`everystate` → `Bend`/`Lean`) and automated agent counterexample loops.
