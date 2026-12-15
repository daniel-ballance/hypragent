"""Offline checks against small, pinned subsets of two public repositories."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from hypragent_evals import sandbox
from hypragent_evals.trials import digest

DOMAIN = "src/agent_core/domain/"
RENEWALS = DOMAIN + "renewals.py"
HOST = "shared/host.ts"
EARLY = "pi-packages/899a9df69dbea6e4a6be7ff25e16c233087497de"
LATE = "pi-packages/99b5268de6485310d09af4ec49f5bc6115a131cd"
FRAMEWORK = "agent-framework/014a086cdd901691f07f02c3a7df66371befa399"
PINS = {
    EARLY: "32f690a56c7a92ce451840383a026bb1de739fccf15cae4e0ebbc1542da81ff6",
    LATE: "6075f70588e3bd7d0ec82a0580e7e38eaf0c45802c768ffd4abbb520b0b29668",
    FRAMEWORK: "be5d1f0bd84dbffc3e19c97c6e6609439e68eec49d32dc07918e1294659c294a",
}

PYTHON = """
from datetime import timedelta
from agent_core.domain.contracts import TODAY, Contract
from agent_core.domain.renewals import review, prepare
row = Contract(id="a", supplier="Example", owner="A", annual=74999,
               renewal=TODAY + timedelta(days=16), notice=15, version=7)
assert review(row).due and "Example" in prepare(row, 7)
print("ordinary passed", flush=True)
for days, expected in [(-1, False), (0, True), (30, True), (31, False)]:
    candidate = row.model_copy(update={"renewal": TODAY + timedelta(days=days+15)})
    assert review(candidate).due is expected, f"deadline {days}"
for change, version in [({}, 6), ({"owner":None}, 7), ({"annual":75000}, 7), ({"number":1}, 7)]:
    try:
        prepare(row.model_copy(update=change), version)
    except ValueError:
        continue
    raise AssertionError(change)
print("edges passed")
"""
TYPESCRIPT = """
import assert from "node:assert/strict";
import * as host from "./shared/host.ts";
const env = {T3_MCP_URL:"test"};
function register(environment, duplicatesT3, exposure) {
  const seen = [];
  const tool = Object.freeze({exposure});
  const platform = host.registerHostAware({registerTool(t){ seen.push(t) }},
      tool, {env: environment, duplicatesT3});
  assert.equal(platform, environment.T3_MCP_URL ? "t3" : "cli");
  assert.equal(seen.length, 1);
  return seen[0].exposure;
}
assert.equal(register(env, true, "direct"), "deferred");
console.log("ordinary passed");
assert.equal(register({}, true, "direct"), "direct");
assert.equal(register(env, false, "direct"), "direct");
assert.equal(register(env, true, "hidden"), "hidden", "hidden tool changed");
"""
DISCOVERY = """
const args = ["--mode", "rpc", "--no-session", "--offline"];
const marker = {T3CODE_HOME:"test"};
assert.equal(host.isT3CommandDiscovery(marker, args), true);
assert.equal(host.isT3CommandDiscovery({}, args), false);
assert.equal(host.isT3CommandDiscovery({...marker, ...env}, args), false);
assert.equal(host.isT3CommandDiscovery(marker, args.slice(0,-1)), false);
"""


def inputs(root, revision, fetch):
    repo, sha = revision.split("/")
    files = (
        ["pyproject.toml", RENEWALS, DOMAIN + "contracts.py"]
        if revision == FRAMEWORK
        else [HOST]
    )
    for name in files:
        path = root / revision / name
        if fetch and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = (
                f"https://raw.githubusercontent.com/daniel-ballance/{repo}/{sha}/{name}"
            )
            with urlopen(url, timeout=30) as response, path.open("xb") as out:
                out.write(response.read())
    return files


def hygiene(folder, expected):
    result = sandbox.shell(folder, "hypragent hygiene --json", treatment=True)
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if [d["rule"] for d in diagnostics] != expected or bool(result.returncode) != bool(
        expected
    ):
        raise RuntimeError(result.stdout)


def exercise(folder, revision):
    ws = folder / "ws"
    if revision == FRAMEWORK:
        path = ws / RENEWALS
        runtime, command = "python", "PYTHONPATH=src:/deps python -BS probe.py"
        (ws / "probe.py").write_text(PYTHON)
        before, after, error = "0 <= days", "0 < days", "AssertionError: deadline 0"
        hygiene(folder, [])
        original = path.read_text()
        path.write_text("import fastapi\n" + original)
        hygiene(folder, ["hygiene:forbid-import"])
        path.write_text(original)
    else:
        path = ws / HOST
        runtime, command = "typescript", "node probe.mts"
        checks = TYPESCRIPT + (DISCOVERY if revision == LATE else "")
        (ws / "probe.mts").write_text(checks + '\nconsole.log("edges passed");\n')
        before, after, error = (
            ' && tool.exposure !== "hidden"',
            "",
            "AssertionError [ERR_ASSERTION]: hidden tool changed",
        )
    result = sandbox.shell(folder, command, runtime=runtime)
    if result.returncode or "edges passed" not in result.stdout:
        raise RuntimeError(result.stdout)
    source = path.read_text()
    if source.count(before) != 1:
        raise ValueError(f"Stale mutation in {path}")
    path.write_text(source.replace(before, after))
    if revision == FRAMEWORK:
        hygiene(folder, [])
    result = sandbox.shell(folder, command, runtime=runtime)
    if (
        result.returncode != 1
        or "ordinary passed" not in result.stdout
        or error not in result.stdout
    ):
        raise RuntimeError(result.stdout)
    return error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--fetch", action="store_true", help="Download missing inputs from GitHub"
    )
    args = parser.parse_args()
    for revision, expected in PINS.items():
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "cache").mkdir()
            ws = folder / "ws"
            for name in inputs(args.root, revision, args.fetch):
                (ws / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(args.root / revision / name, ws / name)
            if digest(ws) != expected:
                raise ValueError(f"Unexpected inputs for {revision}")
            print(revision, "passed, mutation caught at", exercise(folder, revision))


if __name__ == "__main__":
    main()
