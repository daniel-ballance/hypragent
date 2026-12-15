# Automatic examples in 120 coding sessions

**Running the example automatically showed no measurable advantage here.**
Agents with manual access alone delivered 56 accepted solutions out of 60.
With the same example also run automatically, they delivered 55 out of 60.
Only three pairs differed. All nine incorrect submissions passed the original
example on replay.

**For the next project, pick an input where two plausible implementations
produce different results.** Run it against the broken and corrected code.
For example, a billing probe that exercises only valid counters cannot
distinguish a missing record from a zero-valued record.

## How to read the result

The [frozen plan](plan.json) used Hypragent at `05892f3` on 14 December 2026.
Each of three model configurations received [ten tasks](../../history/tasks.toml)
twice per workflow. A pair shares model, task and repetition. Session order
was randomized with seed 20261212. Each session had a separate workspace and
a 20-minute limit. All 120 submitted and claimed completion. None timed out
or needed replacement.

Both groups saw the prompt, project instructions, public regressions,
`make example` and its expected output. The control launcher ran the public
checks. The treatment launcher also ran that example through `hypragent live`
after the public checks passed. This experiment tests the incremental value
of automatic execution when the example is already prominent. It does not
measure the newer CLI changes or the value of having examples at all.

| Outcome | Manual access | Also automatic |
| --- | ---: | ---: |
| Accepted independently | 56/60 (93.3%) | 55/60 (91.7%) |
| Claimed complete but failed | 4/60 | 5/60 |
| Regression failures | 0 | 0 |
| Dependency direction failures | 0 | 0 |
| Passed original example on replay | 60/60 | 60/60 |
| Median seconds to submission | 35.1 | 37.3 |

Both passed in 54 pairs. Both failed in three. Manual alone passed in two
and automatic alone passed in one. Median within-pair time increased by
1.23 seconds. The ten repeated tasks and small number of differences do
not support a general claim of benefit, harm or equivalence.

| Requested configuration | Pairs | Manual accepted | Automatic accepted |
| --- | ---: | ---: | ---: |
| GPT-6.1 Terra, low | 20 | 19 | 18 |
| Claude Haiku 5.5, high | 20 | 17 | 17 |
| Gemini 4 Hydrogen, low | 20 | 20 | 20 |

Independent grading ran regressions, hidden checks and a core API check
without the specified adapter on fresh copies of submitted sources. Three
cases used historical Hypragent code. Seven reproduced selected behavior
from Ara and modular-agent. These were source trials with no installation
step or TypeScript type checking. Cost and token data were unavailable.

## Why the examples missed defects

[Launcher records](observations.json) show that 59 of 60 control sessions
and all treatment sessions sent at least one command containing
`make example`. This text match includes compound shell commands and does
not prove the example ran after editing. Every session's last `--check`
passed. The automatic example failed during work in two sessions, 69
(boundaries) and 101 (badges). Both submissions ultimately passed independent
grading. The logs cannot tell us whether the agents would have fixed those
issues on their own.

Only two tasks had acceptance failures. The other eight tasks passed in
all 96 submissions. The [masked review](review.md) covers both solutions
from each of the three pairs with different outcomes.

- **Billing** had six misses, three per group. The example checked the
  cached-token arithmetic. The missed case was an array in the JSON usage
  field. JavaScript's object check allowed it, producing a spurious billing
  record. The task said “object” and should explicitly distinguish JSON
  arrays in future versions.
- **Git cleanup** had three misses, one manual and two automatic. The
  example checked whether whitespace mode preserved a heading. It never
  exercised automatic comment-prefix detection without a scissors line.

## A separate replay after seeing the failures

We kept the original examples and scores unchanged. The
[extended drivers](../../experiments/history_recheck.py) added one input per
affected task and ran in fresh offline sandboxes on all 24 relevant submissions.

| Additional input | Known misses flagged | Accepted submissions flagged |
| --- | ---: | ---: |
| Array where a usage record is expected | 6/6 | 0/6 |
| Git instructions with a custom prefix and no scissors | 3/3 | 1/9 |

Submission 110 recognized the second instruction line about ignored comments.
The shorter template in the extra example provided only the first instruction
and an ordinary comment. The solution passed the original contract checks.
We retained that score and recorded the extra flag separately. These probes
were chosen with knowledge of the failures. Their detection rate on these
submissions cannot predict future completion rates.

## Reproduction and limits

See [all assignments](trials.csv), [summary](summary.json) and
[extended replay](posthoc.json). Use the [harness instructions](../../README.md)
and the original revision for a fresh run. With the original prepared tool
and local trial archive, run these commands from `evals/`.

```bash
run=results/history-05892f3
uv run --locked heval report "$run"
uv run --locked python experiments/history_recheck.py "$run"
```

The launcher isolates commands it receives. The host shell parses the
invocation first. In session 75, quoting a Rust lifetime broke a shell
argument and produced an empty file named `{` in the host checkout. The
file was archived outside the tracked tree. The later submission passed
independent grading. Removing its entire pair would give 55/59 manual
and 54/59 automatic. For future runs, prefer a quoted here-document with
the launcher's stdin mode for multiline edits. Use isolated worker hosts
when evaluating untrusted agents.

A useful next experiment would randomize which examples agents see on
fresh tasks. Include both the ordinary case and an input that distinguishes
a plausible partial fix. Reserve other inputs for independent grading.
