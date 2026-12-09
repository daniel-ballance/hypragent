# Live Validation

## Goal

Verify that the real, built artifact actually works end-to-end in the real environment users run it in—because mocks, jsdom, and unit tests always leave a reality gap.

## The Agentic Failure Mode

Unit and integration tests can be 100% green while the real product is visibly broken: a TUI keybinding gets swallowed by `tmux`, a web layout overflows under a real iOS keyboard or Safari toolbar, a packaged binary fails on cold launch, or a desktop flow deadlocks under real input events. Agents naturally stop at mocked tests because live environments take extra setup—and even when they capture screenshots or logs, they sometimes declare victory without actually inspecting the evidence.

## What Good Looks Like

### Drive the real artifact in its real host

Match the live harness to the surface being built:

- **CLIs & background services:** Run the actual installed entrypoint and real subprocesses/sockets, testing cold start, signals, permissions, and shutdown behavior.
- **TUIs:** Run inside a real terminal multiplexer (`tmux` with isolated sockets and real attached PTY clients, plus real terminal emulator configs where keybinding/paste/resize fidelity matters), sending real terminal byte sequences rather than synthetic widget events alone.
- **Web apps:** Drive real browser engines (Playwright across Chromium and WebKit) for layout, console/network errors, accessibility, responsiveness, and rendering performance—and real **iOS Simulators** (or real devices) whenever mobile keyboards, safe areas, Safari dynamic chrome, rotation, or PWA behavior matter.
- **Desktop & cross-app GUI flows:** Use **Computer Use** / native OS automation drivers on isolated/headless displays or windows to click, type, resize, and inspect rendered frames without disturbing the user's primary desktop.

### Tiered fidelity and radical honesty

Not every run has every device or environment available. Organize live validation in explicit tiers:

- **Tier 1 (Highest fidelity):** Real target host/device/compositor (real iOS Simulator, real desktop/Wayland/Ghostty + Computer Use, real attached-client `tmux` with target config).
- **Tier 2 (Fast automated breadth):** Headless Playwright matrices, isolated local `tmux`, containerized browsers—great for deterministic smoke gates and wide sweeps.
- **Honest gap reporting:** Whenever a run uses a lower tier, explicitly record the **uncovered layers** (e.g., "local tmux only—did not verify terminal emulator key encoding" or "Playwright WebKit—did not verify real iOS keyboard/safe areas"). Never pretend a lower tier proved a higher-tier behavior.

### Separate smoke gates from adversarial QA

- **Deterministic live smoke gates:** Fast, repeatable, zero-LLM checks verifying the app boots, renders cleanly, has zero console/runtime errors, and meets basic layout/responsiveness budgets.
- **Adversarial exploratory QA:** Dedicated bug-hunting sessions that assume something *is* broken and attack real user workflows, edge viewports, resize storms, rapid input, interruptions, and recovery—strictly separated from fixing code or subjective design reviews.

### Evidence or it didn't happen

- Every live validation finding or pass rests on concrete artifacts: rendered screenshots, terminal captures, console/network logs, traces, or recordings.
- **Inspect every artifact:** Taking a screenshot without actually viewing it is not validation.
- **Clean, isolated hygiene:** Ephemeral live test runs use isolated sockets, temporary profiles, and run-owned ports/windows, and clean up after themselves—never killing unrelated user processes or mutating persistent user state.

## Anti-Patterns to Reject

- Treating mocked tests or simulated DOM environments as proof that a real UI/TUI works.
- Claiming "looks good" without inspecting actual captured screenshots or terminal output.
- Using destructive process cleanup (`pkill`/`killall`) or polluting the user's active `tmux`/browser/desktop session.
- Hiding skipped devices or fallback tiers instead of stating uncovered layers explicitly.
- Mixing subjective visual polish opinions with objective functional bug reports.
