# hypragent-evals

A paired experiment for coding agents. The primary outcome is working
software that passes independent acceptance and regression checks after a
fresh installation. A separate replay measures what the gate can detect.

[First pilot and limitations](reports/pilot/README.md) · [All assignments](reports/pilot/trials.csv) · [Developer workflow audit](reports/workflow-audit/README.md)

## Maintenance study

The [five-round study](reports/maintenance-2a9d79f/README.md) followed 12
pairs of project histories through 120 assignments. Both groups passed the
final handoff in 10 pairs. The two control-only wins involved refusals.
No submitted code triggered the experimental import rule. A separate
replay introduced a dependency that broke 22 workers, eight of which
still passed their public checks.

See the [protocol and runner](experiments/maintenance.md) and
[offline checks on agent-framework and pi-packages](reports/maintenance-2a9d79f/projects.md).

## Historical benchmark

[Results from 120 sessions](reports/history-05892f3/README.md) include all
60 matched pairs, a masked review and a separate replay of the missed cases.

The [case manifest](history/tasks.toml) records the upstream repository, fix,
source file and prompt for ten tasks. Three use the actual `src/hypragent`
tree from each fix and its parent. Seven are self-contained reproductions
of bugs in Ara and modular-agent. The latter preserve selected behaviors
and add explicit edge cases and dependency constraints. They require no
access to those repositories.

| Runtime | Cases | What independent checks exercise |
| --- | --- | --- |
| Python | cleanup, numeric, boundaries | Git cleanup, strict validation, relative and aliased imports |
| TypeScript | badges, usage | Live and saved state reconciliation, cached token accounting |
| Rust | handshake, sessions, activity | Negotiation and retries, stable ordering, erased history |
| Python HTTP and TypeScript | surfaces, context | Refresh races and wire formats, strict JSON over loopback |

Use the Linux prerequisites below, a full Git checkout, Node with native
TypeScript support, and a rustup toolchain with Rust 2024 and a system
linker. From `evals/`, prepare and calibrate before starting an experiment.

```bash
uv run heval prepare ..
uv run heval calibrate
uv run heval plan results/history-01 --suite history
uv run heval dispatch results/history-01 > results/history-01/jobs.jsonl
```

### Calibrate with incomplete solutions

`heval calibrate` tests three kinds of implementation in disposable workspaces.
All must pass the public regressions and run without the specified adapter.
The original example and the independent checks answer different questions.

| Implementation | Published example | Hidden behavior |
| --- | --- | --- |
| Original bug | Fails | Assertion fails |
| Partial fix | Passes | Assertion fails |
| Reference fix | Passes | Passes |

The [11 partial fixes](src/hypragent_evals/partial_fixes.py) each change one
decision in a fresh reference copy. Every task has at least one. For example,
the [billing calculation](../docs/practices/testing.md) can give the right
total even when it loses the cached count. A second billing variation accepts
arrays. A stale edit, timeout, compiler error or missing assertion stops
calibration. These controls are for the authors of the benchmark. Workers
receive the same public examples as before.

This checks whether grading can distinguish the selected errors. It does
not estimate how often agents make them or whether showing a stronger
example would help. Preserve the [published results](reports/history-05892f3/README.md).
Use the original checkout and prepared tool to reproduce an archived run.
The harness fingerprint changes when calibration code changes.

### Plan a new run

Planning reuses the model settings, seed, time limit and repetition count in
[pilot.toml](pilot.toml). At the defaults this produces 60 pairs and 120
assignments. The commands above launch no models.

- Both groups see the same prompt, sources, public checks, `make example`
  and expected output. Launcher `--check` runs `make check` for both groups.
  Treatment also runs the example through `hypragent live` after success.
  The launcher keeps the installed tool outside the sandbox to avoid
  revealing the fixes to the Python tasks.
