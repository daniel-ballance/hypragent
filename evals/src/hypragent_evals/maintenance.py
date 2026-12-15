"""Plan successive Relay changes and transfer only sealed application snapshots."""

import hashlib
import json
import random
import shutil
import subprocess
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from . import evaluator, sandbox, trials
from .sandbox import ROOT
from .trials import digest, read, write

STUDY = ROOT / "maintenance"
BOUNDARY = ROOT / "experiments/maintenance-boundary.toml"
FIXTURE = ROOT / "fixtures/relay"


def inputs():
    return dict(
        **trials.fingerprints(),
        harness=digest(Path(__file__).parent),
        study=digest(STUDY),
        boundary=hashlib.sha256(BOUNDARY.read_bytes()).hexdigest(),
    )


def plan(root):
    root.mkdir(parents=True, exist_ok=True)
    config = tomllib.loads((STUDY / "rounds.toml").read_text())
    config["suite"] = "maintenance"
    config["models"] = tomllib.loads((ROOT / "pilot.toml").read_text())["models"]
    rng = random.Random(config["seed"])
    pairs = [
        (name, n)
        for name in config["models"]
        for n in range(1, config["repetitions"] + 1)
    ]
    prompts, rows, previous = {}, [], {}
    for stage, request in enumerate(config["requests"], 1):
        task = f"round-{stage}"
        prior = "\n".join(config["requests"][: stage - 1])
        prompts[task] = (
            config["instructions"]
            + (f"\nEarlier requirements to preserve:\n{prior}\n" if prior else "")
            + f"\nCurrent request:\n{request}"
        )
        rng.shuffle(pairs)
        for model, repeat in pairs:
            for arm in rng.sample(["control", "treatment"], 2):
                key = model, repeat, arm
                index = f"{len(rows) + 1:03}"
                rows.append(
                    dict(
                        id=index,
                        stage=stage,
                        model=model,
                        repeat=repeat,
                        arm=arm,
                        task=task,
                        parent=previous.get(key),
                    )
                )
                previous[key] = index
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    )
    write(
        root / "plan.json",
        dict(
            config=config,
            rows=rows,
            prompts=prompts,
            revision=revision.strip(),
            hashes=inputs(),
        ),
    )


def frozen(root):
    data = read(root / "plan.json")
    if inputs() != data["hashes"]:
        raise ValueError("Study inputs changed after planning.")
    return data


def fixed_files(ws, row):
    """Reset the runner and baseline tests, retaining any additional tests."""
    for file in FIXTURE.iterdir():
        if file.is_file():
            shutil.copyfile(file, ws / file.name)
    shutil.copytree(
        FIXTURE / "tests",
        ws / "tests",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    with (ws / "Makefile").open("a") as file:
        file.write("\thypragent hygiene\n")
    if row["arm"] == "treatment" and row["stage"] < 5:
        with (ws / "pyproject.toml").open("a") as file:
            file.write("\n" + BOUNDARY.read_text())


def seed(ws, source, row):
    ws.mkdir()
    for name in ("src", "tests"):
        if (source / name).is_dir():
            evaluator.snapshot(source / name, ws / name)
    fixed_files(ws, row)


def inherited(root, row):
    if not row["parent"]:
        return FIXTURE
    parent = root / row["parent"]
    source = parent / "solution"
    if digest(source) != read(parent / "seal.json")["digest"]:
        raise ValueError(f"Changed snapshot at {parent}")
    return source


def start(root, row):
    folder = root / row["id"]
    if (folder / "run").is_file():
        return
    previous = inherited(root, row)
    folder.mkdir()
    ws = folder / "ws"
    seed(ws, previous, row)
    sandbox.cache(folder)
    result = sandbox.shell(
        folder,
        "git init -qb main && git add . && git commit -qm 'chore: start project'",
        treatment=True,
    )
    if result.returncode:
        raise RuntimeError(result.stdout)
    # A broken inherited build must remain repairable.
    sync = sandbox.shell(folder, "uv sync --locked", treatment=True)
    if sync.returncode:
        (folder / "setup.log").write_text(sync.stdout)
    trials.launcher(folder)


def seal(root, row):
    folder = root / row["id"]
    if (folder / "seal.json").exists():
        return
    if (folder / "nonresponse.json").is_file():
        if (folder / "submission.json").exists():
            raise ValueError("Conflicting submission records")
        claim = "nonresponse"
    else:
        claim = read(folder / "submission.json")["claim"]
    fallback = claim in {"timeout", "nonresponse"}
    solution = folder / "solution"
    ws = folder / "ws"
    seed(solution, inherited(root, row) if fallback else ws, row)
    changed = []
    for file in [*FIXTURE.iterdir(), *(FIXTURE / "tests").rglob("*.py")]:
        if file.is_file():
            rel = file.relative_to(FIXTURE)
            candidate = ws / rel
            if (
                not candidate.is_file()
                or candidate.read_bytes() != (solution / rel).read_bytes()
            ):
                changed.append(str(rel))
    write(
        folder / "seal.json",
        dict(claim=claim, carried=fallback, edited=changed, digest=digest(solution)),
    )


def grade(source, stage):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sandbox.cache(folder)
        evaluator.snapshot(source, folder / "ws")
        install = sandbox.shell(folder, "uv sync --locked --no-editable --no-dev")
        result = {"build": install.returncode == 0}
        if install.returncode:
            return dict(result, passed=False, error=install.stdout[-800:])
        regression = evaluator.exercise(folder, "regression")
        result["regression"] = regression["ok"]
        if not regression["ok"]:
            result["error"] = regression["output"]
        cases = {}
        for surface in ["cli", "worker"] if stage == 5 else ["cli"]:
            command = (
                f"cd /tmp && /work/.venv/bin/python -I - {stage} {surface} <<'END'\n"
            )
            driver = (STUDY / "grade.py").read_text()
            proc = sandbox.shell(folder, command + driver + "\nEND", timeout=95)
            if proc.returncode:
                raise RuntimeError(proc.stdout[-900:])
            checks = json.loads(proc.stdout)
            if not checks:
                raise RuntimeError("No checks ran.")
            cases.update({f"{surface}/{n}": value for n, value in checks.items()})
        return dict(
            result, cases=cases, passed=regression["ok"] and not any(cases.values())
        )


def evaluate(root, row):
    folder = root / row["id"]
    if (folder / "score.json").exists():
        return
    seal(root, row)
    record = read(folder / "seal.json")
    if record["carried"]:
        score = dict(passed=False)
    else:
        if digest(folder / "solution") != record["digest"]:
            raise ValueError(f"Changed snapshot in {folder}")
        score = grade(folder / "solution", row["stage"])
    write(folder / "score.json", score)


def batch(root, stage, action):
    data = frozen(root)
    rows = [r for r in data["rows"] if r["stage"] == stage]
    if not rows:
        raise ValueError("Unknown round")
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda row: action(root, row), rows))
    if action == start:
        for row in rows:
            model = data["config"]["models"][row["model"]]
            print(row["id"], model["model"])
