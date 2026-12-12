"""Post-hoc smoke scenarios. Kept out of the original trial and primary scores."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from hypragent_evals.evaluator import snapshot
from hypragent_evals.sandbox import ROOT, cache, shell
from hypragent_evals.trials import read


def probe(row):
    folder = root / row["id"]
    extra = ROOT / "experiments" / (row["task"] + ".toml")
    if not extra.exists() or not (folder / "score.json").exists():
        return
    with TemporaryDirectory() as tmp:
        target = Path(tmp)
        cache(target)
        snapshot(folder / "solution", target / "ws")
        manifest = target / "ws/pyproject.toml"
        raw = manifest.read_text().partition("[tool.hypragent]")[0]
        manifest.write_text(
            raw + "\n" + (ROOT / "fixtures/policy.toml").read_text() + extra.read_text()
        )
        result = shell(
            target,
            "uv sync --locked >/tmp/sync.log 2>&1 && hypragent live --json",
            True,
        )
        data = json.loads(result.stdout)
        if len(data["targets"]) != 2 or not data["targets"][0]["ok"]:
            raise RuntimeError(result.stdout)
        return dict(
            id=row["id"],
            task=row["task"],
            new_target=data["targets"][1]["ok"],
            accepted=read(folder / "score.json")["acceptance"]["ok"],
        )


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    with ThreadPoolExecutor(4) as pool:
        checks = list(filter(None, pool.map(probe, read(root / "plan.json")["rows"])))
    (root / "posthoc.json").write_text(json.dumps(checks, indent=2) + "\n")
    print(
        len(checks),
        "tested",
        sum(not r["new_target"] for r in checks),
        "flagged",
        sum(r["new_target"] != r["accepted"] for r in checks),
        "disagreements",
    )
