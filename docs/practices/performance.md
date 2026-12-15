# Performance and feedback time

Start with what a user waits for. A cold command, a repeated operation and a
full test run have different costs. Record the command, input size, machine
and environment before changing the implementation.

## Diagnose a slow command

In this checkout, compare the [import budgets and benchmark](../../pyproject.toml).

```bash
uv run --locked hypragent perf --json
uv run --locked hypragent perf --profile-imports hypragent
```

The second command profiles a fresh import of the package. If only `--help`
is slow, profile that entry point separately. The `cli-help` budget checks
which modules loaded when the CLI showed help. It can catch an accidental
import of the project initializer even when a fast machine hides the cost.
The `cli-version` benchmark measures the configured subprocess, including
the launcher. It can catch delays even when the import set stays the same.

Use the profile to find the expensive path. Try deferring an unused import
or removing repeated work. Measure again and check the first operation that
now pays the deferred cost. For a suspected scaling issue, repeat with
larger realistic inputs. A single small fixture can hide a quadratic scan.

## Choose a budget you can defend

- Use a forbidden import or a bundle ceiling for a structural constraint.
  Build the web assets first. Compressed size and browser rendering time
  answer different questions.
- For timing, separate warmup from measured runs. Hypragent takes the
  median and checks any absolute `max_ms`. With a positive saved baseline,
  a relative regression must reach both `max_regression_pct` and
  `min_regression_ms`. Compare like environments.
- `hypragent perf --record-baseline` replaces the comparison point.
  Inspect the previous result and justify the change before recording it.
- Include tests in the investigation. A configured `max_test_duration_ms`
  checks pytest call times in the Python preset. Inspect setup, teardown
  and collection separately if the whole suite feels slow.

Keep the simpler implementation when the difference falls within normal
variation. Give a performance fix the same [behavioral checks](testing.md)
as any other change.
