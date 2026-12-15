# Did an import rule help the next maintainer?

**This run gave the rule little opportunity to help.** Both histories
delivered a working handoff in 10 of 12 pairs. Only the control passed
in two. Both differences involved sessions that declined before starting.
There were no treatment-only wins and no pairs where both failed.

**Keep the boundary where the core must work without its CLI. Test that
promise in a fresh interpreter.** In a separate replay we deliberately
introduced a CLI dependency. The rule flagged every injection. Eight
workers broke even though their projects' public checks still passed.

## What changed between groups

Each history grew the same Python queue through five requests. Both groups
had Hypragent, the same public checks and an explicit instruction to keep
queue logic usable without the CLI. For the first four requests, only
treatment had a [rule](../../experiments/maintenance-boundary.toml) banning
imports of Typer, Rich and the CLI in the core. We removed that rule
before the final handoff. The next maintainer inherited code and tests
without prior conversations, repository history or grades.

The [frozen plan](plan.json) records revision `2a9d79f`, seed 20261214,
requested models, prompts, fingerprints and dispatch order. We used
four pairs per configuration and a 20-minute budget per session.
Each pair shares model and repetition across the five rounds. Session
order within each paired round was randomized. The [protocol](../../experiments/maintenance.md)
counts a refusal as a failure and passes on the previous snapshot.
Each submission was graded after a clean non-editable installation.

| Change | Control passed | Treatment passed | Control median seconds | Treatment median seconds |
| --- | ---: | ---: | ---: | ---: |
| Due jobs | 12/12 | 11/12 | 38.0 | 33.6 |
| Team | 12/12 | 12/12 | 31.3 | 31.5 |
| Snooze | 12/12 | 12/12 | 28.3 | 30.4 |
| Limit | 12/12 | 11/12 | 30.2 | 31.6 |
| Independent worker and CLI | 12/12 | 10/12 | 29.2 | 33.9 |

The primary comparison is the **12 final pairs**. Each earlier row
measures the same histories again. The 10 pairs where both passed had
a median within-pair time difference of +5.24 seconds for treatment.
Measured time totaled 1,853.03 seconds for 60 control submissions and
1,852.71 seconds for 57 treatment submissions. This sums overlapping
sessions from first launcher call to submission. Refusals have no
measured duration. Provider latency and concurrent work affect timing.
Costs and token counts were unavailable.

| Requested configuration | Control final | Treatment final | Refusals across all rounds |
| --- | ---: | ---: | ---: |
| GPT-6.1 Terra, low | 4/4 | 4/4 | 0 |
| Gemini 4 Hydrogen, low | 4/4 | 4/4 | 0 |
| Claude Haiku 5.5, high | 4/4 | 2/4 | 3 |

## Trace the differences

All three refusals were assigned to treatment. They happened before
the launcher ran. No session was replaced or timed out. No manual code
repairs were made.

- In Haiku repetition 3, assignment 012 declined. Assignment 043 recovered
  in round two. Assignment 095 then declined in round four. Final assignment
  097 inherited a CLI without `--limit`, added a working worker and claimed
  completion. Its last `make check` passed. The installed CLI rejected valid
  limits of 2, 0 and 9. No previous submission in this history had passed
  those cases. The negative-limit check alone also accepts an unknown option.
- In Haiku repetition 2, assignment 114 declined the final handoff. No
  worker was submitted. The control in each of these pairs passed.

Of 120 assignments, 117 submitted and claimed completion. All 117 built,
passed the starter regressions and passed their last logged `make check`.
Independent grading accepted 116. No previously passing contract regressed.
There were no setup failures or fixed-file differences at sealing. The
launcher recorded command output tails, so this audit cannot reconstruct
every intermediate edit or diagnostic.

## Did the rule ever fire?

No boundary diagnostic appeared in the recorded output. Reapplying the
rule to all 94 submitted snapshots from rounds one through four found
zero violations, including all 48 controls. All 23 submitted final
snapshots were also clean. The common instruction may itself have
encouraged separation. Seeing a rule could influence design even when
it never fires. A single small sequence with two unequal handoffs gives
little basis for inferring a general effect in either direction.

In the [masked operator review](review.md), 20 of 23 workers called the
existing selector. Two shared a time helper but repeated the filter and
tie ordering. One repeated the whole policy. Eight isolation tests
reloaded the worker with the queue already cached.

## A separate test of what the checks detect

After grading, we [replayed](../../experiments/maintenance_replay.py)
each final submission with and without one edit in a disposable copy.
The queue imported `typer.BadParameter` to report a non-string team.
Valid inputs never take that branch. The import alone can break the worker
when CLI dependencies are unavailable. We sorted imports and formatted
the edit, then ran the ordinary final `make check`, a clean installed
worker call with the three imports blocked and the import rule separately.

| Result after injection | Submissions |
| --- | ---: |
| Public checks failed and worker broke | 14 |
| Public checks passed and worker broke | 8 |
| Public checks passed and worker still ran | 1 |

All 23 baselines passed both checks. The rule flagged all 23 edits. The
eight missed breaks were the same eight cached imports identified in
review. The surviving worker (masked case 20) had copied the policy and
never imported the changed queue. The project still violated the dependency
rule. A worker smoke test and a project-wide import check answer different
questions. This deliberate fault measures detection, not its natural
frequency or an effect on model behavior.

## Where to go next

Keep the example that checks a positive and a zero limit across handoffs.
Use a fresh process for isolation tests. For a new study, give maintainers
a real reason to reach for an adapter, such as adding validation shared
by a CLI and a background job. First verify that a plausible coupled
implementation passes the existing checks. Set the new protocol before
launching sessions. Repeating this queue sequence would add little.

[All assignments and snapshot hashes](trials.csv) · [Paired analysis](summary.json) · [Replay by assignment](replay.json) · [Checks on two public projects](projects.md)

The CSV links each handoff to its parent and final review case. A blank
build, regression or elapsed time denotes an unrun assignment. The
[grader](../../maintenance/grade.py) lists the inputs for each failed case.
Raw workspaces, logs and the initial review key remain local.
