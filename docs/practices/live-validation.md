# Live validation

Pick the point where a user would notice the failure. A unit test can show
that the renderer returned the right string. The installed command tells
you whether the entry point, output stream and terminal settings preserve it.

| Promise | Exercise | What still needs a different check |
| --- | --- | --- |
| An installed CLI can feed a script | Install a fresh build, capture both streams and the exit code | Interactive key handling in a terminal |
| A client can load a new response | Send a request over loopback and parse it with the client | Rendering, navigation and recovery in a browser |
| A form stays usable with the keyboard open | Enter text on the intended device and inspect the focused field | Other devices, rotation and accessibility settings |

Choose a short, repeatable scenario for CI. Explore interruptions, resizing
and recovery separately. Inspect the captured output or screenshot before
claiming success. Give each run its own ports, profiles and scratch paths.
Clean up only resources that run created.

Use `uncovered_layers` on a live target to record important omissions.
For example, [this repository](../../pyproject.toml) runs the version
command from the checkout. Its report explicitly leaves isolated installation
open. A tier label describes the chosen environment. It cannot fill that gap.

## Check the actual CLI output

Add live targets to `pyproject.toml` and run `hypragent live --json`. For
the fictional `relay` CLI, these check a narrow terminal, a rejected request
and a completed job. Adapt the command and expected values to your project.

```toml
[[tool.hypragent.live.targets]]
name = "version-narrow"
kind = "cli"
command = ["uv", "run", "relay", "version"]
env = { COLUMNS = "9", FORCE_COLOR = "1" }
expect_stdout_exact = "relay 0.1.0\n"

[[tool.hypragent.live.targets]]
name = "reject-bad-input"
kind = "cli"
command = ["uv", "run", "relay", "--invalid"]
expect_exit_code = 2
expect_stdout_exact = ""
expect_stderr = "--invalid"
forbid_stderr = ["Traceback"]

[[tool.hypragent.live.targets]]
name = "job-complete"
kind = "cli"
command = ["uv", "run", "relay", "status", "--json"]
expect_json_contains = { ok = true, job = { state = "complete" } }
```

- Commands default to exit code zero. Timeouts, signals and startup failures
  always fail. Environment overrides apply to one target and use string values.
- `expect_stdout` and `expect_stderr` look for substrings. The `_exact` fields
  compare UTF-8 bytes, including tabs, color escapes and trailing newlines.
  Choose one mode per stream. Use `forbid_stdout` or `forbid_stderr` to reject
  any listed string. Keep secrets out of checked-in targets and command logs.
- `expect_json_contains` requires one UTF-8 JSON object with the specified
  fields. Extra object keys are allowed at every depth. Array length and
  order must match. Booleans differ from numbers. Duplicate keys, NaN,
  Infinity and stray output fail. A mismatch identifies the field by JSON
  Pointer, such as `/job/state`. Choose this mode instead of either stdout
  text assertion when whitespace or key order can vary.
- API and web targets use `expect_status` and apply stdout rules to the response
  body. An exact, JSON or forbidden-string check fails if the body exceeds
  1,000,000 bytes. Exit and stderr checks apply to commands and CLIs.

## Keep the evidence from the same run

Each live invocation creates a private `.hypragent/live/run-*/` directory
for logs, `{artifacts_dir}` and its report. Follow the paths in each saved
gate result. The base `report.json` points to the most recently published
evidence and can change during another run. Use a distinct `--report` path
per gate. Archive or remove old run directories according to your retention
policy. Logs can contain sensitive output.
