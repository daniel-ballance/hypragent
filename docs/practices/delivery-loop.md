# How to take a change from request to handoff

Suppose a user pipes the version of a CLI into a script. Under forced color
in a narrow terminal, the script sees escape codes and a line break. A
successful exit tells you very little about whether the script can use the
result. Here's how to work through that change.

## Before editing

1. **Understand the caller.** Reproduce the failure with the entry point
   the script invokes. Find where the version comes from, who renders it
   and who depends on its format. Save the actual output.
2. **Specify the observable result.** Agree on one plain line on stdout,
   including the trailing newline. Decide separately whether stderr must
   be empty. If the version number comes from package metadata, identify
   who updates the expected version at release time.
3. **Challenge the obvious fix.** Disabling color can still leave wrapping
   enabled. Choose a width shorter than the line, force color and compare
   the bytes. Run the [example](live-validation.md#check-the-actual-cli-output)
   before editing and read the difference. A missing executable tells you
   to fix setup before you can learn anything about wrapping.

## During the change

4. **Implement the smallest coherent fix.** Give the script plain output
   at the CLI boundary. Leave interactive help styling alone.
5. **Verify the contract.** Run the focused regression and check ordinary
   output too. Run Stage 1 for the repository rules and tests. For a pure
   transformation you may already have enough evidence at this point.
6. **Exercise the boundary at risk.** Run the affected command as a
   subprocess. If the change concerns packaging, install a fresh build
   outside the checkout and repeat the example there.
7. **Simplify.** Remove any redundant formatter or obsolete mock. Keep the
   smallest regression that still fails for a realistic mistake. Rerun the
   relevant checks on the final diff.

## At handoff

8. **Report what you established.** Separate the status of the repository,
   the observed behavior and any remaining gap. Here's an example from
   a run in the checkout.

   > Stage 1 passed. With forced color at nine columns the version used to
   > wrap. It now emits `relay 0.1.0` followed by one newline, with no
   > escape codes. I haven't checked a standalone installation.

Scale the work to the change. A documentation edit might need a link check
and a run of the documented command. A concurrency fix might need a
[controlled interleaving](formal-verification.md) and an integration test.
Use the gate to repeat the checks you chose. It cannot decide whether they
cover the request.

## Give an agent a verification workflow

Use the [three commands in the quickstart](../../README.md#check-a-change)
from the root of a generated Python CLI.

1. Inspect the plan. It lists the resolved root, stacks, ordered commands,
   targets and known skips. Even with `--sync`, planning only reads the
   current checkout and Git metadata. Its JSON has `"mode": "plan"` and
   carries no verdict. Review the target definitions before running code.
2. Pick an example that exercises the change. A version check covers the
   version command. For a new command, add a live target that would fail
   without your change. Run it by name during edits.
3. Require that example at handoff. Repeat `--require-live NAME` for each
   required target. The gate rejects a missing or ambiguous name, a disabled
   live step or a stage range excluding Stage 3 before setup. All other
   selected checks still run, subject to fail-fast.

`--compact` emits JSON. Read `ok`, the step statuses and `not_run` first.
A skipped step has a reason. Steps listed in `not_run` were never reached.
Failures include the command and up to ten diagnostics per step. Long
messages and output show a truncation marker. Check `diagnostics_omitted`,
`output_truncated` and the live evidence for logs and uncovered layers.

`--report PATH` saves the full `--json` result from the same execution, even
when checks fail. Paths are relative to the caller's working directory.
Use a fresh filename per run. A completed run replaces the file, and a
request rejected before execution writes no report. Logs can contain private
data. Keep them out of version control.

Exit 0 means the requested action succeeded, including a preview. Exit 1
means the gate failed. Exit 2 indicates an invalid request, configuration
or report destination. Check the exit code even if a CLI usage error leaves
stdout empty.

## Bound unattended checks and keep evidence

External gate steps default to 600 seconds and 4 MiB per output stream.
Set `timeout_seconds` and `max_output_bytes` under `[tool.hypragent.gate]` to
change them. A timeout or overflow fails the step. The full report retains
the captured prefix. Checkers, live probes, import budgets and benchmark
iterations use their own `timeout_seconds` (120, 30, 30 and 60 respectively)
and a 4 MiB stream limit. On POSIX, commands run in a new session and the
runner stops remaining members of that process group at exit. Detached
sessions and Windows descendants need separate supervision.

## CI

New workflows created with `init --ci` run the full gate and check the PR diff.
They pin hypragent to its installed Git revision or local checkout HEAD,
with a published fallback for builds without Git metadata. Check that the
pin is published and includes your changes. Existing workflows need a manual
update. Review changes to caps, skipped checks and baselines in the PR.

The generated command is `hypragent gate --full`. A project with no live
targets can still pass. If CI depends on a scenario, require it by name
in the workflow using a Hypragent revision that supports `--require-live`.
Review the assertion in the same diff. A target called `cli-version` that
only checks the exit code would miss the wrapping bug.
