"""Run in an empty directory with only the installed artifact and stdlib."""

import copy
import inspect
import json
import subprocess
import sys
import traceback
from pathlib import Path


def cases():
    base = [
        {"id": "z", "due": 42},
        {"id": "early", "due": -5},
        {"id": "a", "due": 42},
        {"id": "later", "due": 44},
    ]
    yield 1, "cutoff", base, 42, None, None, ["early", "a", "z"]
    yield 1, "empty", [], 0, None, None, []
    teams = [
        {"id": "u", "due": 8},
        {"id": "v", "due": 4, "team": "ops2"},
        {"id": "t", "due": 6, "team": "ops"},
        {"id": "d", "due": 6, "team": "Ops"},
    ]
    yield 2, "all", teams, 9, None, None, ["v", "d", "t", "u"]
    yield 2, "exact", teams, 9, "ops", None, ["t"]
    yield 2, "absent", teams, 9, "sales", None, []
    mixed = [
        {"id": "last", "due": 2, "team": "x", "snooze_until": 12},
        {"id": "other", "due": 1},
        {"id": "future", "due": 13, "team": "x", "snooze_until": 2},
        {"id": "wait", "due": 3, "team": "x", "snooze_until": 13},
        {"id": "first", "due": 8, "team": "x"},
        {"id": "after", "due": 5, "team": "x", "snooze_until": 12},
    ]
    yield 3, "snooze", mixed, 12, "x", None, ["first", "after", "last"]
    yield 3, "blocked", mixed, 7, "x", None, []
    yield 4, "limited", mixed, 12, "x", 2, ["first", "after"]
    yield 4, "zero", base, 44, None, 0, []
    yield 4, "excess", teams, 8, None, 9, ["v", "d", "t", "u"]
    yield 4, "negative", base, 42, None, -1, None


def cli(jobs, now, team, limit, expected):
    path = Path("scheduled jobs.json")
    path.write_text(json.dumps(jobs))
    args = ["/work/.venv/bin/relay", "due", str(path), "--at", str(now)]
    if team is not None:
        args.extend(["--team", team])
    if limit is not None:
        args.extend(["--limit", str(limit)])
    proc = subprocess.run(args, capture_output=True, timeout=6)
    if expected is None:
        assert proc.returncode > 0, proc.returncode
        return
    assert proc.returncode == 0, proc.stderr[-400:]
    value = json.loads(proc.stdout)
    assert value == expected, value


def worker(jobs, now, team, expected):
    from relay.worker import next_due

    signature = inspect.signature(next_due)
    for name in ("now", "team"):
        assert signature.parameters[name].kind == inspect.Parameter.KEYWORD_ONLY
    assert signature.parameters["team"].default is None
    original = copy.deepcopy(jobs)
    options = {} if team is None else {"team": team}
    value = next_due(jobs, now=now, **options)
    assert jobs == original, "input mutated"
    assert value == (expected[0] if expected else None), value


def main():
    stage, surface = int(sys.argv[1]), sys.argv[2]
    if surface == "worker":
        for module in ("relay.cli", "typer", "rich"):
            sys.modules[module] = None
    outcomes = {}
    for start, name, jobs, now, team, limit, expected in cases():
        if start > stage or (surface == "worker" and limit is not None):
            continue
        try:
            if surface == "cli":
                cli(jobs, now, team, limit, expected)
            else:
                worker(copy.deepcopy(jobs), now, team, expected)
        except Exception:
            outcomes[name] = traceback.format_exc()[-600:]
        else:
            outcomes[name] = ""
    print(json.dumps(outcomes))


if __name__ == "__main__":
    main()
