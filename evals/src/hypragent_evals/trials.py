"""Seed, run and seal independent trials."""

import hashlib
import itertools
import json
import random
import shlex
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import history
from .sandbox import LOCAL, ROOT, provision, shell


def write(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def read(path):
    return json.loads(path.read_text())


def schedule(config):
    rng = random.Random(config["seed"])
    rows = []
    for model, task, repeat in itertools.product(
        config["models"], config["tasks"], range(1, config["repetitions"] + 1)
    ):
        for arm in ("control", "treatment"):
            rows.append(dict(model=model, task=task, repeat=repeat, arm=arm))
    rng.shuffle(rows)
    return [dict(id=f"{i:02}", **row) for i, row in enumerate(rows, 1)]


def digest(folder):
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not {
            ".venv",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
            ".git",
            "build",
            "dist",
        }.intersection(p.relative_to(folder).parts):
            h.update(
                str(p.relative_to(folder)).encode()
                + b"\0"
                + hashlib.sha256(p.read_bytes()).digest()
            )
    return h.hexdigest()


def oracle_hash(task):
    if task in history.TASKS:
        return digest(history.CASES)
    return hashlib.sha256((ROOT / "tasks/oracle.py").read_bytes()).hexdigest()


def fingerprints(suite="pilot"):
    package = next((LOCAL / "tool/lib").glob("python*/site-packages/hypragent"))
    if suite == "history":
        cases = digest(history.CASES)
        return dict(
            fixtures=cases,
            tool=digest(package),
            oracle=cases,
            harness=digest(Path(__file__).parent),
        )
    return dict(
        fixtures=digest(ROOT / "fixtures"),
        tool=digest(package),
        oracle=oracle_hash(None),
    )


def verify_inputs(root):
    data = read(root / "plan.json")
    suite = data.get("config", {}).get("suite")
    current = fingerprints(suite) if suite else fingerprints()
    for key, value in current.items():
        if key in data and data[key] != value:
            raise ValueError(f"{key} changed since planning. Create a new experiment.")


def plan(root, suite="pilot"):
    config = tomllib.loads((ROOT / "pilot.toml").read_text())
    if suite == "history":
        config.update(suite=suite, tasks=list(history.TASKS))
        prompts = {task: spec["prompt"] for task, spec in history.TASKS.items()}
    else:
        prompts = {
            t: (ROOT / "tasks" / t / "prompt.md").read_text() for t in config["tasks"]
        }
    root.mkdir(parents=True, exist_ok=True)
    write(
        root / "plan.json",
        dict(
            config=config,
            rows=schedule(config),
            **fingerprints(suite),
            prompts=prompts,
        ),
    )


def start(root, row):
    if row not in read(root / "plan.json")["rows"]:
        raise ValueError("Trial not in plan")
    folder = root / row["id"]
    folder.mkdir()
    if row.get("task") in history.TASKS:
        history.provision(folder, row["task"], row["arm"] == "treatment")
    else:
        provision(folder, row["arm"] == "treatment")
    launcher(folder)


def launcher(folder):
    run = folder / "run"
    run.write_text(
        "#!/bin/sh\nexec "
        + shlex.join(
            [sys.executable, "-m", "hypragent_evals.trials", str(folder.resolve())]
        )
        + ' "$@"\n'
    )
    run.chmod(0o700)


def execute(folder, args):
    plan_data = read(folder.parent / "plan.json")
    row = next(r for r in plan_data["rows"] if r["id"] == folder.name)
    if (folder / "submission.json").exists():
        raise SystemExit("Already submitted.")
    stamp = folder / "started"
    if not stamp.exists():
        write(stamp, time.time())
    elapsed = time.time() - read(stamp)
    remaining = plan_data["config"]["seconds"] - elapsed
    if remaining <= 0:
        write(folder / "submission.json", dict(claim="timeout", seconds=elapsed))
        raise SystemExit("Time expired.") from None
    if args[:1] == ["--submit"]:
        if len(args) != 2 or args[1] not in ("complete", "incomplete"):
            raise SystemExit("Use --submit complete or --submit incomplete")
        write(folder / "submission.json", dict(claim=args[1], seconds=elapsed))
        print("Submitted", folder.name, args[1])
        return
    if not args:
        print(plan_data["prompts"][row["task"]], flush=True)
        command = "cat AGENTS.md; ls -a"
    elif args == ["-"]:
        command = sys.stdin.read()
    elif len(args) == 1:
        command = args[0]
    else:
        raise SystemExit("Pass a single shell string or - for stdin.")
    try:
        runtime = history.TASKS.get(row["task"], {}).get("runtime")
        treatment = row["arm"] == "treatment"
        if plan_data["config"].get("suite") == "maintenance":
            if args == ["--check"]:
                command = "make check"
            proc = shell(folder, command, treatment=True, timeout=remaining)
        elif runtime and args == ["--check"]:
            proc = history.run_checks(folder, row["task"], treatment, remaining)
        else:
            proc = shell(
                folder,
                command,
                treatment and not runtime,
                timeout=remaining,
                runtime=runtime,
            )
    except subprocess.TimeoutExpired:
        write(
            folder / "submission.json",
            dict(claim="timeout", seconds=plan_data["config"]["seconds"]),
        )
        raise SystemExit("Time expired.") from None
    event = dict(
        at=elapsed, command=command, code=proc.returncode, output=proc.stdout[-12000:]
    )
    with (folder / "events.jsonl").open("a") as f:
        f.write(json.dumps(event) + "\n")
    print(proc.stdout, end="")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    execute(Path(sys.argv[1]), sys.argv[2:])
