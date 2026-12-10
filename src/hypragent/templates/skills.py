"""Bundled portable agent skills (`SKILL.md`) shipped as pure-Python templates."""

from __future__ import annotations

from dataclasses import dataclass

MANAGED_SKILL_MARKER = (
    "<!-- Managed by hypragent (hypragent skills sync). Do not hand-edit. -->"
)


@dataclass(frozen=True)
class BundledSkill:
    """One bundled skill: directory slug, frontmatter name/summary, and body."""

    slug: str
    name: str
    summary: str
    content: str


_LIVE_QA = """\
# Adversarial Live QA

Assume something is broken and prove it against the real, built artifact. Mocks,
simulated DOMs, and green unit tests are not evidence.

## Start from the deterministic smoke gate

- Run `hypragent live` first. A red smoke gate is the first bug; do not explore
  past it.
- Read `report.json` and every log under the live artifacts directory (default
  `.hypragent/live`) before going further.

## Drive the real artifact in its real host

- **CLIs and services:** run the installed entrypoint with real subprocesses and
  sockets; cover cold start, signals, permissions, and shutdown.
- **TUIs:** use an isolated `tmux` server on a run-owned socket
  (`tmux -L <run-id>`) with a real attached PTY client, and send real key byte
  sequences. Never touch the user's default `tmux` server.
- **Web apps:** drive Playwright across Chromium and WebKit for layout, console
  and network errors, accessibility, and responsiveness. Use an iOS Simulator
  whenever keyboards, safe areas, Safari dynamic chrome, rotation, or PWA
  behavior matter.
- **Desktop and cross-app flows:** use Computer Use or native OS automation on
  an isolated or headless display, never the user's primary desktop.

## Attack, do not confirm

- Target real user workflows, edge viewports, resize storms, rapid input, paste,
  interruption, and recovery.
- Cover cold start and restart, not only a warm session.

## Evidence or it did not happen

- Capture a concrete artifact for every claim: screenshot, terminal capture,
  console or network log, trace, or recording.
- Open and inspect every captured artifact. An uninspected screenshot proves
  nothing.

## Stay isolated and clean up

- Use run-owned ephemeral ports, temporary profiles, and isolated sockets.
- Stop only the processes this run started, by PID or process group. Never
  `pkill` or `killall`.
- Leave no persistent user state mutated.

## Report honestly

- State the tier: Tier 1 (real device, compositor, or terminal emulator) or
  Tier 2 (headless or isolated automation).
- List every uncovered layer, for example "Playwright WebKit only; real iOS
  keyboard and safe areas not verified". A lower tier never proves a higher-tier
  behavior.
- File objective bug reports: reproduction steps, expected, actual, and the
  evidence path. Keep subjective polish opinions in a separate list.
- Do not fix code during a QA session. Report first; fixes are separate work.
"""

_FORMAL_VERIFY = """\
# Targeted Formal Verification

Prove the invariants that example tests rarely reach, using the lightest tool
that answers the question. Keep every model small, honest, and reconciled with
real code.

## Choose the lightest lane

1. **Property tests (`hypothesis`, `fast-check`):** pure transforms, parsers,
   serializers, reducers, and data invariants. Hammer the real production
   function; there is no model to drift.
2. **Sequence model checking (`TLA+`, `Quint`, `everystate`):** concurrency,
   cancellation, locks, sync conflicts, and async lifecycles. Keep protocol
   specs to roughly 150-350 lines.
3. **Proof-backed code (`Bend`, `Lean`):** narrow, high-consequence cores where
   certainty across all inputs justifies the rigor.

Never model a pure function in `TLA+` when a property test can hit it directly,
and never add proofs as ceremony over glue code.

## Model real execution

- Map each modeled step to a real suspension point: `await`, lock acquire or
  release, subprocess or network boundary, task cancellation. No idealized
  atomic blocks.
- Document what the spec proves, the bounds it checked, and what it
  intentionally omits.

## Run the counterexample loop

- Treat every counterexample as deterministic signal, not reading material.
- Replay the exact trace against the real implementation with real processes or
  sockets and `Event` barriers, never optimistic mocks.
- If the trace is impossible in reality, fix the model. If it reproduces, it is
  a product bug: fix the code.

## Prove the check can bite

- Run `hypragent verify --check-bite` (or inject a deliberate bug in an isolated
  temporary copy) after the first pass and after every revision to confirm the
  check fails with the expected violation.
- A check that has never been seen to fail is untrusted.

## Keep models in sync

- Every artifact declares `Covers:` (the source files it models) and
  `Synced-To:` (the commit it was last reconciled against), and is listed under
  `[tool.hypragent.verify]` or placed in `specs/`, `formal/`, or `models/`.
- Run `hypragent verify` to catch drift automatically. When covered files
  change, audit the diff, reconcile the model from the real code (never from the
  desired result), re-verify, then run `hypragent verify --mark-synced`.
- Never weaken an invariant or narrow a generator to turn a red check green. If
  the product promise changed, cite the design change; otherwise fix the code.
"""

