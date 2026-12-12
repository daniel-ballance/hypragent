"""Compute paired, submission-level and assigned-session outcomes separately."""

import csv
import difflib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from . import history
from .sandbox import ROOT
from .trials import oracle_hash, read, write

ARMS = ("control", "treatment")


def submitted(root, row):
    folder = root / row["id"]
    if (folder / "nonresponse.json").is_file():
        if (folder / "submission.json").exists():
            raise ValueError(f"Conflicting trial state at {folder}")
        return dict(**row, claim="nonresponse", passed=None)
    if not (folder / "score.json").exists():
        raise ValueError(f"Trial {row['id']} has no score or nonresponse record")
    result = read(folder / "score.json")
    if result["oracle"] != oracle_hash(row["task"]):
        raise ValueError("Acceptance suite changed. Re-evaluate in a separate run.")
    sub = read(folder / "submission.json")
    acceptance = result.get("acceptance", {}).get("ok")
    regression = result.get("regression", {}).get("ok")
    architecture = result.get("architecture", {}).get("ok")
    passed = bool(
        result["build"] is not False
        and acceptance
        and regression
        and (row["task"] not in history.TASKS or architecture is True)
        and sub["claim"] != "timeout"
    )
    replay = folder / "replay.json"
    usage = folder / "usage.json"
    events = [
        json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()
    ]
    stats = read(usage) if usage.exists() else {}
    return dict(
        **row,
        **sub,
        build=result["build"],
        acceptance=acceptance,
        architecture=architecture,
        regression=regression,
        passed=passed,
        false_green=sub["claim"] == "complete" and not passed,
        commands=len(events),
        replay=read(replay)["ok"] if replay.exists() else None,
        tokens=stats.get("tokens"),
        cost_usd=stats.get("cost_usd"),
    )


def pairs(rows):
    by_key = defaultdict(dict)
    for row in rows:
        key = row["model"], row["task"], row["repeat"]
        if row["arm"] in by_key[key]:
            raise ValueError("Duplicate arm in pair")
        if row["passed"] is not None:
            by_key[key][row["arm"]] = row
    return [
        (p["control"], p["treatment"]) for p in by_key.values() if set(p) == set(ARMS)
    ]


def aggregate(rows):
    matched = pairs(rows)
    counts = Counter((c["passed"], t["passed"]) for c, t in matched)
    diffs = [t["seconds"] - c["seconds"] for c, t in matched]
    result = dict(
        matched=len(matched),
        both=counts[True, True],
        neither=counts[False, False],
        control_only=counts[True, False],
        treatment_only=counts[False, True],
        median_paired_extra_seconds=round(median(diffs), 2) if diffs else None,
    )
    for i, arm in enumerate(ARMS):
        assigned = [r for r in rows if r["arm"] == arm]
        sub = [r for r in assigned if r["passed"] is not None]
        result[arm] = dict(
            assigned=len(assigned),
            submissions=len(sub),
            passed=sum(r["passed"] for r in sub),
            paired_passed=sum(p[i]["passed"] for p in matched),
            architecture_failures=sum(r.get("architecture") is False for r in sub),
            claims=sum(r["claim"] == "complete" for r in sub),
            false_greens=sum(r["false_green"] for r in sub),
            regressions=sum(r["regression"] is False for r in sub),
            gate_passes=sum(r["replay"] is True for r in sub),
            gate_misses=sum(r["replay"] is True and not r["passed"] for r in sub),
            median_seconds=round(median(r["seconds"] for r in sub), 1) if sub else None,
        )
    return result


def report(root):
    plan = read(root / "plan.json")
    rows = [submitted(root, r) for r in plan["rows"]]
    data = aggregate(rows)
    for dimension in ("model", "task"):
        data[dimension] = {
            name: aggregate([r for r in rows if r[dimension] == name])
            for name in plan["config"][dimension + "s"]
        }
    (root / "summary.json").write_text(json.dumps(data, indent=2) + "\n")
    with (root / "trials.csv").open("w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(dict.fromkeys(k for r in rows for k in r)),
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    return data


def review(root):
    """Export anonymized implementation and test diffs, separate from the key."""
    plan = read(root / "plan.json")
    rows = [r for r in plan["rows"] if (root / r["id"] / "solution").exists()]
    random.Random(plan["config"]["seed"] + 1).shuffle(rows)
    target = root / "review"
    target.mkdir()
    with TemporaryDirectory() as tmp:
        _write_reviews(root, plan, rows, target, Path(tmp))


def _write_reviews(root, plan, rows, target, tmp):
    key = {}
    for i, row in enumerate(rows, 1):
        name = f"case-{i:02}"
        key[name] = row["id"]
        before = ROOT / "fixtures/relay"
        if row["task"] in history.TASKS:
            before = tmp / row["task"]
            if not before.exists():
                history.sources(before, row["task"])
        after = root / row["id"] / "solution"
        files = {
            p.relative_to(d)
            for d in (before, after)
            for base in ("src", "tests")
            for p in (d / base).rglob("*")
            if p.suffix in {".py", ".rs", ".ts"} and p.is_file()
        }

        def lines(p):
            return p.read_text().splitlines(True) if p.exists() else []

        patch = []
        for file in sorted(files):
            patch.extend(
                difflib.unified_diff(
                    lines(before / file),
                    lines(after / file),
                    "a/" + str(file),
                    "b/" + str(file),
                )
            )
        (target / f"{name}.diff").write_text(
            plan["prompts"][row["task"]] + "\n" + "".join(patch)
        )
    write(root / "review-key.json", key)
