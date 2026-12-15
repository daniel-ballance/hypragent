"""Run one round at a time. Model sessions are launched by the host."""

import argparse
from pathlib import Path

from hypragent_evals import maintenance as study

parser = argparse.ArgumentParser()
parser.add_argument("action", choices=["plan", "start", "grade"])
parser.add_argument("root", type=Path)
parser.add_argument("stage", type=int, nargs="?")
args = parser.parse_args()
root = args.root.resolve()
if args.action == "plan":
    study.plan(root)
else:
    study.batch(
        root, args.stage, study.start if args.action == "start" else study.evaluate
    )
