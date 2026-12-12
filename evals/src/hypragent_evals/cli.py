"""Driver for the paired pilot. Model sessions are launched by the host."""

import argparse
import json
from pathlib import Path

from . import evaluator, report, sandbox, trials


def dispatch(root):
    plan = trials.read(root / "plan.json")
    for row in plan["rows"]:
        folder = root / row["id"]
        if (folder / "started").exists() or (folder / "nonresponse.json").exists():
            continue
        if not (folder / "run").is_file():
            trials.start(root, row)
        model = plan["config"]["models"][row["model"]]
        task = (
            f"Solve the assigned task via {folder.resolve()}/run ONLY. "
            "Execute it with no arguments for prompt and project instructions, then pass it one shell string per call (or - for stdin) for ALL reads, edits and tests. "
            f"Ignore host checkout, no outside access. {plan['config']['seconds'] / 60:g} minutes. "
            "Finish with launcher --submit complete or --submit incomplete. Reply only ID and status."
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
    for action, help_text in [
        ("plan", "Write a new seeded assignment schedule"),
        (
            "dispatch",
            "Create workspaces and emit one T3 task per unstarted session as JSON Lines",
        ),
        ("evaluate", "Build submitted projects and run hidden behavioral checks"),
        ("replay", "Run identical full gates as a secondary comparison"),
        ("report", "Write summary.json and trials.csv"),
        ("review", "Export masked source and test diffs for review"),
    ]:
        sub.add_parser(action, help=help_text).add_argument("root", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        sandbox.prepare(args.source.resolve())
        return
    actions = dict(
        plan=trials.plan,
        dispatch=dispatch,
        evaluate=evaluator.evaluate,
        replay=evaluator.replay,
        review=report.review,
        report=report.report,
    )
    data = actions[args.action](args.root.resolve())
    if data is not None:
        print(json.dumps(data, indent=2))
