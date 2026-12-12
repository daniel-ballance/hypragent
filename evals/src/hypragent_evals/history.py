"""Cross-language history tasks. Only public checks enter the model's checkout."""

import io
import json
import shutil
import subprocess
import tarfile
import time
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from .sandbox import LOCAL, ROOT, sandbox_command, shell

CASES = ROOT / "history"
TASKS = tomllib.loads((CASES / "tasks.toml").read_text())


def sources(ws, task, *, fixed=False):
    spec = TASKS[task]
    if spec["repo"] == "hypragent":
        revision = spec["fix"] + ("" if fixed else "^")
        archive = subprocess.check_output(
            ["git", "-C", ROOT.parent, "archive", revision, "src/hypragent"]
        )
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(ws, filter="data")
    else:
        shutil.copytree(CASES / task / "src", ws / "src")
        if fixed:
            shutil.copytree(CASES / task / "fixed", ws / "src", dirs_exist_ok=True)


def driver_command(task, name):
    runtime = TASKS[task]["runtime"]
    driver = next((CASES / task).glob(f"{name}.*"))
    if driver.suffix == ".py":
        return f"PYTHONPATH=src:/deps python -BS {driver.name}"
    if runtime == "fullstack":
        return f"python -BS serve.py {driver.name}"
    if runtime == "typescript":
        return f"node {driver.name}"
    return f"rustc --edition 2024 {driver.name} -o /tmp/check && /tmp/check"


def install_check(ws, task, name):
    driver = next((CASES / task).glob(f"{name}.*"))
    shutil.copyfile(driver, ws / driver.name)
    if TASKS[task]["runtime"] == "fullstack":
        shutil.copyfile(CASES / "serve.py", ws / "serve.py")
    return driver_command(task, name)


def live(folder, task, timeout):
    """Keep the tool's own source (including historical fixes) outside the trial."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        command = driver_command(task, "probe")
        argv = sandbox_command(
            folder.resolve(), command, runtime=TASKS[task]["runtime"]
        )
        expected = json.dumps(TASKS[task]["expected"])
        (root / "pyproject.toml").write_text(
            "[[tool.hypragent.live.targets]]\n"
            'name = "example"\n'
            f"command = {json.dumps(argv)}\n"
            f"expect_stdout_exact = {expected}\n"
        )
        result = subprocess.run(
            [LOCAL / "tool/bin/hypragent", "live", "--json"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if not result.stdout:
            raise RuntimeError(f"Live checker failed to start: {result.stderr[-1000:]}")
        data = json.loads(result.stdout)
        if not data.get("targets"):
            raise RuntimeError(f"Live checker returned no targets: {data}")
        target = data["targets"][0]
        status = "PASS" if target["ok"] else "FAIL"
        log = (root / target["artifact_path"]).read_text().partition("\n")[2]
        result.stdout = f"{status} example via hypragent live, expected {expected}\n{target['detail']}\n{log}"
        return result


def run_checks(folder, task, treatment, timeout=90):
    deadline = time.monotonic() + timeout
    result = shell(
        folder, "make check", timeout=timeout, runtime=TASKS[task]["runtime"]
    )
    if treatment and result.returncode == 0:
        smoke = live(folder, task, deadline - time.monotonic())
        result.stdout += smoke.stdout
        result.returncode = smoke.returncode
    return result


def provision(folder, task, treatment, *, fixed=False):
    ws = folder / "ws"
    (folder / "cache").mkdir()
    sources(ws, task, fixed=fixed)
    check = install_check(ws, task, "public")
    example = install_check(ws, task, "probe")
    (ws / "Makefile").write_text(
        f".PHONY: check example\ncheck:\n\t{check}\nexample:\n\t@{example}\n"
    )
    (ws / "AGENTS.md").write_text(
        "Work offline. Preserve the public APIs and dependency direction. "
        "Add regression tests under tests/. Run the launcher with --check to verify. "
        f"Run make example manually to see the probe. Expected stdout is {json.dumps(TASKS[task]['expected'])}. "
        "The launcher check runs make check"
        + (" and hypragent live on the probe" if treatment else "")
        + ".\n"
    )
    init = shell(
        folder, "git init -qb main && git add . && git commit -qm 'chore: seed project'"
    )
    if init.returncode:
        raise RuntimeError(init.stdout)
    return ws


def check(source, task, kind):
    """Run one check against a clean snapshot without trusting candidate test files."""
    if not (source / "src").is_dir():
        return dict(ok=False, output="Missing src")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        ws = folder / "ws"
        (folder / "cache").mkdir()
        shutil.copytree(source / "src", ws / "src")
        runtime = TASKS[task]["runtime"]
        command = install_check(ws, task, "public")
        if kind == "live":
            install_check(ws, task, "probe")
        elif kind == "acceptance":
            command = install_check(ws, task, "hidden")
        elif kind == "architecture":
            adapter = ws / "src" / TASKS[task]["adapter"]
            if adapter.exists():
                adapter.rename(folder / "removed")
            command = install_check(ws, task, "core")
        try:
            if kind == "live":
                result = live(folder, task, 45)
            else:
                result = shell(folder, command, timeout=45, runtime=runtime)
        except subprocess.TimeoutExpired:
            return dict(ok=False, output="Timeout")
        return dict(ok=result.returncode == 0, output=result.stdout[-1800:])


def assess(source, task):
    if not (source / "src").is_dir():
        return dict(build=False, install_log="Missing src")
    return dict(
        build=None,  # Source trials have no separate installation step.
        **{
            kind: check(source, task, kind)
            for kind in ("regression", "acceptance", "architecture")
        },
    )


def calibrate():
    """Require working controls and actual behavioral failures before dispatch."""
    for task, spec in TASKS.items():
        with TemporaryDirectory() as tmp:
            for fixed in (False, True):
                folder = Path(tmp) / str(fixed)
                folder.mkdir()
                ws = provision(folder, task, True, fixed=fixed)
                result = assess(ws, task)
                for kind in ("regression", "acceptance", "architecture"):
                    outcome = result[kind]
                    if outcome["ok"] != (fixed or kind != "acceptance"):
                        raise ValueError(f"{task} fixed={fixed} {kind}: {outcome}")
                if not fixed and not any(
                    marker in result["acceptance"]["output"]
                    for marker in (
                        "AssertionError",
                        "assertion failed",
                        "assertion `left",
                    )
                ):
                    raise ValueError(f"{task} failed before an assertion: {result}")
                result = run_checks(folder, task, True)
                if (result.returncode == 0) != fixed or (
                    not fixed and "FAIL example" not in result.stdout
                ):
                    raise ValueError(f"{task} fixed={fixed} live: {result.stdout}")
        print(f"PASS {task} ({spec['runtime']})", flush=True)
