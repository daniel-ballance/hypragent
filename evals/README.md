# hypragent-evals

A paired experiment for coding agents. The primary outcome is working
software that passes independent acceptance and regression checks after a
fresh installation. A separate replay measures what the gate can detect.

[First pilot and limitations](reports/pilot/README.md) · [All assignments](reports/pilot/trials.csv)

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
- Review exports shuffled Python source and test diffs. Share only the review
  directory with a reviewer. Keep the key private until review is complete.
  Follow [the rubric](RUBRIC.md). Code can still reveal the model or tools.
- Raw logs and submitted solutions live under the ignored results directory.
  Preserve them locally. After scoring, the disposable cache and workspace
  virtual environment in each closed trial can be removed.

## Experimental boundary

All trial shell commands run inside Bubblewrap with a private network
namespace. The launcher exposes the fixture, system utilities, a Python
runtime, uv, a private cache and, for treatment only, hypragent. The
host model is instructed to work only through this launcher. A host with
unrestricted shell tools could ignore that instruction. Use separate worker
machines and a remote grading service for adversarial evaluations.

The primary comparison measures the whole configured workflow. To isolate
one rule, vary only that rule in a future paired experiment. Choose the
acceptance criteria and scoring rules before launch and keep new cases
separate from the inputs used to tune a check.
