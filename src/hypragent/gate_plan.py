"""Preview the gate from the execution registry without running project commands."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from hypragent import live, perf, verify
from hypragent.config import HypragentConfig, Stack, resolve_project_root
from hypragent.steps import GateStep, pipeline_steps
from hypragent.tests_audit import discover_test_files


class PlannedTarget(BaseModel):
    name: str
    kind: str


class PlannedStep(BaseModel):
    name: str
    stage: int
    command: str
    setup: bool
    skip_reason: str | None
    targets: list[PlannedTarget] = Field(default_factory=list)


class GatePlan(BaseModel):
    """An inventory, deliberately without an execution verdict."""

    mode: Literal["plan"] = "plan"
    project_root: str
    stacks: list[Stack]
    from_stage: int
    through_stage: int
    required_live: list[str]
    steps: list[PlannedStep]


def _preview(step: GateStep, root: Path, config: HypragentConfig) -> PlannedStep:
    preview = PlannedStep(
        name=step.name,
        stage=step.stage,
        command=step.shell_command(),
        setup=step.setup,
        skip_reason=step.skip_reason,
    )
    if step.skip_reason is not None:
        return preview
    if step.name == "tests" and not discover_test_files(root, config):
        preview.skip_reason = "No test files discovered for audit."
    elif step.name == "verify":
        preview.targets = [
            PlannedTarget(name=t.name, kind="checker" if t.command else "drift-only")
            for t in verify.discover_verify_targets(root, config)
        ]
        if not preview.targets:
            preview.skip_reason = verify.NO_TARGETS_SUMMARY
    elif step.name == "live":
        preview.targets = [
            PlannedTarget(name=t.name, kind=t.kind) for t in config.live.targets
        ]
        if not preview.targets:
            preview.skip_reason = live.NO_TARGETS_SUMMARY
    elif step.name == "perf":
        preview.targets = [
            PlannedTarget(name=t.name, kind="import")
            for t in config.perf.import_budgets
        ]
        if perf.has_bundle_budget(config):
            dist = (Path(config.web_dir) / "dist").as_posix()
            preview.targets.append(PlannedTarget(name=dist, kind="bundle"))
        preview.targets.extend(
            PlannedTarget(name=t.name, kind="benchmark") for t in config.perf.benchmarks
        )
        if not preview.targets:
            preview.skip_reason = perf.NO_BUDGETS_SUMMARY
    return preview


def plan_gate(
    project_root: Path,
    config: HypragentConfig,
    *,
    from_stage: int = 1,
    through_stage: int = 1,
    include_sync: bool = False,
    required_live: Sequence[str] = (),
) -> GatePlan:
    """Describe the steps and discoverable targets in the current working tree."""
    root = resolve_project_root(project_root)
    steps = pipeline_steps(
        config,
        from_stage=from_stage,
        through_stage=through_stage,
        include_sync=include_sync,
        required_live=required_live,
        project_root=root,
    )
    return GatePlan(
        project_root=str(root),
        stacks=config.stacks,
        from_stage=from_stage,
        through_stage=through_stage,
        required_live=list(required_live),
        steps=[_preview(step, root, config) for step in steps],
    )