_PERF_PROFILE = """\
# Measure-First Performance Profiling

Never optimize on a hunch. Measure which stage is slow, profile which line is
hot, then make the boring structural fix.

## Measure

- Run `hypragent perf` for deterministic import budgets, offline benchmarks, and
  baseline diffs.
- Reproduce the slowdown with a repeatable offline command before changing code.
- Record the before number. No baseline, no optimization.

## Profile

- **Startup and imports:** run `python -X importtime -c "import <module>"`, then
  assert heavy modules are absent from `sys.modules` after a leaf import or
  `--help`.
- **CPU:** use a sampling or deterministic profiler (`py-spy`, `cProfile`,
  `node --cpu-prof`, browser DevTools) to find the hot line, not the suspected
  one.
- **Async:** sample event-loop lag and look for blocking I/O or CPU work on the
  loop.
- **Memory:** compare RSS and allocation snapshots before and after the slow
  path.

## Check scaling

- Run core storage, parsing, streaming, and rendering paths at 50, 500, and
  2,000 items.
- Time that grows faster than the input is an accidental superlinear loop; fix
  it before tuning constants.

## Optimize boringly

- Prefer structural wins: lazy imports, removing redundant work and allocations,
  batching, moving blocking I/O off the event loop, and deleting layers.
- Keep diagnostics zero-cost when disabled.
- Tests count too: budget test startup, fixtures, and subprocess spawns like app
  paths, and never sleep.

## Lock it in

- Re-measure with the same command and report before and after.
- Guard the win with a deterministic budget. Forbidden eager imports and bundle
  ceilings fail unconditionally; timing gates need both a relative and an
  absolute regression.
- Revert any optimization that does not move the measured bottleneck.
"""

BUNDLED_SKILLS: dict[str, BundledSkill] = {
    skill.slug: skill
    for skill in (
        BundledSkill(
            slug="live-qa",
            name="hypragent-live-qa",
            summary=(
                "Adversarial exploratory live QA against the real built artifact "
                "(tmux, Playwright, iOS Simulator, Computer Use). Use after the "
                "deterministic smoke gate passes or when hunting bugs that mocked "
                "tests cannot see."
            ),
            content=_LIVE_QA,
        ),
        BundledSkill(
            slug="formal-verify",
            name="hypragent-formal-verify",
            summary=(
                "Targeted formal verification with property tests, model checking, "
                "or proofs. Use for concurrency, cancellation, sync, parser, and "
                "serializer invariants, or when a verification artifact drifted "
                "from the code it covers."
            ),
            content=_FORMAL_VERIFY,
        ),
        BundledSkill(
            slug="perf-profile",
            name="hypragent-perf-profile",
            summary=(
                "Measure-first performance profiling for startup, imports, CPU, "
                "and scaling. Use when something is slow, a perf budget regressed, "
                "or before attempting any optimization."
            ),
            content=_PERF_PROFILE,
        ),
    )
}


def render_skill_markdown(slug: str) -> str:
    """Render the full managed `SKILL.md` (frontmatter, marker, body) for `slug`."""
    skill = BUNDLED_SKILLS.get(slug)
    if skill is None:
        available = ", ".join(sorted(BUNDLED_SKILLS))
        raise ValueError(f"Unknown bundled skill: {slug!r} (available: {available}).")
    return (
        "---\n"
        f"name: {skill.name}\n"
        f"description: {skill.summary}\n"
        "---\n\n"
        f"{MANAGED_SKILL_MARKER}\n\n"
        f"{skill.content}"
    )
