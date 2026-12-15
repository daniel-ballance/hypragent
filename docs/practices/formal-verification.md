# When to use formal verification

Start by writing down what must remain true and what could falsify it.
Choose the least expensive technique that addresses the risk.

| Question | Technique | Limit of the result |
| --- | --- | --- |
| Do encode and decode preserve a value? | Generate values and check the round trip against the real code with Hypothesis or fast-check | Only generated inputs ran. Two matching bugs can cancel out. |
| Can a late response overwrite the new view? | Model a small set of requests, navigation and completions in a state machine | The result depends on the modeled transitions and bounds. |
| Must a core algorithm satisfy a law for every valid input? | Consider a machine-checked proof when the consequence warrants maintaining it | The proof depends on its assumptions and the link to the shipped code. |

## Replay a counterexample

Consider the [thread refresh task](../../evals/history/surfaces/hidden.ts).
A response for thread A must never replace the view for thread B.

1. Start a refresh for A. Hold its response at the network boundary.
2. Navigate to B before A finishes. Release A's valid response.
3. Assert that B's view has not adopted A's data. Complete a refresh for B
   and check that B can still update. Ignoring every response would pass
   the first assertion.

A model that combines the request and response into one atomic step rules
out this bug by construction. Split it at the actual suspension point. Try
the trace against the implementation. State whether the model also covers
returning to A, retries and cancellation. A second visit to A may need its
own request identity.

## Keep the model accountable

In a project using a checker, configure the spec, covered paths and command
in `pyproject.toml`. For example, if the project provides `make check-refresh`
to run its model checker, the target could be

```toml
[[tool.hypragent.verify.targets]]
name = "refresh"
spec = "specs/refresh.qnt"
covers = ["src/client.ts"]
command = ["make", "check-refresh"]
```

Run `hypragent verify --target refresh --json`. A spec with no command
supplies drift information only. When covered source changes, review the
diff against each modeled step. With the covered changes committed, run
`hypragent verify --target refresh --mark-synced` to run the configured
checker and stamp `Synced-To`. Review and commit the updated spec. The
stamp records a revision. The reviewer is responsible for the correspondence.

For a checker that runs covered Python or TypeScript code, `--check-bite`
tries a clean copy and then injects an exception in a supported function.
The expected exit codes are 0 and 1. A standalone model checker may never
execute that source. To challenge the model itself, remove a guard in a
scratch copy and look for the specific counterexample. Even a checker that
catches a crash can miss a plausible [wrong result](testing.md).
