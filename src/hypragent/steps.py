"""Single source of truth for Stage 1 verification steps per stack."""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.hooks import is_inside_git_worktree
from hypragent.locks import pnpm_root


@dataclass(slots=True, frozen=True)
class GateStep:
    """One deterministic step in the ordered Stage 0-4 verification pipeline."""

    name: str
    argv: tuple[str, ...]
    cwd_rel: str = "."
    stage: int = 1
    skip_reason: str | None = None
    setup: bool = False
    project_command: bool = False
    lock_file: str | None = None

    def shell_command(self) -> str:
        """Render the command for Makefiles, CI workflows, and README snippets."""
        return shlex.join(self.argv)


def _ts_steps(
    *,
    web_dir: str,
    standalone: bool,
) -> list[GateStep]:
    prefix = "" if web_dir == "." else f"{web_dir}: "
    pnpm_base: tuple[str, ...] = (
        ("pnpm",) if web_dir == "." else ("pnpm", "--dir", web_dir)
    )
    steps = [
        GateStep(f"{prefix}pnpm fmt:check", (*pnpm_base, "run", "fmt:check")),
        GateStep(f"{prefix}pnpm lint", (*pnpm_base, "run", "lint")),
        GateStep(f"{prefix}pnpm check", (*pnpm_base, "run", "check")),
        GateStep(f"{prefix}pnpm deadcode", (*pnpm_base, "run", "deadcode")),
        GateStep(f"{prefix}pnpm test", (*pnpm_base, "test")),
        GateStep(f"{prefix}pnpm build", (*pnpm_base, "run", "build")),
    ]
    if standalone:
        steps.append(
            GateStep(f"{prefix}pnpm md:check", (*pnpm_base, "run", "md:check"))
        )
    return steps


def _deptry_target(project_root: Path | None) -> str:
    if project_root is None or (project_root / "src").is_dir():
        return "src"
    return "."


def _sync_steps(config: HypragentConfig, stage: int) -> list[GateStep]:
    steps = []
    if "python" in config.stacks:
        steps.append(GateStep("uv sync", ("uv", "sync"), stage=stage, setup=True))
    if has_typescript_stack(config.stacks):
        web = config.web_dir if "python" in config.stacks else "."
        prefix = "" if web == "." else f"{web}: "
        args = () if web == "." else ("--dir", web)
        steps.append(
            GateStep(
                f"{prefix}pnpm install",
                ("pnpm", *args, "install"),
                stage=stage,
                setup=True,
            )
        )
    return steps


def stage1_steps(
    config: HypragentConfig,
    *,
    include_sync: bool = False,
    include_hypragent_checks: bool = True,
    include_skipped: bool = False,
    project_root: Path | None = None,
) -> list[GateStep]:
    """Compute ordered Stage 1 verification commands for the active stacks."""
    steps: list[GateStep] = []
    has_py = "python" in config.stacks
    has_ts = has_typescript_stack(config.stacks)
    has_rust = "rust-pyo3" in config.stacks

    if include_sync:
        steps.extend(_sync_steps(config, 1))
    if config.gate.commands is not None:
        steps.extend(
            GateStep(f"project: {name}", tuple(argv), project_command=True)
            for name, argv in config.gate.commands.items()
        )
        if include_skipped:
            return steps
        return [s for s in _apply_skips(steps, config) if s.skip_reason is None]

    if include_hypragent_checks:
        if config.vscode.sync:
            steps.append(GateStep("vscode check", ("hypragent", "vscode", "check")))
        steps.append(GateStep("hooks check", ("hypragent", "hooks", "check")))
        steps.append(GateStep("hygiene", ("hypragent", "hygiene")))
        steps.append(GateStep("shims", ("hypragent", "shims")))
        steps.append(GateStep("tests", ("hypragent", "tests")))

    if has_py:
        duration_args = (
            ("--durations=0", "--durations-min=0", "--color=no")
            if config.tests.max_test_duration_ms is not None
            else ()
        )
        steps.extend(
            [
                GateStep(
                    "ruff format --check",
                    ("uv", "run", "ruff", "format", "--check", "."),
                ),
                GateStep("ruff check", ("uv", "run", "ruff", "check", ".")),
                GateStep("ty check", ("uv", "run", "ty", "check")),
                GateStep(
                    "deptry",
                    ("uv", "run", "deptry", _deptry_target(project_root)),
                ),
                GateStep("vulture", ("uv", "run", "vulture")),
                GateStep("rumdl check", ("uv", "run", "rumdl", "check", ".")),
                GateStep("pytest", ("uv", "run", "pytest", *duration_args)),
            ]
        )

    if has_rust:
        steps.extend(
            [
                GateStep("cargo fmt --check", ("cargo", "fmt", "--check")),
                GateStep(
                    "cargo clippy",
                    ("cargo", "clippy", "--all-targets", "--", "-D", "warnings"),
                ),
                GateStep("cargo test", ("cargo", "test")),
            ]
        )

    if has_ts:
        web_dir = config.web_dir if has_py else "."
        steps.extend(
            _ts_steps(
                web_dir=web_dir,
                standalone=not has_py,
            )
        )

    reason = None
    if project_root and not is_inside_git_worktree(project_root):
        reason = "Outside a Git worktree."
    steps.extend(
        GateStep(cmd, tuple(cmd.split()), skip_reason=reason)
        for cmd in ("git diff --check", "git diff --cached --check")
    )
    if include_skipped:
        return steps
    return [s for s in _apply_skips(steps, config) if s.skip_reason is None]


