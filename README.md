# hypragent

Hypragent is an engineering methodology and CLI for people building
software with coding agents. The goal is to make it easier to change a
codebase repeatedly and still know which promises it keeps.

Coding agents pick up the patterns they find. If the last dependency fix
lives inline and the nearest test mocks the failing call, the next change
has a ready-made example of how to repeat both mistakes. Hypragent supplies
opinionated starters, checks the boundaries you choose and runs examples
against the software people use.

**Start with a behavior.** A version command can exit successfully and
still break a script by wrapping the output. The [delivery guide](docs/practices/delivery-loop.md)
walks through reproducing that bug, challenging a partial fix and reporting
what the check actually established.

## Engineering practices

The [design philosophy](docs/philosophy.md) explains why the defaults exist.
Use the guides when you have a decision to make.

| Decision | Guide |
| --- | --- |
| Where should this change live? | [Architecture and hygiene](docs/practices/architecture-and-hygiene.md) |
| Can we retire a workaround? | [Dependencies and shims](docs/practices/dependencies-and-shims.md) |
| Could a plausible wrong answer pass? | [Testing](docs/practices/testing.md) |
| Does this need a property test, a model or a proof? | [Formal verification](docs/practices/formal-verification.md) |
| Which part of the real system did we exercise? | [Live validation](docs/practices/live-validation.md) |
| Is the slowdown real and where did it come from? | [Performance](docs/practices/performance.md) |
| What evidence should accompany the change? | [Delivery and CI](docs/practices/delivery-loop.md) |

## Start a project

Install the CLI with uv. Pick one starter and run checks from its project
root. Starters cover Python, Rust extensions via PyO3 and Maturin, and
TypeScript with optional React or Svelte.

```bash
uv tool install git+https://github.com/daniel-ballance/hypragent.git
hypragent init my-lib
hypragent init my-cli --profile cli --ci
hypragent init my-native --with rust-pyo3
hypragent init my-ts-lib --stack typescript
hypragent init my-app --profile api --with typescript --web-framework svelte
```

## Adopt it in an existing project

For example, suppose your project already runs `make test` and provides a
`relay version` command. Add this to `pyproject.toml`. Adjust the commands
and expected output for your project and run
`hypragent gate --through 3 --require-live version --compact` from the root
or a subdirectory. This requires no initialization, hooks or editor settings.

```toml
[tool.hypragent.gate.commands]
regressions = ["make", "test"]

[[tool.hypragent.live.targets]]
name = "version"
command = ["uv", "run", "relay", "version"]
env = { COLUMNS = "9", FORCE_COLOR = "1" }
expect_stdout_exact = "relay 0.1.0\n"
```

Each entry is a command and its arguments, executed in order from the project
root without a shell. The list replaces the entire Stage 1 preset, including
Git checks. Other stages and explicit `--sync` still apply. In `package.json`,
use the same keys under `hypragent.gate.commands` and `hypragent.live.targets`.
Review project commands before running them in an unfamiliar checkout.

For the managed setup, remove the custom commands and follow these steps.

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
before the fix. Run that example again after the change. Include an input
that distinguishes a plausible partial fix. In [120 historical coding
sessions](evals/reports/history-05892f3/README.md), every submission passed
the original example, including nine that failed independent checks.

- During edits, run the relevant test and a focused check such as
  `hypragent hygiene`. Use `hypragent gate` for Stage 1 integration.
- For the whole project, run `hypragent gate --full`. Add `--no-fail-fast` to collect
  all failures or `--json` for step status, diagnostics, timings and evidence.
  A skipped step explains why it did no work. A run with no checks fails.
- Report the example that passed and any untested part of the request.
  Use `hypragent live --json` to inspect smoke targets, uncovered layers and logs.

| Stage | What the gate checks |
| --- | --- |
| 0 | Offline lock coverage for declared dependencies and tagged shims. Run `hypragent deps` separately for registry freshness. |
| 1 | Configured commands or the stack preset for repository rules, formatting, types, tests and builds. PyO3 includes `cargo test`. Python test call times come from the same pytest run when a limit is set. |
| 2 | Spec drift and configured checker commands. A spec without a command supplies drift information only. |
| 3 | Configured live scenarios such as invoking the installed CLI. |
| 4 | Configured import, bundle and benchmark budgets. |

For a generated Python CLI, run the following from its project root.
Replace `cli-version` with the example that exercises your change.

```bash
hypragent gate --full --plan --json
hypragent live --target cli-version --json
hypragent gate --full --require-live cli-version --compact --report ../gate.json
```

A plan has no verdict. A full gate can pass with unconfigured stages skipped.
See [required targets and reporting](docs/practices/delivery-loop.md#give-an-agent-a-verification-workflow),
[live assertions](docs/practices/live-validation.md#check-the-actual-cli-output)
and [frozen lock checks](docs/practices/dependencies-and-shims.md#check-lockfiles-before-setup).

## Working on Hypragent

The two Python projects have separate lockfiles and environments.
The root project provides the CLI. The [evaluation harness](evals/README.md)
in `evals/` compares coding workflows using independent acceptance tests.
See the [pilot](evals/reports/pilot/README.md) and
[historical trials](evals/reports/history-05892f3/README.md) for results
and limitations. In the [five-round maintenance study](evals/reports/maintenance-2a9d79f/README.md),
no submitted queue violated the import rule. A separate replay found eight
projects whose checks missed a broken worker after we introduced a CLI
dependency. See [how to test isolation](docs/practices/testing.md#test-imports-in-a-fresh-process).

To work on hypragent itself, use `uv run hypragent` in this checkout.
Refresh a standalone local installation with
`uv tool install --reinstall-package hypragent .`.
Run `make gate-full` for the CLI and `make check-evals` for the harness.
On Linux, `make check-evals-full` also prepares this checkout and runs the
sandbox tests. These commands do not start model sessions.
