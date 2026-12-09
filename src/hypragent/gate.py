"""Stage 1 ordered verification gate powered by the unified step registry."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.config import HypragentConfig
from hypragent.hooks import check_hooks
from hypragent.hygiene import check_hygiene
from hypragent.shims import check_shims
from hypragent.steps import GateStep, stage1_steps
from hypragent.vscode import check_vscode


class StepOutcome(BaseModel):
    """Outcome of executing one step in the Stage 1 gate."""

    name: str
    ok: bool
    command: str
    output: str = ""


class GateResult(BaseModel):
    """Structured result of `hypragent gate` and `init --verify`."""

    ok: bool
    stage: int = 1
    steps: list[StepOutcome] = Field(default_factory=list)
    failed_step: str | None = None


def clean_subprocess_env() -> dict[str, str]:
    """Strip outer virtualenv/project vars so inner `uv` targets the target repo."""
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    env.pop("UV_PROJECT", None)
    return env


def _format_diagnostics(diagnostics: list[object]) -> str:
    from hypragent.diagnostics import Diagnostic

    lines: list[str] = []
    for item in diagnostics:
        if not isinstance(item, Diagnostic):
            continue
        loc = f"{item.path}:{item.line}" if item.line is not None else (item.path or "")
        lines.append(f"[{item.rule}] {loc} {item.message}".strip())
    return "\n".join(lines)


def _run_in_process_check(
    step: GateStep,
    project_root: Path,
    config: HypragentConfig,
) -> StepOutcome | None:
    if not step.argv or step.argv[0] != "hypragent":
        return None
    sub = step.argv[1] if len(step.argv) > 1 else ""
    if sub == "vscode":
        drift = check_vscode(project_root, config)
        return StepOutcome(
            name=step.name,
            ok=not drift,
            command=step.shell_command(),
            output="\n".join(drift),
        )
    if sub == "hooks":
        drift = check_hooks(project_root, config)
        return StepOutcome(
            name=step.name,
            ok=not drift,
            command=step.shell_command(),
            output="\n".join(drift),
        )
    if sub == "hygiene":
        report = check_hygiene(project_root, config)
        return StepOutcome(
            name=step.name,
            ok=report.ok,
            command=step.shell_command(),
            output=_format_diagnostics(list(report.diagnostics)),
        )
    if sub == "shims":
        report = check_shims(project_root, config)
        return StepOutcome(
            name=step.name,
            ok=report.ok,
            command=step.shell_command(),
            output=_format_diagnostics(list(report.diagnostics)),
        )
    return None


def _run_shell_step(step: GateStep, project_root: Path) -> StepOutcome:
    cwd = (project_root / step.cwd_rel).resolve()
    try:
        proc = subprocess.run(
            list(step.argv),
            cwd=cwd,
            env=clean_subprocess_env(),
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        return StepOutcome(
            name=step.name,
            ok=False,
            command=step.shell_command(),
            output=str(exc),
        )
    parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
    return StepOutcome(
        name=step.name,
        ok=proc.returncode == 0,
        command=step.shell_command(),
        output="\n".join(parts),
    )


def run_stage1_gate(
    project_root: Path,
    config: HypragentConfig,
    *,
    include_sync: bool = False,
    fail_fast: bool = True,
) -> GateResult:
    """Execute the ordered Stage 1 verification gate for `project_root`."""
    root = project_root.resolve()
    steps = stage1_steps(
        config,
        include_sync=include_sync,
        include_hypragent_checks=True,
        project_root=root,
    )
    outcomes: list[StepOutcome] = []
    failed_step: str | None = None

    for step in steps:
        outcome = _run_in_process_check(step, root, config)
        if outcome is None:
            outcome = _run_shell_step(step, root)
        outcomes.append(outcome)
        if not outcome.ok:
            if failed_step is None:
                failed_step = step.name
            if fail_fast:
                break

    return GateResult(
        ok=failed_step is None,
        stage=1,
        steps=outcomes,
        failed_step=failed_step,
    )
