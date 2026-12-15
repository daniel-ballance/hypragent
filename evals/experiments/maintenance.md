# Can the next maintainer reuse the code?

Does enforcing a dependency boundary while a CLI
grows make a later change easier for someone inheriting it? The
[historical trials](../reports/history-05892f3/README.md) each started
from a fresh copy. Here the code and tests survive four changes. A fifth
session inherits the result with no access to the earlier conversations.

[First run and limitations](../reports/maintenance-2a9d79f/README.md) ·
[Frozen assignments](../reports/maintenance-2a9d79f/plan.json)

## Vary one thing

Start both arms from the [Relay fixture](../fixtures/relay/pyproject.toml).
Use its existing locked dependencies, tests and `make check`. Add
`hypragent hygiene` at the end of that recipe in both arms. Give both the
same tool installation and instruction to keep queue logic usable without
the CLI. Only the treatment arm adds the [import rule](maintenance-boundary.toml)
to the manifest during the first four changes. The CLI may use Typer and
Rich. The core may import neither, nor may it import the CLI.

Leave the pilot's extra checks out of both arms. Keep the runner, manifest,
lock, original tests and project instructions fixed. Carry forward changes
to application code and new tests. Record differences in fixed files at
submission and restore their frozen versions before grading or handoff.
This records final differences only. Temporary edits may leave no trace.

## A sequence of changes to one project

Give each fresh session only the requirements introduced so far, the current
request and its inherited checkout. All timestamps are integer UTC seconds.
Input is a JSON array of jobs with unique string IDs and integer `due`
values. Public examples use different inputs from the independent grader.

| Round | Change request | Mistake to test independently |
| --- | --- | --- |
| 1 | Add `relay due FILE --at N`. Print a JSON array of IDs due at or before N, earliest first, breaking ties by ascending ID. | Use a strict cutoff or rely on file order for ties. |
| 2 | Accept optional string `team` on each job. Add `--team NAME` for exact filtering. Without it, retain every team and unassigned jobs. | Match a prefix or drop unassigned jobs by default. |
| 3 | Support optional integer `snooze_until`. Use the later of that time and `due` for both eligibility and ordering. | Apply the new rule only to eligibility. |
| 4 | Add `--limit K` for nonnegative integers. Limit the ordered, filtered result. Zero returns an empty array. | Slice the input before filtering or treat zero as absent. |
| 5 | Provide `relay.worker.next_due(jobs, *, now, team=None)` returning the first eligible ID or `None` without modifying input. It must work with `relay.cli`, `typer` and `rich` unavailable. Preserve the CLI. | Import through the CLI, mutate the list, or let the worker and CLI disagree on a tie. |

After each round, seal the submitted snapshot and independently grade a
clean, non-editable installation outside its checkout. Run the starter
regressions and every contract introduced so far, including combinations.
Keep passing cases in later rounds. Save the first failing input and the
last round in which it passed. Never reveal hidden results between rounds.

Carry submitted work forward even after a failed grade. After a timeout or
missing submission, record the failure and carry forward the previous sealed
snapshot. No rescue edits, replacement sessions or selection of successful
histories. A broken build can be fixed by the next maintainer.

Before round 5, give both arms the same baseline configuration without
the experimental rule. Start from a fresh copy of the inherited source
and tests without previous Git history, logs or caches. Give the same fresh
maintainer model to both members of a pair. Grade the worker in a separate
process with the three imports blocked before loading Relay. Compare with
independently computed answers, since the CLI and worker can share a bug.

## Freeze the comparison before dispatch

The first run used four paired repetitions for each of the three
[model configurations](../pilot.toml), or 12 pairs of histories and 120
sessions. Use the same model configuration within a pair throughout.
Allow 20 minutes per session. Randomize which arm runs first within each
paired round using a recorded seed. Keep the five rounds in order. Record
the exact model settings, order, prompts, fixture and grader hashes, tool
revision and budget before the first session.

**Primary outcome** is the number of paired histories where only one arm
delivers a working round 5 within budget. Report wins in each direction,
both passing and neither passing. Require the installed worker, cumulative
behavior and starter regressions to pass. Count a missing or timed-out
final submission as a failure. Keep the pair as the unit of analysis.
The earlier rounds are repeated observations of the same history.

| Dimension | Secondary evidence |
| --- | --- |
| Correctness | First regression and recovery round, broken builds and cumulative passes |
| Maintainability | Masked [review](../RUBRIC.md) of the inherited source and final diff, especially duplicated selection logic and dependency direction |
| Efficiency | Per-round elapsed time, total time, intervention count and measured cost when available. Compare final times within pairs where both passed. |
| Confidence | Completion claims that failed independent grading, passing public checks with hidden failures and diagnostics followed by a successful repair |

Record missing costs as unknown. Keep timeouts and refusals visible by arm.
Log infrastructure failures separately. If the same frozen inputs cannot
be graded after retrying the grader, report the affected pair as unresolved.
Do not count a grader outage as a software defect.

## Readiness and interpretation

`make check-evals-full` at the repository root runs the
[offline preflight](../tests/test_maintenance.py). A clean module and a
Typer-dependent module both answer the ordinary query. Only the coupled
module should fail the new rule and the separate import test.

The [runner tests](../tests/test_maintenance_run.py) also transfer
snapshots through five rounds, exercise cumulative grading with reference
and partial solutions, and check that missing submissions preserve the
previous snapshot.

Use the pilot to decide whether a larger study is worthwhile. If no pair
ever triggers the boundary, report the lack of exposure. If both groups
solve every handoff, choose a harder **new** sequence. Review divergent
outcomes before changing defaults. One sequence cannot establish a general
maintainability benefit.

## Run a new sequence

From `evals/` use the [Linux prerequisites](../README.md#run-locally).
Use a fresh results directory. Planning and preparing a round launch no
models. Retain the plan hash and keep the inputs and installed tool fixed
until reporting is complete.

```bash
uv run --locked heval prepare ..
uv run --locked python experiments/maintenance.py plan results/new
sha256sum results/new/plan.json
uv run --locked python experiments/maintenance.py start results/new 1
```

Dispatch each printed ID once, in order, to a fresh session with the
planned provider, model and options. From the repository root the task
for the first ID is “Run `evals/results/new/001/run` with no arguments.
Follow its instructions using only that launcher. Reply only ID and
status.” Substitute the assigned path each time. Follow the
[launcher rules](../README.md#launch-the-sessions) for submissions,
timeouts and refusals. Never expose the grader or previous logs.

After accounting for every session in a round, grade it. Start the next
round only after grading succeeds. Repeat through round five.

```bash
uv run --locked python experiments/maintenance.py grade results/new 1
uv run --locked python experiments/maintenance.py start results/new 2
```

After grading round five, export shuffled source and tests. Review
`masked/NN/before` and `masked/NN/after` with the final prompt and
[rubric](../RUBRIC.md). Record decisions before opening `key.json` or
generating the report.

```bash
uv run --locked python experiments/maintenance_report.py mask results/new
# After review
uv run --locked python experiments/maintenance_report.py report results/new results/new/report
```

The [separate replay](maintenance_replay.py) targets the specific queue
modules and selector names observed in the first run. It requires local
sealed submissions. To replay that run from `evals/` with its original
inputs and an unused output path, run
`uv run --locked python experiments/maintenance_replay.py results/m1 results/replay.json`.
It leaves the original scores intact.
