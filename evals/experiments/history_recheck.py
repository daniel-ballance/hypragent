"""Replay additional scenarios against archived submissions without changing scores."""

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from hypragent_evals import history
from hypragent_evals.trials import read, verify_inputs

# Keep the original stdout contract and exercise a second input in the same driver.
# Failures need an explicit marker so a broken sandbox cannot count as detection.
SCENARIOS = {
    "usage": """
const payload = { content: "hello", status: "ok", usage: [] };
const { message } = await import("./src/message.ts");
if (Object.hasOwn(message(payload), "usage")) {
  throw new Error("Unexpected billing record for a JSON array");
}
""",
    "cleanup": r"""
draft = "# Release notes\n; Please enter the commit message for your changes.\n; comment"
if cleanup_git_message(draft, comment_prefix="auto", cleanup_mode="strip") != "# Release notes":
    raise ValueError("Wrong prefix for a Git template without a scissors line")
""",
}
MARKERS = {
    "usage": "Unexpected billing record for a JSON array",
    "cleanup": "Wrong prefix for a Git template without a scissors line",
}


def probe(source, task):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "cache").mkdir()
        ws = folder / "ws"
        shutil.copytree(source / "src", ws / "src")
        history.install_check(ws, task, "probe")
        with next(ws.glob("probe.*")).open("a") as driver:
            driver.write(SCENARIOS[task])
        result = history.live(folder, task, 45)
        if result.returncode and MARKERS[task] not in result.stdout:
            raise RuntimeError(result.stdout)
        return result.returncode == 0


def replay(root, row):
    folder = root / row["id"]
    return dict(
        id=row["id"],
        task=row["task"],
        original=read(folder / "replay.json")["ok"],
        extended=probe(folder / "solution", row["task"]),
        accepted=read(folder / "score.json")["acceptance"]["ok"],
    )


def observations(root, row):
    events = [
        json.loads(line)
        for line in (root / row["id"] / "events.jsonl").read_text().splitlines()
    ]
    checks = [e for e in events if e["command"] == "--check"]
    return dict(
        id=row["id"],
        example_mentioned=any("make example" in e["command"] for e in events),
        last_check_passed=bool(checks) and checks[-1]["code"] == 0,
        automatic_pass=any(
            "PASS example via hypragent live" in e["output"] for e in checks
        ),
        automatic_failure=any(
            "FAIL example via hypragent live" in e["output"] for e in checks
        ),
    )


def main(root):
    verify_inputs(root)
    plan = read(root / "plan.json")["rows"]
    observed = [observations(root, row) for row in plan]
    (root / "observations.json").write_text(json.dumps(observed, indent=2) + "\n")
    rows = [r for r in plan if r["task"] in SCENARIOS]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda row: replay(root, row), rows))
    (root / "posthoc.json").write_text(json.dumps(results, indent=2) + "\n")
    print(
        len(results),
        "tested",
        sum(not r["extended"] and not r["accepted"] for r in results),
        "misses caught",
        sum(not r["extended"] and r["accepted"] for r in results),
        "additional flags on accepted code",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
