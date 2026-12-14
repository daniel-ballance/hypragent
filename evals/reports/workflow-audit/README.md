# Developer workflow audit · 14 December 2026

The most valuable question Hypragent can answer at handoff is **which
requested behavior ran, what happened, and what is still untested?** A
developer should be able to check that answer from a terminal, CI, or an
agent session with the same project configuration.

The [pilot](../pilot/README.md) is the reason to prioritize this. All 57
submissions passed a replay of the gate, including eight that failed the
independent acceptance checks. Two examples designed after reviewing those
failures detected all eight in replay. The pilot covered five Python tasks.
Whether selecting the right example during development improves first-pass
acceptance is still an open question.

## What the audit exercised

I started from `8b776a3` and ran the CLI in this checkout and from a wheel
installed in a separate uv tool directory on Linux. I used disposable projects
for adoption, broken inputs and generated starters. No model sessions or
hosted CI jobs ran.

- The baseline gate passed 249 tests. The JSON for that run used 91,846 bytes,
  including 79,320 characters of pytest output. Most of that text was a list
  of passing test durations.
- In one run of the revised gate, the compact result used 2,385 bytes and
  the full report used 102,785 bytes. Both came from the same 281-test
  execution. This measures output volume. It says nothing about model cost
  or task accuracy. Stage 2 skipped because the repo has no verification specs.
- In a generated Python and Svelte checkout with `source_dirs = ["."]`, a
  source scan returned the same ten files before and after pruning ignored
  directories. The median of five warm in-process scans fell from 125 ms to
  0.16 ms. This timing excludes CLI startup and the checks themselves.
- The [evaluation harness](../../README.md) passed 17 tests. Calibration
  matched the expected outcomes for the old and fixed versions of all ten
  historical cases. Calibration tests the benchmark's ability to discriminate
  between known versions. It does not measure how often an agent fixes a bug.

To measure both output sizes again from the repository root, use one run
and keep the report outside the checkout.

```bash
out=$(mktemp -d)
uv run hypragent gate --full --require-live cli-version --require-live missing-project \
  --compact --report "$out/full.json" > "$out/compact.json"
wc -c "$out/compact.json" "$out/full.json"
```

### Deliberately broken examples

| Probe | Observed behavior | Regression protection |
| --- | --- | --- |
| Return `{"status":"failed","old":{"status":"ok"}}` | The starter substring check passed. | The new JSON assertion reports `/status`. New API starters compare their entire fixed health response, which also works on the fallback CI revision. |
| Add a debug line before a JSON object, or repeat a key | Both outputs satisfied the old text match. | A structured check requires one UTF-8 document and rejects duplicate keys at every depth. |
| Name targets `health`, `health!` and `health-2` | Two targets wrote the same log. | Each target gets a distinct path, including on a focused rerun. |
| Give a spec a malformed covered path | The gate lost step evidence and stopped even with `--no-fail-fast`. | The failure belongs to `verify`. Later steps run when requested. |
| Omit or disable a named scenario | Other checks could still produce a successful full gate. | A caller using `--require-live` gets an error before setup. The caller still needs to review what that target asserts. |

The [live tests](../../../tests/test_live.py) exercise real processes and
loopback HTTP. The [gate tests](../../../tests/test_gate.py) check the
preview, execution, errors, output limits and log references.

### Installed starter matrix

For each generated project, `init --ci` and the full gate passed. The
preview matched the ordered commands and skips. I also ran the full gate
using the source of the fallback revision selected by the wheel. This
checks config compatibility locally. It does not exercise GitHub Actions.

| Starter | Live evidence | Important gap |
| --- | --- | --- |
| Python CLI | Narrow, forced-color version command | No exercise of future subcommands |
| TypeScript CLI | Node invokes the built version command | No installation through the package's bin mapping |
| Python API | Loopback health response | No business endpoint |
| TypeScript API | Built server's loopback health response | No performance budget |
| Python API with Svelte | API health, plus separate web tests and build | No browser interaction with the API |
| Python with PyO3 | Stage 1 imports the extension and runs Cargo tests | No live scenario or wheel portability check |

## What to prioritize next

1. **Test whether examples improve agent outcomes.** Freeze the
   [historical tasks](../../history/tasks.toml) and run the paired experiment
   already supported by the harness. Both arms have access to the probe.
   Treatment automatically runs it after public checks. Report paired
   acceptance, false completion claims, missing submissions and elapsed time.
   Review the differing pairs using the [masked rubric](../../RUBRIC.md).
   This isolates automatic execution of the example. Testing compact feedback
   would need its own experiment with identical checks in both arms.
2. **Make adoption incremental.** On a minimal, locked Python project the
   default gate stopped at VS Code parity before exercising application code.
   A dry run proposed one manifest update and eight new files. Also, running
   `hooks check` and `vscode check` inside a generated Python package reported
   missing files that passed at the root. Give existing projects a way to run
   their own checks and one live example without adopting editor or hook policy.
   Test root and nested invocation, and ensure a nested project never changes
   a parent's hook configuration.
3. **Separate lock coverage from reproducibility.** Raising the generated
   API's FastAPI requirement to `>=1000.0` left Stage 0 green because the
   package name was still locked. `uv lock --check --offline` rejected the
   same checkout. Keep the name audit and test a frozen gate that rejects
   stale locks before any auto-sync. Include pnpm workspaces and assert that
   manifests and locks stay byte-identical.
4. **Bound unattended runs and preserve evidence.** The
   [shell runner](../../../src/hypragent/gate.py) and
   [performance probes](../../../src/hypragent/perf.py) capture full output
   and lack execution deadlines. Compact mode reduces what the agent reads.
   Test a hanging child, a verbose failure and two concurrent runs. Require
   bounded memory, cleanup of run-owned children, and distinct live logs that
   still match each saved gate report.
5. **Make language coverage explicit.** A static `import React from "react"`
   triggered a forbidden-import rule. Literal `import("react")` and
   `require("react")` in the same TypeScript file passed. The current
   [scanner](../../../src/hypragent/boundaries.py) covers static imports and
   re-exports. Before expanding it, test comments, aliases, type imports,
   nested workspaces and similarly named modules against a parser. Keep
   false positives visible alongside newly caught violations.
