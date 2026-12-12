"""Score shipped behavior from a fresh non-editable install, outside the checkout."""

import json
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from . import history
from .sandbox import ROOT, cache, shell
from .trials import oracle_hash, read, write

ORACLE = ROOT / "tasks/oracle.py"


def snapshot(source, destination):
    ignore = shutil.ignore_patterns(
        ".git",
        ".venv",
        "__pycache__",
        ".*cache*",
        ".hypragent",
        ".hypothesis",
        "build",
        "dist",
        ".env",
    )
    shutil.copytree(source, destination, symlinks=True, ignore=ignore)
    if any(path.is_symlink() for path in destination.rglob("*")):
        raise ValueError("Unexpected symlink in submission")


def exercise(folder, task):
    command = (
        "cd /tmp && /work/.venv/bin/python -I - "
        + shlex.quote(task)
        + " <<'PY'\n"
        + ORACLE.read_text()
        + "\nPY"
    )
    result = shell(folder, command, timeout=45)
    return dict(ok=result.returncode == 0, output=result.stdout[-1800:])


def assess(source, task):
    if task in history.TASKS:
        return dict(oracle=oracle_hash(task), **history.assess(source, task))
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        cache(folder)
        snapshot(source, folder / "ws")
        install = shell(folder, "uv sync --locked --no-editable --no-dev")
        result = {
            "build": install.returncode == 0,
            "install_log": install.stdout[-1400:],
            "oracle": oracle_hash(task),
        }
        if result["build"]:
            for name, key in [("regression", "regression"), (task, "acceptance")]:
                try:
                    result[key] = exercise(folder, name)
                except subprocess.TimeoutExpired:
                    result[key] = dict(ok=False, output="Timeout")
        return result


def evaluate(root, workers=4):
    def grade(row):
        folder = root / row["id"]
        score = folder / "score.json"
        if not (folder / "submission.json").exists() or score.exists():
            return
        solution = folder / "solution"
        if not solution.exists():
            snapshot(folder / "ws", solution)
        result = assess(solution, row["task"])
        write(score, result)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(grade, read(root / "plan.json")["rows"]))


def replay(root, workers=4):
    """Secondary outcome only. Apply identical gate policy to both arms."""

    def check(row):
        trial = root / row["id"]
        output = trial / "replay.json"
        if output.exists() or not (trial / "score.json").exists():
            return
        if row["task"] in history.TASKS:
            result = history.check(trial / "solution", row["task"], "live")
            write(
                output,
                dict(
                    ok=result["ok"],
                    failures={} if result["ok"] else {"live": result["output"]},
                ),
            )
            return
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            ws = folder / "ws"
            cache(folder)
            snapshot(trial / "solution", ws)
            policy = ROOT / "fixtures/policy.toml"
            manifest = ws / "pyproject.toml"
            body = manifest.read_text().partition("[tool.hypragent]")[0].rstrip()
            manifest.write_text(body + "\n\n" + policy.read_text())
            shutil.copytree(
                ROOT / "fixtures/hooks", ws / ".githooks", dirs_exist_ok=True
            )
            proc = shell(
                folder,
                "git init -q && git add . && uv sync --locked >/tmp/sync.log 2>&1 && hypragent gate --full --no-fail-fast --json",
                True,
                180,
            )

            try:
                gate = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"Gate could not run on {trial.name}: {proc.stdout[-300:]}"
                ) from exc
            if "steps" not in gate:
                raise ValueError(gate)
            write(
                output,
                dict(
                    ok=gate["ok"],
                    failures={
                        s["name"]: s["output"][-1800:]
                        for s in gate["steps"]
                        if s["status"] == "fail"
                    },
                ),
            )

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(check, read(root / "plan.json")["rows"]))
