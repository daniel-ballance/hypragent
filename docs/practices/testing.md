# Testing for plausible mistakes

Before adding a test, finish this sentence. “A reasonable implementation
could get ___ wrong and still pass our current checks.” Use the answer to
choose the input **and what to observe**.

## One input, two plausible answers

In the [billing task](../../evals/history/usage/probe.ts), the provider
reports four input tokens, three of them cached, and no output tokens.
A consumer uses the split between cached and uncached input. A separate
display adds the counts together.

| Implementation | Uncached input | Cached reads | Displayed total |
| --- | ---: | ---: | ---: |
| Original, counts cached reads twice | 4 | 3 | 7 |
| Partial fix, ignores cached reads | 4 | 0 | 4 |
| Reference, splits the input | 1 | 3 | 4 |

The original example caught double counting. It would happily ship a fix
that discarded all cache information. The public `message` function exposes
what the display loses. At that boundary a useful regression looks like this.

```ts
const result = message({
  status: "ok",
  content: "hi",
  usage: { input_tokens: 4, input_tokens_details: { cached_tokens: 3 } },
});
assert.equal(result.usage?.input, 1);
assert.equal(result.usage?.cacheRead, 3);
```

In a temporary copy, try ignoring the cached count and confirm the new
assertions fail for the intended reason. An import error or timeout tells
you nothing about the accounting. For a separate requirement, such as
omitting a usage record for malformed input, choose another case. Agree
on what an empty object and an array mean before grading either one.

## Choose the smallest useful test

- Use a public function for arithmetic and parsing. Try a property across
  a range of inputs if a single example leaves too many cases open.
- Exercise storage, serialization and process boundaries with temporary
  files, real encoders or loopback services. A fake upstream can control
  a failure without replacing the code that handles it.
- Keep a [live check](live-validation.md) for behavior that depends on
  installation, environment or wiring. An HTTP health check tells you
  little about the billing calculation.

For a race, pause one operation on an event, change the state, then release
it. Bound the wait so a missing event yields a useful failure. A sleep only
tests the schedule your machine happened to choose.

## Test imports in a fresh process

Suppose a background worker must run without the CLI. A test that blocks
Typer and reloads the worker can still reuse a queue module loaded by an
earlier import. In a [replay of 23 workers](../../evals/reports/maintenance-2a9d79f/README.md#a-separate-test-of-what-the-checks-detect),
that happened in eight projects. Their checks passed even though the
installed worker could no longer start without Typer.

Run the installed package in a new interpreter. Block the optional modules
before the first application import and exercise the operation as well as
the import. For example, run this in the environment containing Relay.

```python
import subprocess
import sys


def test_worker_without_cli(tmp_path):
    program = """
import sys
for name in ("relay.cli", "typer", "rich"):
    sys.modules[name] = None
from relay.worker import next_due
assert next_due([{"id": "x", "due": 3}], now=3) == "x"
"""
    subprocess.run([sys.executable, "-I", "-c", program], cwd=tmp_path, check=True)
```

The test covers the path the worker used. An import boundary also checks
modules that this example never loads.

## Keep feedback trustworthy

`hypragent tests` audits selected sleep calls and source reads. If a
source file really is the input to a parser test, document the reason with
`ALLOW_SOURCE_READ: reason` on the same or preceding line. The corresponding
sleep exception is `ALLOW_SLEEP: reason`. Review the reason with the test.

Try renaming a private helper. If a public behavior test breaks, find out
what it accidentally depends on. Remove redundant tests once the stronger
check catches the failures they protected against. Keep independent grading
cases outside the agent's working examples.