- Run the same evaluate, replay, report and review commands below with the
  history run directory. Scoring uses fresh copies of submitted `src/` and
  independent drivers. A pass requires regressions, hidden behavior and a
  core API that still runs after removing the specified adapter. Python
  also checks for eager CLI imports. The build column is blank because
  there is no separate package install. Replay measures the live example
  alone. TypeScript runs directly in Node without static type checking.
- The architecture check covers a specific dependency direction. Four
  [negative controls](tests/test_history.py) deliberately introduce coupling
  while preserving behavior. Use the [review rubric](RUBRIC.md) for broader
  questions about maintainability.

## Run locally

Use Linux with unprivileged user namespaces, Bubblewrap, Git, GNU Make,
GNU cp, Bash and uv. The Python CLI fixture needs Python 3.15. Run from
the repository's `evals/` directory. Preparation builds the parent CLI and fetches
locked dependencies. Trial commands and scoring run offline.

```bash
uv sync --locked
uv run heval prepare ..
uv run pytest -q
uv run heval plan results/run-02
uv run heval dispatch results/run-02 > results/run-02/jobs.jsonl
```

Edit [pilot.toml](pilot.toml) before planning to change the seed, effort,
repetitions, time budget or tasks. Each task has a prompt under
[tasks](tasks) and a matching function in [oracle.py](tasks/oracle.py).
Start a new run directory when prompts, checks or tool builds change.
The 60-workspace dispatch uses about 14 GiB before cleanup.

### Launch the sessions

Dispatch prepares launchers and prints T3 delegation arguments in the
planned order. It makes no paid model calls. Have the host submit each row
once with `delegate_task` in its own session. Send only the job's task text
to the worker. Keep the plan, grading code, other workspaces and reports
out of its context. Record refusals without replacing the worker. For a
worker that never starts, write a local `nonresponse.json` with a
`reason` string in that trial directory. For providers exposing usage,
save numeric `tokens` and `cost_usd` in the trial's `usage.json`.

For a local dry run, use a separate run directory and exercise its launcher.

```bash
run=results/run-02/01/run
"$run"
"$run" 'cat pyproject.toml && make check'
"$run" --submit incomplete
```

The launcher accepts a single Bash command or `-` for a script on stdin.
Its first call starts the trial clock. Commands use a fresh process with
the trial's persistent checkout and private dependency cache. The final
`--submit complete` or `--submit incomplete` records a local claim and closes
the launcher. A timeout records a failed trial. The host must terminate
stalled agents that stop calling the launcher.

### Evaluate and inspect

```bash
uv run heval evaluate results/run-02
uv run heval replay results/run-02
uv run heval report results/run-02
uv run heval review results/run-02
```

- Evaluation snapshots submitted work, drops environments and Git data,
  installs a non-editable build without dev dependencies, and exercises it
  in a clean directory. The worker's tests cannot determine this score.
- Replay gives both groups the same gate configuration, using the fixture's
  trailing hypragent section convention. It runs a separate full gate.
- Report writes a CSV and JSON. It refuses unaccounted assignments. Pairing
  uses model, task and repetition. Missing submissions stay visible in the
  totals. Timing is measured between the first launcher use and submission.
- Review exports shuffled Python, TypeScript and Rust source and test diffs. Share only the review
  directory with a reviewer. Keep the key private until review is complete.
  Follow [the rubric](RUBRIC.md). Code can still reveal the model or tools.
- Raw logs and submitted solutions live under the ignored results directory.
  Preserve them locally. After scoring, the disposable cache and workspace
  virtual environment in each closed trial can be removed.

## Experimental boundary

All trial shell commands run inside Bubblewrap with a private network
namespace. The launcher exposes the fixture, system utilities, a Python
runtime, uv and a private cache. The original pilot exposes Hypragent to
treatment only. The maintenance study exposes it to both groups. The
host model is instructed to work only through this launcher. A host with
unrestricted shell tools could ignore that instruction. Use separate worker
machines and a remote grading service for adversarial evaluations.

The original pilot measures the whole configured workflow. The maintenance
study varies a single rule. Choose the
acceptance criteria and scoring rules before launch and keep new cases
separate from the inputs used to tune a check.
