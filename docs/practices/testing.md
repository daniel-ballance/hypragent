# Testing

## Goal

Ensure every test earns its keep by producing reliable, high-value signal about real behavior—while actively rejecting test bloat, brittle coupling, and flakiness.

## The Agentic Failure Mode

When told to "add tests," agents tend to optimize for test count and coverage percentages rather than signal. This produces:

- **Tautological mock tests** that mock out the system under test and merely assert that the mocks were called in the exact order written today.
- **Source-scraping tests** that read source files as text (`read_text`, `?raw`, `inspect.getsource`) and assert that specific strings or variable names exist.
- **Flaky timing tests** that rely on `sleep()` calls, wall-clock time, unseeded randomness, or shared global state.
- **Bloated, slow suites** where redundant tests pile up across refactors and nobody ever deletes obsolete tests, slowing down every future agent loop.

Tests like these actively *harm* velocity: they break on safe refactors, pass on real bugs, burn context and CI time, and erode trust when they flake.

## What Good Looks Like

### Behavioral signal over coverage theater

- **Test observable behavior through public contracts:** Assert on outputs, state transitions, persisted artifacts, wire events, and error boundaries—not internal implementation choreography.
- **Every test must be able to fail for a real reason:** If breaking the real production behavior wouldn't break the test (or if a harmless internal refactor *would* break it), the test is negative value.
- **Use fakes/stubs at true I/O boundaries only:** Prefer real collaborators, temporary directories, loopback servers, and real serialization over mocks that hollow out the behavior being tested.
- **Right-size the test layer:** Put pure logic in fast unit/property tests, boundary glue in focused integration tests, and end-to-end UX/wiring in live validation—without duplicating the same assertion at all three layers.

### Antimicrobial to flakiness

- **Zero sleep-based synchronization:** Synchronize async or concurrent tests with explicit events, gates, barriers, or bounded condition waits—never arbitrary `sleep()` delays.
- **Hermetic and order-independent:** Tests must not depend on execution order, working directory state, host environment variables, wall-clock time, unseeded randomness, or live external networks.
- **Flakes are treated as P0 defects:** A test that fails intermittently is either exposing a real concurrency/isolation bug or is broken itself. Never paper over a flake with blind retries; diagnose it, fix it, or quarantine/delete it.

### Antimicrobial to bloat

- **Delete redundant and obsolete tests:** When a feature changes or a stronger property/integration test subsumes five narrow example tests, delete the weaker tests.
- **No cross-test coupling:** Test files stay isolated from one another; shared setup belongs in deliberate test fixtures/helpers, not imports from sibling `test_*` modules.
- **Fast by default:** The core test suite must stay fast enough to run constantly during development. Slow tests belong in explicit tiers or get optimized (see [Performance](performance.md)).
- **Verify tests actually bite:** On high-stakes behavior, periodically prove a test catches a broken mutation (manually or via scoped mutation testing on changed code) rather than trusting green checkmarks blindly.

## Anti-Patterns to Reject

- Reading `src/` text or inspecting function source code inside tests.
- Asserting exact prompt prose, log formatting, or private helper call counts unless that exact contract is user-facing.
- Mocking the very thing the test claims to verify.
- Writing "change-detector" tests that duplicate the implementation line-for-line in assertions.
- Leaving flaky tests in the main gate with "just re-run CI."