def _apply_skips(steps: list[GateStep], config: HypragentConfig) -> list[GateStep]:
    skipped = {name.strip().lower() for name in config.gate.skip}
    return [
        replace(step, skip_reason="Disabled by gate.skip.")
        if step.name.lower() in skipped
        else step
        for step in steps
    ]


def _lock_checks(
    config: HypragentConfig, stage: int, project_root: Path | None
) -> list[GateStep]:
    checks = []
    if "python" in config.stacks:
        checks.append(
            GateStep(
                "uv lock --check",
                ("uv", "lock", "--check", "--offline"),
                stage=stage,
                lock_file="uv.lock",
            )
        )
    if has_typescript_stack(config.stacks):
        root = project_root or Path(".")
        folder = pnpm_root(root, config).relative_to(root)
        checks.append(
            GateStep(
                "pnpm lock check",
                (
                    "pnpm",
                    "install",
                    "--offline",
                    "--frozen-lockfile",
                    "--lockfile-only",
                    "--ignore-scripts",
                    "--ignore-pnpmfile",
                ),
                cwd_rel=folder.as_posix(),
                stage=stage,
                lock_file="pnpm-lock.yaml",
            )
        )
    if "rust-pyo3" in config.stacks:
        checks.append(
            GateStep(
                "cargo lock check",
                ("cargo", "tree", "--locked", "--offline", "--depth", "0"),
                stage=stage,
                lock_file="Cargo.lock",
            )
        )
    return checks


def _locked(step: GateStep) -> GateStep:
    if step.project_command:
        return step
    exe, command, *args = step.argv
    if exe == "uv" or (exe == "cargo" and command in {"clippy", "test"}):
        return replace(step, argv=(exe, command, "--locked", *args))
    if exe == "pnpm" and step.setup:
        return replace(step, argv=(*step.argv, "--frozen-lockfile"))
    return step


def pipeline_steps(
    config: HypragentConfig,
    *,
    from_stage: int = 1,
    through_stage: int = 1,
    include_sync: bool = False,
    project_root: Path | None = None,
    required_live: Sequence[str] = (),
) -> list[GateStep]:
    """Compute ordered verification steps across Stages `from_stage..through_stage`."""
    if not (0 <= from_stage <= through_stage <= 4):
        raise ValueError(
            f"Invalid stage range {from_stage}..{through_stage}; "
            "expected 0 <= from_stage <= through_stage <= 4."
        )
    steps = _sync_steps(config, from_stage) if include_sync and from_stage <= 1 else []
    if from_stage == 0:
        steps.append(
            GateStep("deps", ("hypragent", "deps", "--offline", "--strict"), stage=0)
        )
    if from_stage <= 1 <= through_stage:
        steps.extend(
            stage1_steps(config, include_skipped=True, project_root=project_root)
        )
    for stage, name in enumerate(("verify", "live", "perf"), start=2):
        if from_stage <= stage <= through_stage:
            steps.append(GateStep(name, ("hypragent", name), stage=stage))
    planned = _apply_skips(steps, config)
    if required_live:
        _check_required_live(planned, config, required_live)
    if config.gate.frozen and from_stage <= 1:
        return _lock_checks(config, from_stage, project_root) + [
            _locked(step) for step in planned
        ]
    return planned


def _check_required_live(
    steps: list[GateStep], config: HypragentConfig, names: Sequence[str]
) -> None:
    """Reject unsatisfiable requests before setup or any verification commands."""
    live = next((step for step in steps if step.stage == 3), None)
    if live is None:
        raise ValueError("--require-live needs Stage 3. Use --full or include Stage 3.")
    if live.skip_reason is not None:
        raise ValueError(f"Cannot require live targets. {live.skip_reason}")
    configured = [target.name for target in config.live.targets]
    for name in names:
        matches = configured.count(name)
        if matches == 0:
            raise ValueError(f"Required live target {name!r} is missing.")
        if matches > 1:
            raise ValueError(f"Live target {name!r} has {matches} definitions.")
