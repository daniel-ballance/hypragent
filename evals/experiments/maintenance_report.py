"""Export masked maintenance reviews and report paired outcomes after grading."""

import argparse
import csv
import json
import random
import shutil
from pathlib import Path
from statistics import median

from hypragent_evals import maintenance as study
from hypragent_evals.trials import digest, read, write


def mask(root, plan):
    final = [r for r in plan["rows"] if r["stage"] == 5]
    random.Random(plan["config"]["seed"] + 1).shuffle(final)
    masked = root / "masked"
    masked.mkdir()
    key = {}
    for n, row in enumerate(final, 1):
        case = f"{n:02}"
        key[case] = row["id"]
        for label, trial in [("before", row["parent"]), ("after", row["id"])]:
            source = root / trial / "solution"
            for name in ("src", "tests"):
                shutil.copytree(source / name, masked / case / label / name)
    write(root / "key.json", key)


def verify(root):
    plan = study.frozen(root)
    config = plan["config"]
    expected = {
        (model, repeat, arm, stage)
        for model in config["models"]
        for repeat in range(1, config["repetitions"] + 1)
        for arm in ("control", "treatment")
        for stage in range(1, 6)
    }
    parents = {}
    for index, row in enumerate(plan["rows"], 1):
        folder = root / row["id"]
        key = row["model"], row["repeat"], row["arm"]
        entry = (*key, row["stage"])
        if row["id"] != f"{index:03}" or entry not in expected:
            raise ValueError(f"Unexpected assignment at {folder}")
        expected.remove(entry)
        if row["parent"] != parents.get(key) or (*key, row["stage"] - 1) in expected:
            raise ValueError(f"Wrong history for {folder}")
        parents[key] = row["id"]
        if digest(folder / "solution") != read(folder / "seal.json")["digest"]:
            raise ValueError(f"Changed submission in {folder}")
        if not (folder / "score.json").is_file():
            raise ValueError(f"Ungraded submission in {folder}")
    if expected:
        raise ValueError("Incomplete study plan")
    return plan


def observation(root, row, cases):
    folder = root / row["id"]
    seal = read(folder / "seal.json")
    score = read(folder / "score.json")
    log = folder / "events.jsonl"
    events = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    checks = [e for e in events if e["command"].strip() == "make check"]
    failed_cases = [k for k, v in score.get("cases", {}).items() if v]
    submission = folder / "submission.json"
    seconds = read(submission)["seconds"] if submission.exists() else None
    return dict(
        **row,
        case=cases.get(row["id"]),
        claim=seal["claim"],
        seconds=seconds,
        carried=seal["carried"],
        fixed_edits=" ".join(seal["edited"]),
        setup_failed=(folder / "setup.log").exists(),
        checks=len(checks),
        last_check_pass=checks[-1]["code"] == 0 if checks else None,
        boundary_messages=sum(
            "hygiene:forbid-import" in ev["output"] or "must not import" in ev["output"]
            for ev in events
        ),
        build=score.get("build"),
        regression=score.get("regression"),
        cases=len(score.get("cases", {})),
        failed_cases=" ".join(failed_cases),
        passed=score["passed"],
        snapshot=seal["digest"],
    )


def summarize(rows):
    groups = {}
    for row in rows:
        if row["stage"] == 5:
            pair = groups.setdefault((row["model"], row["repeat"]), {})
            if row["arm"] in pair:
                raise ValueError("Duplicate final assignment")
            pair[row["arm"]] = row
    outcomes = {"both": 0, "control_only": 0, "treatment_only": 0, "neither": 0}
    deltas = []
    for pair in groups.values():
        c, t = pair["control"], pair["treatment"]
        if c["passed"] and t["passed"]:
            outcomes["both"] += 1
            deltas.append(t["seconds"] - c["seconds"])
        elif c["passed"]:
            outcomes["control_only"] += 1
        elif t["passed"]:
            outcomes["treatment_only"] += 1
        else:
            outcomes["neither"] += 1
    summary = dict(
        final_pairs=outcomes,
        paired_final_median_seconds_treatment_minus_control=round(median(deltas), 2)
        if deltas
        else None,
        cost_usd=None,
    )
    for arm in ["control", "treatment"]:
        subset = [r for r in rows if r["arm"] == arm]
        rounds = []
        for stage in range(1, 6):
            stage_rows = [r for r in subset if r["stage"] == stage]
            times = [r["seconds"] for r in stage_rows if r["seconds"] is not None]
            rounds.append(
                dict(
                    stage=stage,
                    assigned=len(stage_rows),
                    passed=sum(r["passed"] for r in stage_rows),
                    nonresponses=sum(r["claim"] == "nonresponse" for r in stage_rows),
                    timeouts=sum(r["claim"] == "timeout" for r in stage_rows),
                    measured_seconds=round(sum(times), 2),
                    median_seconds=round(median(times), 2) if times else None,
                )
            )
        summary[arm] = dict(
            rounds=rounds,
            measured_seconds=round(
                sum(r["seconds"] for r in subset if r["seconds"] is not None), 2
            ),
            boundary_messages=sum(r["boundary_messages"] for r in subset),
            false_completions=[
                r["id"] for r in subset if not r["passed"] and r["claim"] == "complete"
            ],
            failed_after_public_pass=[
                r["id"] for r in subset if not r["passed"] and r["last_check_pass"]
            ],
        )
    return summary


def report(root, plan, output):
    cases = {trial: case for case, trial in read(root / "key.json").items()}
    if set(cases) != {r["id"] for r in plan["rows"] if r["stage"] == 5}:
        raise ValueError("Review key does not match the final round")
    rows = [observation(root, row, cases) for row in plan["rows"]]
    summary = summarize(rows)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "trials.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    write(output / "summary.json", summary)
    write(output / "plan.json", plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["mask", "report"])
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    plan = verify(args.root)
    if args.action == "mask":
        mask(args.root, plan)
    elif args.output is not None:
        report(args.root, plan, args.output)
    else:
        parser.error("report requires an output directory")


if __name__ == "__main__":
    main()
