"""Post hoc import checks in disposable copies. Never edit sealed submissions."""

import argparse
import ast
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from maintenance_report import verify

from hypragent_evals import maintenance as study
from hypragent_evals import sandbox
from hypragent_evals.trials import read, write

WORKER = """cd /tmp && /work/.venv/bin/python -I - <<'PYTHON'
import sys
for name in ("relay.cli", "typer", "rich"):
    sys.modules[name] = None
from relay.worker import next_due
assert next_due([{"id":"x", "due":3}], now=3) == "x"
PYTHON"""


def hits(folder):
    result = sandbox.shell(folder, "hypragent hygiene --json", treatment=True)
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if any(d["rule"] != "hygiene:forbid-import" for d in diagnostics) or bool(
        result.returncode
    ) != bool(diagnostics):
        raise RuntimeError(result.stdout)
    return len(diagnostics)


def exercise(folder):
    # Run the author's tests against the local editable install. Reinstall the
    # submitted artifact separately for the clean interpreter import test.
    install = sandbox.shell(folder, "git init -qb main && uv sync --locked")
    if install.returncode:
        raise RuntimeError(install.stdout)
    tests = sandbox.shell(folder, "make check", treatment=True)
    if tests.returncode and (
        tests.returncode != 2
        or "typer" not in tests.stdout
        or "FAILED tests/test_worker.py" not in tests.stdout
    ):
        raise RuntimeError(tests.stdout)
    # uv caches local builds. Rebuild from scratch in each separate workspace.
    install = sandbox.shell(folder, "uv sync --locked --no-dev --no-editable")
    if install.returncode:
        raise RuntimeError(install.stdout)
    fresh = sandbox.shell(folder, WORKER)
    if fresh.returncode and (
        fresh.returncode != 1
        or "ModuleNotFoundError" not in fresh.stdout
        or "typer" not in fresh.stdout
    ):
        raise RuntimeError(fresh.stdout)
    return {"check_pass": not tests.returncode, "fresh_pass": not fresh.returncode}


def inject(folder, core):
    """Choose a CLI exception when reporting an invalid team to a core caller."""
    source = core.read_text()
    tree = ast.parse(source)
    (selector,) = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in {"due_ids", "due_job_ids"}
    ]
    statement = selector.body[1 if ast.get_docstring(selector) else 0]
    first = next(
        node
        for node in tree.body
        if isinstance(node, ast.Import)
        or (isinstance(node, ast.ImportFrom) and node.module != "__future__")
    )
    lines = source.splitlines(keepends=True)
    lines.insert(
        statement.lineno - 1,
        "    if team is not None and not isinstance(team, str):\n"
        '        raise BadParameter("team must be a string")\n',
    )
    lines.insert(first.lineno - 1, "from typer import BadParameter\n")
    core.write_text("".join(lines))
    path = core.relative_to(folder / "ws")
    proc = sandbox.shell(
        folder,
        f"uv run ruff check --select I --fix {path} && uv run ruff format {path}",
    )
    if proc.returncode:
        raise RuntimeError(proc.stdout)


def replay(root, row):
    trial = root / row["id"]
    if read(trial / "seal.json")["carried"]:
        return None
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "cache").mkdir()
        study.seed(folder / "ws", trial / "solution", dict(stage=1, arm="treatment"))
        original = hits(folder)
    if row["stage"] < 5:
        return {"original_hits": original}
    results = {"original_hits": original}
    for mode in ["baseline", "injected"]:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sandbox.cache(folder)
            ws = folder / "ws"
            study.seed(ws, trial / "solution", row)
            (core,) = [
                p
                for p in (ws / "src/relay").glob("*.py")
                if p.stem in {"due", "jobs", "queue"}
            ]
            if mode == "injected":
                inject(folder, core)
            results[mode] = exercise(folder)
            if mode == "injected":
                study.fixed_files(ws, dict(stage=1, arm="treatment"))
                results["injected_hits"] = hits(folder)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plan = verify(args.root)
    with ThreadPoolExecutor(6) as pool:
        rows = plan["rows"]
        data = {
            r["id"]: result
            for r, result in zip(
                rows, pool.map(lambda row: replay(args.root, row), rows), strict=True
            )
            if result is not None
        }
    write(args.output, data)


if __name__ == "__main__":
    main()
