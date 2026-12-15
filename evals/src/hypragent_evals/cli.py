"""Driver for paired coding trials. Model sessions are launched by the host."""

import argparse
import json
from pathlib import Path

from . import evaluator, history, report, sandbox, trials


def dispatch(root):
    plan = trials.read(root / "plan.json")
    if "tool" in plan:
        trials.verify_inputs(root)
    for row in plan["rows"]:
        folder = root / row["id"]
        if (folder / "started").exists() or (folder / "nonresponse.json").exists():
            continue
        if not (folder / "run").is_file():
            trials.start(root, row)
        model = plan["config"]["models"][row["model"]]
        verify = (
            "Verify via launcher --check. "
            if plan["config"].get("suite") == "history"
            else ""
        )
        task = (
            f"Solve the assigned task via {folder.resolve()}/run ONLY. "
            "Execute it with no arguments for prompt and project instructions, then pass it one shell string per call (or - for stdin) for ALL reads, edits and tests. "
            f"Ignore host checkout, no outside access. {plan['config']['seconds'] / 60:g} minutes. "
            f"{verify}Finish with launcher --submit complete or --submit incomplete. Reply only ID and status."
        )
        print(
            json.dumps(
                dict(
                    title="Trial " + row["id"],
                    target=dict(
                        providerInstanceId=model["provider"],
                        model=model["model"],
                        options=model["options"],
                    ),
                    task=task,
                )
            ),
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser(
        "prepare", help="Cache dependencies and install the selected checkout"
    ).add_argument("source", type=Path)
    sub.add_parser(
        "calibrate",
        help="Check original, partial and reference solutions for each historical task",
    )
    plan = sub.add_parser("plan", help="Write a new seeded assignment schedule")
    plan.add_argument("root", type=Path)
    plan.add_argument("--suite", choices=["pilot", "history"], default="pilot")
    for action, help_text in [
        (
            "dispatch",
            "Create workspaces and emit one T3 task per unstarted session as JSON Lines",
        ),
        ("evaluate", "Build submitted projects and run hidden behavioral checks"),
        ("replay", "Replay the same suite policy on both arms"),
        ("report", "Write summary.json and trials.csv"),
        ("review", "Export masked source and test diffs for review"),
    ]:
        sub.add_parser(action, help=help_text).add_argument("root", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        sandbox.prepare(args.source.resolve())
        return
    if args.action == "calibrate":
        history.calibrate()
        return
    if args.action == "plan":
        trials.plan(args.root.resolve(), args.suite)
        return
    if args.action in {"evaluate", "replay", "review"}:
        trials.verify_inputs(args.root)
    actions = dict(
        dispatch=dispatch,
        evaluate=evaluator.evaluate,
        replay=evaluator.replay,
        review=report.review,
        report=report.report,
    )
    data = actions[args.action](args.root.resolve())
    if data is not None:
        print(json.dumps(data, indent=2))
