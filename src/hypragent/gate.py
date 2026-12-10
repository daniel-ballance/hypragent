"""Ordered Stage 0-4 verification gate powered by the unified step registry."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.config import HypragentConfig, resolve_project_root
from hypragent.deps import audit_dependencies
from hypragent.diagnostics import Diagnostic
from hypragent.fs import clean_subprocess_env
from hypragent.hooks import check_hooks
from hypragent.hygiene import check_hygiene
from hypragent.live import run_live_validation
from hypragent.perf import check_perf
from hypragent.shims import check_shims
from hypragent.steps import GateStep, pipeline_steps
from hypragent.tests_audit import check_tests
from hypragent.verify import check_verify
from hypragent.vscode import check_vscode

__all__ = [
    "GateResult",
    "StepOutcome",
    "clean_subprocess_env",
    "run_pipeline_gate",
    "run_stage1_gate",
]


class StepOutcome(BaseModel):
    """Outcome of executing one step in the verification gate."""

    name: str
    ok: bool
    command: str
    stage: int = 1
    output: str = ""
    duration_ms: int = 0


class GateResult(BaseModel):
    """Structured result of `hypragent gate` and `init --verify`."""

    ok: bool
    stage: int = 1
    from_stage: int = 1
    through_stage: int = 1
    steps: list[StepOutcome] = Field(default_factory=list)
    failed_step: str | None = None
    duration_ms: int = 0


def _format_diagnostics(diagnostics: list[Diagnostic]) -> str:
    lines: list[str] = []
    for item in diagnostics:
        loc = f"{item.path}:{item.line}" if item.line is not None else (item.path or "")
        lines.append(f"[{item.rule}] {loc} {item.message}".strip())
    return "\n".join(lines)


def _outcome_from_report(
    step: GateStep,
    *,
    ok: bool,
    output: str,
) -> StepOutcome:
    return StepOutcome(
        name=step.name,
        ok=ok,
        command=step.shell_command(),
        stage=step.stage,
        output=output,
    )


def _run_in_process_check(
    step: GateStep,
    project_root: Path,
    config: HypragentConfig,
) -> StepOutcome | None:
    if not step.argv or step.argv[0] != "hypragent":
        return None
    sub = step.argv[1] if len(step.argv) > 1 else ""
    if sub == "deps":
        dep_report = audit_dependencies(project_root, config, offline=True, strict=True)
        return _outcome_from_report(
            step, ok=dep_report.ok, output="\n".join(dep_report.warnings)
        )
    if sub == "vscode":
        drift = check_vscode(project_root, config)
        return _outcome_from_report(step, ok=not drift, output="\n".join(drift))
    if sub == "hooks":
        drift = check_hooks(project_root, config)
        return _outcome_from_report(step, ok=not drift, output="\n".join(drift))
    checkers = {
        "hygiene": check_hygiene,
        "shims": check_shims,
        "tests": check_tests,
        "verify": check_verify,
        "live": run_live_validation,
        "perf": check_perf,
    }
    runner_fn = checkers.get(sub)
    if runner_fn is None:
        return None
    report = runner_fn(project_root, config)
    return _outcome_from_report(
        step,
        ok=report.ok,
        output=_format_diagnostics(report.diagnostics),
    )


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
        return _outcome_from_report(step, ok=False, output=str(exc))
    parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
    return _outcome_from_report(step, ok=proc.returncode == 0, output="\n".join(parts))


def run_pipeline_gate(
    project_root: Path,
    config: HypragentConfig,
    *,
    from_stage: int = 1,
    through_stage: int = 1,
    include_sync: bool = False,
    fail_fast: bool = True,
    on_step_start: Callable[[GateStep, int, int], None] | None = None,
    on_step_done: Callable[[StepOutcome, int, int], None] | None = None,
) -> GateResult:
    """Execute the ordered Stage `from_stage..through_stage` verification pipeline."""
    root = resolve_project_root(project_root)
    steps = pipeline_steps(
        config,
        from_stage=from_stage,
        through_stage=through_stage,
        include_sync=include_sync,
        project_root=root,
    )
    total = len(steps)
    outcomes: list[StepOutcome] = []
    failed_step: str | None = None
    gate_start = time.perf_counter()

    for idx, step in enumerate(steps, start=1):
        if on_step_start is not None:
            on_step_start(step, idx, total)
        step_start = time.perf_counter()
        outcome = _run_in_process_check(step, root, config)
        if outcome is None:
            outcome = _run_shell_step(step, root)
        elapsed_ms = int((time.perf_counter() - step_start) * 1000)
        outcome = outcome.model_copy(update={"duration_ms": elapsed_ms})
        outcomes.append(outcome)
        if on_step_done is not None:
            on_step_done(outcome, idx, total)
        if not outcome.ok:
            if failed_step is None:
                failed_step = step.name
            if fail_fast:
                break

    total_ms = int((time.perf_counter() - gate_start) * 1000)
    return GateResult(
        ok=failed_step is None,
        stage=through_stage,
        from_stage=from_stage,
        through_stage=through_stage,
        steps=outcomes,
        failed_step=failed_step,
        duration_ms=total_ms,
    )


def run_stage1_gate(
    project_root: Path,
    config: HypragentConfig,
    *,
    include_sync: bool = False,
    fail_fast: bool = True,
    on_step_start: Callable[[GateStep, int, int], None] | None = None,
    on_step_done: Callable[[StepOutcome, int, int], None] | None = None,
) -> GateResult:
    """Execute the ordered Stage 1 verification gate for `project_root`."""
    return run_pipeline_gate(
        project_root,
        config,
        from_stage=1,
        through_stage=1,
        include_sync=include_sync,
        fail_fast=fail_fast,
        on_step_start=on_step_start,
        on_step_done=on_step_done,
    )
