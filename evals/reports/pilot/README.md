# Pilot 01 · 12 December 2026

**This pilot found no reliability gain from the default gate on five short
Python CLI tasks.** The strongest finding was how to improve smoke coverage.
All eight missed requirements involved terminal output.

## Matched results

A pair has one submission from each workflow for the same model, task and
repetition. The standard workflow ran formatting, lint, types, dependency
checks, dead-code checks, Markdown checks, pytest and Git whitespace checks.
Treatment ran those through the full gate with the additional project rules,
live version smoke and import budget. Both groups received the same prompt,
application code, public tests, locked dependencies and a 20-minute budget.

| Model and effort | Pairs | Standard accepted | Hypragent accepted |
| --- | ---: | ---: | ---: |
| GPT-6.1 Terra low | 10 | 10 | 10 |
| Haiku 5.5 high | 7 | 5 | 4 |
| Gemini 4 Hydrogen low | 10 | 9 | 8 |
| Total | 27 | 24 | 22 |

Both workflows passed 21 pairs and failed two pairs. Standard alone passed
three and hypragent alone passed one. The median within-pair increase was
4.78 seconds from first launcher call to submission. Four differing pairs
across five repeated tasks are too little evidence to infer harm or benefit.

| Task | Pairs | Standard accepted | Hypragent accepted |
| --- | ---: | ---: | ---: |
| [CLI packaging and literal echo](../../tasks/entrypoint/prompt.md) | 6 | 5 | 4 |
| [Settings precedence](../../tasks/settings/prompt.md) | 6 | 6 | 6 |
| [Lazy public exports](../../tasks/startup/prompt.md) | 5 | 5 | 5 |
| [Git changes](../../tasks/changes/prompt.md) | 4 | 4 | 4 |
| [Version JSON and terminal output](../../tasks/json/prompt.md) | 6 | 4 | 3 |

## Accounting for every assignment

Each of the three models received 20 sessions in seeded order. Haiku declined
three before seeing the task or project instructions. No replacement sessions
were launched. Those trials were 34 and 44 in treatment and 37 in control.
The other member of each incomplete pair passed. Across all 30 assignments
per arm the standard workflow produced 26 accepted submissions and hypragent
produced 23. All 57 submitted solutions claimed completion. Three of 29
standard submissions and five of 28 treatment submissions failed acceptance.
All 57 passed the independent baseline regression tests.

## What the gate missed

A separate replay gave all 57 submissions the same full gate. Every one
passed. The live scenario invoked the installed version command under normal
terminal conditions. It did not exercise tabs, narrow output or forced color.

- Trials 04, 45 and 52 expanded a literal tab to spaces in the echo command.
- Trials 08, 25, 39, 40 and 50 wrapped and styled the plain version string
  under forced color at nine columns. This was a pre-existing starter behavior
  that the JSON task explicitly asked the agent to handle. The narrow-output
  check required a single plain line without color escape codes.

After scoring, we added two project-specific examples using existing live
target configuration. [Literal tabs](../../experiments/entrypoint.toml) and
[narrow output](../../experiments/json.toml) flagged all eight misses and
passed the other 16 relevant solutions. These examples were selected after
observing the failures. Their results demonstrate detection on this sample.
The effect on future agent behavior remains unmeasured.

The linked examples now use exact output and per-target environment overrides.
Replaying them on the same 24 archived submissions reproduced every outcome
in the original follow-up. The original trial configuration and scores are
unchanged.

**Recommendation** Keep the gate lightweight. Make literal CLI output
predictable in the starter and add an installed-command example for the
behavior a project promises. Test the idea on new tasks before introducing
a general lint rule.

## Reproducibility and limits

[Plan and hashes](plan.json) · [Trial rows](trials.csv) ·
[Aggregate results](summary.json) · [Follow-up replay](posthoc.json)

The fixture was adapted from a generated starter. These are five constructed
tasks inspired by earlier findings, all in one codebase. They do not represent
real historical PRs or multiple language stacks. The schedule, prompts and
tool were frozen before launch. The external suite was finished during the
first sessions before inspecting their solutions. The same suite was used
for all scores. A second fresh installation and evaluation of every submitted
solution reproduced the results. The unmodified fixture failed all five task
checks and passed the baseline regression checks.

T3 launched fresh sessions with the model settings in the plan. The provider
reported Gemini as gemini-4-hydrogen-low. No token or cost figures were
available. Concurrent workloads and provider latency can affect timings.
Masked review packets were generated. Human maintainability scores, review
time and individual-rule false-positive rates were not measured.

The public report contains aggregate data and trial rows. The raw local
results stay outside version control. With a copy of those solutions in
`evals/results/pilot/`, run `uv run python experiments/recheck.py results/pilot`
from `evals/` to repeat the exploratory replay.
