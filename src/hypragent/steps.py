"""Single source of truth for Stage 1 verification steps per stack."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from hypragent.config import HypragentConfig, has_typescript_stack


@dataclass(slots=True, frozen=True)
class GateStep:
    """One deterministic shell step in the Stage 1 verification pipeline."""

    name: str
    argv: tuple[str, ...]
    cwd_rel: str = "."

    def shell_command(self) -> str:
        """Render the command for Makefiles, CI workflows, and README snippets."""
        return " ".join(self.argv)


def _ts_steps(
    *,
    web_dir: str,
    standalone: bool,
    include_install: bool,
) -> list[GateStep]:
    prefix = "" if web_dir == "." else f"{web_dir}: "
    pnpm_base: tuple[str, ...] = (
        ("pnpm",) if web_dir == "." else ("pnpm", "--dir", web_dir)
    )
    steps: list[GateStep] = []
    if include_install:
        steps.append(GateStep(f"{prefix}pnpm install", (*pnpm_base, "install")))
    steps.extend(
        [
            GateStep(f"{prefix}pnpm fmt:check", (*pnpm_base, "run", "fmt:check")),
            GateStep(f"{prefix}pnpm lint", (*pnpm_base, "run", "lint")),
            GateStep(f"{prefix}pnpm check", (*pnpm_base, "run", "check")),
            GateStep(f"{prefix}pnpm deadcode", (*pnpm_base, "run", "deadcode")),
            GateStep(f"{prefix}pnpm test", (*pnpm_base, "test")),
            GateStep(f"{prefix}pnpm build", (*pnpm_base, "run", "build")),
        ]
    )
    if standalone:
        steps.append(
            GateStep(f"{prefix}pnpm md:check", (*pnpm_base, "run", "md:check"))
        )
    return steps


def _deptry_target(project_root: Path | None) -> str:
    if project_root is None or (project_root / "src").is_dir():
        return "src"
    return "."


def stage1_steps(
    config: HypragentConfig,
    *,
    include_sync: bool = False,
    include_hypragent_checks: bool = True,
    project_root: Path | None = None,
) -> list[GateStep]:
    """Compute ordered Stage 1 verification commands for the active stacks."""
    steps: list[GateStep] = []
    has_py = "python" in config.stacks
    has_ts = has_typescript_stack(config.stacks)
    has_rust = "rust-pyo3" in config.stacks

    if has_py:
        if include_sync:
            steps.append(GateStep("uv sync", ("uv", "sync")))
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
                GateStep("pytest", ("uv", "run", "pytest")),
            ]
        )

    if has_rust:
        cargo_present = project_root is None or (project_root / "Cargo.toml").is_file()
        if cargo_present:
            steps.extend(
                [
                    GateStep("cargo fmt --check", ("cargo", "fmt", "--check")),
                    GateStep(
                        "cargo clippy",
                        ("cargo", "clippy", "--all-targets", "--", "-D", "warnings"),
                    ),
                ]
            )

    if has_ts:
        web_dir = config.web_dir if has_py else "."
        steps.extend(
            _ts_steps(
                web_dir=web_dir,
                standalone=not has_py,
                include_install=include_sync,
            )
        )

    if include_hypragent_checks:
        if config.vscode.sync:
            steps.append(GateStep("vscode check", ("hypragent", "vscode", "check")))
        steps.append(GateStep("hooks check", ("hypragent", "hooks", "check")))
        steps.append(GateStep("hygiene", ("hypragent", "hygiene")))
        steps.append(GateStep("shims", ("hypragent", "shims")))

    steps.append(GateStep("git diff --check", ("git", "diff", "--check")))

    if config.gate.skip:
        skipped = {name.strip().lower() for name in config.gate.skip}
        steps = [step for step in steps if step.name.lower() not in skipped]
    return steps
