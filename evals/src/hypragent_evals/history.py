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
from typing import Literal

from .partial_fixes import PARTIAL_FIXES, PartialFix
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


def hidden_assertion_failed(output: str) -> bool:
    """Recognize a failed assertion in a hidden driver, never a setup failure."""
    # The driver can also be the caller of an assertion inside the solution.
    # Check the innermost frame, which appears last in Python and first in Node.
    if 'File "/work/hidden.py"' in output:
        last_frame = output.rpartition('  File "')[2]
        return last_frame.startswith('/work/hidden.py",') and any(
            line == "AssertionError" or line.startswith("AssertionError:")
            for line in last_frame.splitlines()
        )
    if "AssertionError [ERR_ASSERTION]" in output:
        frame = next(
            (
                line
                for line in output.splitlines()
                if "file:///work/" in line and line.lstrip().startswith("at ")
            ),
            "",
        )
        return "file:///work/hidden.ts:" in frame
    return "panicked at hidden.rs:" in output and (
        "assertion failed:" in output or "assertion `left == right` failed" in output
    )


def calibrate_variant(
    task: str, variant: Literal["original", "reference"] | PartialFix
):
    """Only the reference passes grading. Both reference and partial pass the example."""
    label = variant.mistake if isinstance(variant, PartialFix) else variant
    expect_example = variant != "original"
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        ws = provision(folder, task, True, fixed=variant != "original")
        if isinstance(variant, PartialFix):
            variant.apply(ws)
        result = assess(ws, task)
        for kind in ("regression", "architecture"):
            if not result[kind]["ok"]:
                raise ValueError(f"{task} ({label}) {kind}: {result[kind]}")
        acceptance = result["acceptance"]
        if acceptance["ok"] != (variant == "reference"):
            raise ValueError(f"{task} ({label}) unexpected acceptance: {acceptance}")
        if not acceptance["ok"] and not hidden_assertion_failed(acceptance["output"]):
            raise ValueError(
                f"{task} ({label}) no hidden assertion failed: {acceptance}"
            )
        run = run_checks(folder, task, True)
        expected = "PASS" if expect_example else "FAIL"
        if (
            (run.returncode == 0) != expect_example
            or f"{expected} example via hypragent live" not in run.stdout
        ):
            raise ValueError(f"{task} ({label}) live: {run.stdout}")


def calibrate():
    """Check published examples and independent grading before dispatch."""
    for task, spec in TASKS.items():
        calibrate_variant(task, "original")
        calibrate_variant(task, "reference")
        print(f"PASS {task} ({spec['runtime']}) original and reference", flush=True)
        for partial in PARTIAL_FIXES[task]:
            calibrate_variant(task, partial)
            print(
                f"  Example passed, hidden check rejected: {partial.mistake}",
                flush=True,
            )
