"""Ordered Stage 0-4 verification gate powered by the unified step registry."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from hypragent.config import HypragentConfig, resolve_project_root
from hypragent.deps import audit_dependencies
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import clean_subprocess_env
from hypragent.hooks import check_hooks
from hypragent.hygiene import check_hygiene
from hypragent.live import run_live_validation
from hypragent.locks import lock_check_directory
from hypragent.perf import check_perf
from hypragent.process import CommandLimitError, run_text
from hypragent.shims import check_shims
from hypragent.steps import GateStep, pipeline_steps
from hypragent.tests_audit import check_tests, duration_diagnostics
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
    exit_code: int | None = None
    setup: bool = False
    stage: int = 1
    output: str = ""
    summary: str = ""
    skipped: bool = False
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    evidence: dict[str, object] = Field(default_factory=dict)
    duration_ms: int = 0

    @computed_field
    @property
    def status(self) -> Literal["pass", "fail", "skip"]:
        if self.skipped:
            return "skip"
        return "pass" if self.ok else "fail"


class GateResult(BaseModel):
    """Structured result of `hypragent gate` and `init --verify`."""

    ok: bool
    stage: int = 1
    from_stage: int = 1
    through_stage: int = 1
    project_root: str = ""
    steps: list[StepOutcome] = Field(default_factory=list)
    not_run: list[str] = Field(default_factory=list)
    required_live: list[str] = Field(default_factory=list)
    failed_step: str | None = None
    duration_ms: int = 0


def _format_diagnostics(diagnostics: list[Diagnostic]) -> str:
    lines: list[str] = []
    for item in diagnostics:
        loc = f"{item.path}:{item.line}" if item.line is not None else (item.path or "")
        lines.append(f"[{item.rule}] {loc} {item.message}".strip())
        if item.hint is not None:
            lines.append(f"  hint: {item.hint}")
    return "\n".join(lines)


def _outcome_from_report(
    step: GateStep,
    *,
    ok: bool,
    output: str = "",
    summary: str = "",
    skipped: bool = False,
    exit_code: int | None = None,
    diagnostics: list[Diagnostic] | None = None,
    evidence: dict[str, object] | None = None,
) -> StepOutcome:
    return StepOutcome(
        name=step.name,
        ok=ok,
        command=step.shell_command(),
        setup=step.setup,
        exit_code=exit_code,
        stage=step.stage,
        output="\n".join(
            filter(None, (output, _format_diagnostics(diagnostics or [])))
        ),
        summary=summary,
        skipped=skipped,
        diagnostics=diagnostics or [],
        evidence=evidence or {},
    )


def _run_in_process_check(
    step: GateStep,
    project_root: Path,
    config: HypragentConfig,
) -> StepOutcome | None:
    if step.skip_reason is not None:
        return _outcome_from_report(
            step, ok=True, skipped=True, summary=step.skip_reason
        )
    if step.project_command or not step.argv or step.argv[0] != "hypragent":
        return None
    sub = step.argv[1] if len(step.argv) > 1 else ""
    if sub == "deps":
        dep_report = audit_dependencies(
            project_root,
            config,
            offline="--offline" in step.argv,
            strict="--strict" in step.argv,
        )
        return _outcome_from_report(
            step,
            ok=dep_report.ok,
            output="\n".join(dep_report.warnings),
            summary=(
                f"{len(dep_report.dependencies)} dependencies. "
                "Registry freshness unchecked (offline)."
            ),
            evidence=dep_report.model_dump(),
        )
    if sub in ("vscode", "hooks"):
        check = check_vscode if sub == "vscode" else check_hooks
        drift = check(project_root, config)
        return _outcome_from_report(
            step,
            ok=not drift,
            diagnostics=[
                Diagnostic(
                    rule=f"{sub}:drift",
                    message=issue,
                    hint=f"Preview changes with hypragent {sub} sync --dry-run.",
                )
                for issue in drift
            ],
        )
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
        summary=report.summary or "",
        skipped=report.skipped,
        diagnostics=report.diagnostics,
        evidence=report.model_dump(exclude=set(CheckReport.model_fields)),
    )


def _run_shell_step(
    step: GateStep, project_root: Path, config: HypragentConfig
) -> StepOutcome:
    cwd = (project_root / step.cwd_rel).resolve()
    with lock_check_directory(cwd, step.lock_file) as workdir:
        proc = run_text(
            step.argv,
            cwd=workdir,
            env=clean_subprocess_env(),
            timeout=config.gate.timeout_seconds,
            limit=config.gate.max_output_bytes,
        )
    parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
    limit = config.tests.max_test_duration_ms
    diagnostics = (
        duration_diagnostics(proc.stdout, limit)
        if step.name == "pytest" and limit is not None
        else []
    )
    return _outcome_from_report(
        step,
        ok=proc.returncode == 0 and not diagnostics,
        exit_code=proc.returncode,
        output="\n".join(parts),
        diagnostics=diagnostics,
    )


def _run_step(step: GateStep, root: Path, config: HypragentConfig) -> StepOutcome:
    """Keep earlier evidence when a check encounters unreadable or malformed data."""
    try:
        outcome = _run_in_process_check(step, root, config)
        if outcome is not None:
            return outcome
        return _run_shell_step(step, root, config)
    except CommandLimitError as exc:
        return _outcome_from_report(
            step,
            ok=False,
            output=(exc.stdout + exc.stderr).decode(errors="replace"),
            diagnostics=[Diagnostic(rule=f"gate:{exc.reason}", message=str(exc))],
        )
    except (ValueError, OSError) as exc:
        return _outcome_from_report(
            step,
            ok=False,
            diagnostics=[
                Diagnostic(rule="gate:step-error", message=f"{step.name}: {exc}")
            ],
        )


def run_pipeline_gate(
    project_root: Path,
    config: HypragentConfig,
    *,
    from_stage: int = 1,
    through_stage: int = 1,
    include_sync: bool = False,
    fail_fast: bool = True,
    required_live: Sequence[str] = (),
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
        required_live=required_live,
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
        outcome = _run_step(step, root, config)
        elapsed_ms = int((time.perf_counter() - step_start) * 1000)
        outcome = outcome.model_copy(update={"duration_ms": elapsed_ms})
        outcomes.append(outcome)
        if on_step_done is not None:
            on_step_done(outcome, idx, total)
        if not outcome.ok:
            if failed_step is None:
                failed_step = step.name
            if fail_fast or step.lock_file is not None:
                break

    total_ms = int((time.perf_counter() - gate_start) * 1000)
    if failed_step is None and all(
        step.setup or outcome.skipped
        for step, outcome in zip(steps, outcomes, strict=True)
    ):
        failed_step = "no checks ran"
    return GateResult(
        project_root=str(root),
        ok=failed_step is None,
        stage=through_stage,
        from_stage=from_stage,
        through_stage=through_stage,
        steps=outcomes,
        not_run=[step.name for step in steps[len(outcomes) :]],
        required_live=list(required_live),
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
