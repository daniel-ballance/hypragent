# Performance

## Goal

Treat speed, memory efficiency, and startup latency as continuous engineering properties across **all** logic—application runtime, CLI startup, UI rendering, and the test suite itself—guided by measurement rather than guesswork.

## The Agentic Failure Mode

Agents optimize for correctness on a single small input, not operational speed:

- Eager top-level imports quietly drag heavyweight frameworks into CLI entrypoints and leaf utilities, turning a 40ms command into a 1.5s stall.
- Accidental $O(n^2)$ loops, synchronous blocking I/O inside async event loops, or repeated fixture rebuilds creep into both production paths and test suites.
- Slow tests quietly kill agentic iteration speed: a 4-minute test suite means agents run tests less often, lose momentum, and burn tokens waiting.
- Conversely, unmeasured "optimizations" add complexity that violates KISS without moving any real bottleneck.

## What Good Looks Like

### Performance applies everywhere—including tests

- **Fast CLI & cold startup:** Entrypoints and leaf modules stay light. Heavy dependencies (frameworks, SDKs, network stacks, UI toolkits, telemetry exporters) are loaded lazily—only on the code paths that actually need them.
- **Fast, lean test suites:** Test startup, fixture setup, and execution time are budgeted just like app paths. Tests should avoid redundant subprocess spawns, repeated expensive environment construction, unnecessary sleeps, and eager heavyweight imports when testing narrow units.
- **Scaling awareness:** Core storage, parsing, streaming, and rendering paths are checked across realistic sizes (e.g., 50 vs. 500 vs. 2,000 items) to catch accidental superlinear scaling early.

### Measure first, profile deep, optimize boringly

- **No blind optimization:** Never complicate readable code on a hunch. First measure *which stage* is slow (timings, spans, benchmarks), then drop down to a profiler (import-time profiles, CPU/sampling flamegraphs, event-loop lag samplers, memory/RSS snapshots, browser DevTools traces) to find *which exact line* is hot.
- **Prefer structural wins over micro-cleverness:** The best optimizations are usually boring: lazy loading, avoiding redundant work/allocations, moving blocking I/O off the event loop, batching, or deleting unnecessary layers.
- **Zero-cost when disabled:** Diagnostic and telemetry instrumentation must have negligible overhead when turned off—no idle wakeups, no forced background samplers, no hot-path allocations when unconfigured.

### Repeatable regression budgets

- **Deterministic import/startup budgets first:** Assert which heavy modules are *absent* from `sys.modules` after importing leaf modules or running `--help`. Membership tests never flake on busy CI runners, unlike wall-clock timing thresholds alone.
- **Offline, deterministic benchmarks:** Critical non-network paths (cold startup, import hygiene, serialization/persistence scaling, streaming/rendering throughput, bundle size) have repeatable offline checks that can be compared before and after a change.
- **Noise-resistant gating:** Timing thresholds require *both* a meaningful relative slowdown and a meaningful absolute delta so normal machine jitter doesn't trigger false alarms, while hard invariants (forbidden eager imports, bundle size ceilings) fail unconditionally.

## Anti-Patterns to Reject

- Importing heavy runtime/UI/SDK stacks at module top level in CLI or leaf utility modules.
- Optimizing hot paths by guessing instead of profiling.
- Leaving synchronous CPU or disk work blocking an async event loop.
- Ignoring test-suite slowdown until developers and agents stop running tests locally.
- Micro-optimizing cold paths at the expense of readability and maintainability.
