# Why Hypragent works this way

A contributor opening a repository for the first time has two questions.
Where does this change belong? How will I know it works? A coding agent
faces those questions again each time it starts with fresh context.

Hypragent's design goal is to make both answers available in the checkout.
A small module can show where a decision belongs. A failing check can show
exactly which promise a change broke. A reviewer still has to decide whether
we made the right promise.

## Boring code wins

Prefer plain data, direct calls and explicit control flow. Someone fixing a
parser should be able to follow a value from input to result without first
learning how the application registers plugins. Add that machinery when a
real extension needs it.

The same principle applies across projects. Our **Rule of Two** is a rule
of thumb for choosing tools. Once you've solved the same problem more than
twice, pick one comfortable default. Look for clear types, useful errors and
a small working example that the next contributor can copy. That's what
“cozy” means here. For example, this repository uses Typer for CLI commands
and configures Ruff to flag competing argument parsers.

Be more selective about sharing code. Two commands that happen to print
similar messages can evolve independently. Two parsers for the same config
key have to agree forever. Share the definition of the key.

## Put each decision where it can be checked

Keep the reasoning in prose, the project choices in configuration and the
repeatable checks in tools. That leaves [AGENTS.md](../AGENTS.md) short
enough to point a new session at the right commands. Managed editor settings
help a human saving a file use the same formatter the agent encounters in CI.

Consider a small promise from [Hypragent's own configuration](../pyproject.toml).
Asking for help should be cheap even as the CLI grows.

- A contributor can defer loading a check until its command runs. An import
  boundary catches a direct dependency in the wrong module during Stage 1.
- An indirect import can still pull in a whole subsystem. The Stage 4
  `cli-help` budget runs the help path and checks which modules actually
  loaded. It can catch that regression even on a very fast machine.
- If users still report slow startup, measure the command and profile it.
  A list of absent modules says nothing about time spent elsewhere.

Start with the cheapest check that can catch the mistake. For a parser,
try a round-trip property against the real functions. For a cancellation
race, a small model of the possible event orderings may earn its upkeep.
Replay a counterexample at the actual suspension points. A drift warning
tells you when to revisit the model. Only reviewing the changed behavior
can tell you whether the model still describes it.

## Give prose a specific job

A boundary check can prevent an import. It cannot explain which caller
must keep working if the UI disappears. Preserve that reason and the
trade-off in a [practice guide](practices/architecture-and-hygiene.md).
Keep option names and defaults in the schema. Put an example in the
starter when it gives the next contributor a useful pattern to copy.

Judge each by what it helps someone do. A maintainer should be able to
explain when to change a rule. An automated check should reject a known
mistake and accept a legitimate alternative. A workflow intended to improve
agent outcomes needs an independent assessment of the delivered software.

## What a passing gate missed

In our [first pilot](../evals/reports/pilot/README.md), a live check ran
the version command in a normal terminal. Five submissions still wrapped
or styled the version string when color was forced in a nine-column
terminal. Three others converted literal tabs to spaces in an echo command.
The pilot found no reliability gain from the default gate on those tasks.

The useful question was *what would have failed on the broken submissions?*
We replayed two examples against the archived solutions. Exact comparisons
under the relevant conditions caught all eight misses and passed the other
16 relevant solutions. We chose those examples after seeing the failures.
Whether they help agents on new tasks remains an open question.

You can run the narrow-terminal check from this checkout.

```bash
uv run hypragent live --target cli-version --json
```

The target sets `COLUMNS=9` and `FORCE_COLOR=1` and expects one plain line,
including its final newline. The result also names a gap in the evidence.
Running here leaves installation in a separate environment untested.

Choose that level of precision deliberately. A script consuming plain text
can depend on every byte. A JSON consumer may only need a field and its
type. In that case, let harmless changes to spacing and key order pass.
The [live target examples](practices/live-validation.md#check-the-actual-cli-output) show both.

In a [second experiment](../evals/reports/history-05892f3/README.md),
both groups had the same example. Running it automatically after public
checks showed no clear advantage. All nine incorrect submissions passed
the example on replay. That experiment tested automatic execution when
an example was already visible. The [billing case](practices/testing.md)
shows why choosing *what to observe* is a separate design decision.

## Add by subtracting

When adopting a size limit, record existing exceptions so unrelated work
can continue. After splitting a large module, tighten the baseline so the
next small edit can't quietly spend the space you recovered.

Apply the same scrutiny to the checks themselves. If a test breaks whenever
a helper is renamed, try breaking the public behavior instead. Keep the
test that catches the real regression. Delete redundant assertions, retire
workarounds when the upstream fix lands and remove instructions that merely
repeat a command's help text. Each leaves less for the next contributor to
reconcile before making a change.
