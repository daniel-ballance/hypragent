# hypragent

Hypragent gives people and coding agents a shared way to check a change. It
supports Python, Rust extensions via PyO3 and Maturin, and TypeScript with
optional React or Svelte.

The two Python projects have separate lockfiles and environments.
The root project provides the CLI. The [evaluation harness](evals/README.md)
in `evals/` compares coding workflows using independent acceptance tests.
See the [pilot report](evals/reports/pilot/README.md) for results and limitations.

## Start a project

Install the CLI with uv. Pick one starter and run checks from its project root.

```bash
uv tool install git+https://github.com/daniel-ballance/hypragent.git
hypragent init my-lib
hypragent init my-cli --profile cli --ci
hypragent init my-native --with rust-pyo3
hypragent init my-ts-lib --stack typescript
hypragent init my-app --profile api --with typescript --web-framework svelte
```

To work on hypragent itself, use `uv run hypragent` in this checkout.
Refresh a standalone local installation with
`uv tool install --reinstall-package hypragent .`.
Run `make gate-full` for the CLI and `make check-evals` for the harness.
On Linux, `make check-evals-full` also prepares this checkout and runs the
sandbox tests. These commands do not start model sessions.

## Adopt it in an existing project

1. Run `hypragent init . --dry-run` and review the proposed changes.
2. Run `hypragent init . --no-verify` to apply setup in a separate step.
   Review the diff and managed Git hooks. A failed verification leaves setup
   changes in place. Fix the reported issue and resume with `hypragent gate --sync`.
3. If existing size or complexity violations need time to fix, run
   `hypragent hygiene --baseline` once. Review and commit the resulting
   `.hypragent/ratchet.json`. Run `hypragent hygiene --update-ratchet` after
   cleanup to tighten limits. Review old method entries when upgrading, since
   method keys now include the class, as in `src/app.py:Order.save`.

Configure checks in `pyproject.toml` under `[tool.hypragent]` or in the
`hypragent` object in `package.json`. Use `hypragent schema` for accepted keys.

## Check a change

Start with an example of the behavior the user needs. For a bug, reproduce it
before the fix. Run that example again after the change.

- During edits, run the relevant test and a focused check such as
  `hypragent hygiene`. Use `hypragent gate` for Stage 1 integration.
- Before handoff, run `hypragent gate --full`. Add `--no-fail-fast` to collect
  all failures or `--json` for step status, diagnostics, timings and evidence.
  A skipped step explains why it did no work. A run with no checks fails.
- Report the example that passed and any untested part of the request.
  Use `hypragent live --json` to inspect smoke targets, uncovered layers and logs.

| Stage | What the gate checks |
| --- | --- |
| 0 | Offline lock coverage for declared dependencies and tagged shims. Run `hypragent deps` separately for registry freshness. |
| 1 | Repository rules, formatting, types, tests and builds for the selected stacks. PyO3 includes `cargo test`. Python test call times come from the same pytest run when a limit is set. |
| 2 | Spec drift and configured checker commands. A spec without a command supplies drift information only. |
| 3 | Configured live scenarios such as invoking the installed CLI. |
| 4 | Configured import, bundle and benchmark budgets. |

### Check the actual CLI output

Add live targets to `pyproject.toml` and run `hypragent live --json`. For
instance, these checks exercise narrow terminals and a rejected request.

```toml
[[tool.hypragent.live.targets]]
name = "version-narrow"
kind = "cli"
command = ["uv", "run", "relay", "version"]
env = { COLUMNS = "9", FORCE_COLOR = "1" }
expect_stdout_exact = "relay 0.1.0\n"

[[tool.hypragent.live.targets]]
name = "reject-bad-input"
kind = "cli"
command = ["uv", "run", "relay", "--invalid"]
expect_exit_code = 2
expect_stdout_exact = ""
expect_stderr = "--invalid"
forbid_stderr = ["Traceback"]
```

- Commands default to exit code zero. Timeouts, signals and startup failures
  always fail. Environment overrides apply to one target and use string values.
- `expect_stdout` and `expect_stderr` look for substrings. The `_exact` fields
  compare UTF-8 bytes, including tabs, color escapes and trailing newlines.
  Choose one mode per stream. Use `forbid_stdout` or `forbid_stderr` to reject
  any listed string. Keep secrets out of checked-in targets and command logs.
- API and web targets use `expect_status` and apply stdout rules to the response
  body. An exact or forbidden-string check fails if the body exceeds 1,000,000
  bytes. Exit and stderr checks apply to commands and CLIs.

### Review exceptions

- Function size and nesting limits apply to Python. Test source reads and
  sleep calls belong to `hypragent tests`. Document exceptions on the same
  or preceding line with `ALLOW_SOURCE_READ: reason` or `ALLOW_SLEEP: reason`.
- `hypragent verify --mark-synced` runs configured checkers before stamping
  clean, committed source. For a mutation check, `verify --check-bite` requires
  the checker to pass on a clean copy and exit 1 on the mutation.

### Dependency workarounds

A shim is temporary code that compensates for a dependency bug or missing
behavior. Prefer the dependency's public API. If a workaround is necessary,
isolate it under `_shims/` and add a regression test that shows why it exists.
Use the locked distribution name, which can differ from its import name.

```python
# src/app/_shims/example.py
import example

# SHIM(example): Preserve duplicate headers dropped by the upstream parser.
# Remove when: example >= 2.10
example.parse_headers = preserve_duplicates
```

- `hypragent shims --json` lists workarounds and justified exceptions.
  Use a real comment, with `Remove when:` on the same line or within the next
  three lines. Empty reasons and placeholders such as `never` and `TBD` fail.
- Stage 1 checks Python attribute writes and deletes on imported objects,
  including simple aliases and `setattr` calls. It also checks direct
  `object.__setattr__` and `object.__delattr__` calls on local objects.
  Put the shim tag on the write or within four lines above it. For deliberate
  non-shim mutations, explain why with a comment such as
  `# ESCAPE(initialize frozen instance):` on the same or preceding line.
- `hypragent deps --offline --strict` and the full gate require review when
  the lock reaches a numeric `package >= version` threshold. Reproduce the
  original failure without the patch. Remove it if the test passes, or
  document what still fails and update the condition. Review uses the pnpm
  root resolution where available, otherwise all locked versions must qualify.
  Prose conditions and prereleases need manual review.
- TypeScript uses `//` or `/* */` tags. Mutation detection is Python-only and
  cannot infer every runtime patch or the truth of a justification. Tests
  are excluded. Configure `quarantine_dirs`, `require_remove_when`,
  `require_tag_on_import_patch` and `require_tag_on_setattr` under
  `[tool.hypragent.shims]` or the equivalent `package.json` section.

### CI

New workflows created with `init --ci` run the full gate and check the PR diff.
They pin hypragent to its installed Git revision or local checkout HEAD,
with a published fallback for builds without Git metadata. Check that the
pin is published and includes your changes. Existing workflows need a manual
update. Review changes to caps, skipped checks and baselines in the PR.
