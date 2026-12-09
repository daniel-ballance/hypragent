"""Managed `.githooks/` thin wrapper planner, syncer, and drift checker."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hypragent.config import HypragentConfig
from hypragent.fs import atomic_write_text

HookPlanStatus = Literal["create", "update", "unchanged"]


class HookPlan(BaseModel):
    """Planned state for one managed git hook script."""

    path: str
    status: HookPlanStatus
    content: str
    drift_reasons: list[str]


def _render_wrapper(subcommand_args: str) -> str:
    return (
        "#!/usr/bin/env sh\n"
        "# Managed by hypragent (`hypragent hooks sync`). Do not hand-edit.\n"
        "set -eu\n"
        'repo_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"\n'
        'if [ -x "$repo_root/.venv/bin/hypragent" ]; then\n'
        f'  exec "$repo_root/.venv/bin/hypragent" {subcommand_args}\n'
        "fi\n"
        'if [ -f "$repo_root/uv.lock" ] '
        '&& grep -Fq \'name = "hypragent"\' "$repo_root/uv.lock"; then\n'
        f"  exec uv run --quiet hypragent {subcommand_args}\n"
        "fi\n"
        "if command -v hypragent >/dev/null 2>&1; then\n"
        f"  exec hypragent {subcommand_args}\n"
        "fi\n"
        f"exec uv run --quiet hypragent {subcommand_args}\n"
    )


def desired_hooks(config: HypragentConfig) -> dict[str, str]:
    """Return the exact managed `.githooks/*` scripts for the project config."""
    hooks = {
        ".githooks/commit-msg": _render_wrapper('commits check --hook --file "$1"'),
    }
    if config.commits.rewrite_revert_hook:
        hooks[".githooks/prepare-commit-msg"] = _render_wrapper(
            'commits prepare "$1" "${2:-}" "${3:-}"'
        )
    return hooks


def plan_hooks_sync(project_root: Path, config: HypragentConfig) -> list[HookPlan]:
    """Plan deterministic `.githooks/` wrapper updates and detect drift."""
    plans: list[HookPlan] = []
    for rel_path, expected in desired_hooks(config).items():
        target = project_root / rel_path
        drift: list[str] = []
        if not target.is_file():
            drift.append("file does not exist")
            status: HookPlanStatus = "create"
        else:
            actual = target.read_text(encoding="utf-8")
            is_exec = bool(target.stat().st_mode & stat.S_IXUSR)
            if actual != expected:
                drift.append("hook content drifted from hypragent template")
            if not is_exec:
                drift.append("hook file is not executable")
            status = "update" if drift else "unchanged"
        plans.append(
            HookPlan(
                path=rel_path,
                status=status,
                content=expected,
                drift_reasons=drift,
            )
        )
    return plans


def activate_git_hooks(project_root: Path) -> bool:
    """Configure `core.hooksPath = .githooks` locally when `.git` exists."""
    if not (project_root / ".git").exists():
        return False
    current = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if current.returncode == 0 and current.stdout.strip() == ".githooks":
        return False
    if current.returncode == 0 and current.stdout.strip():
        return False
    proc = subprocess.run(
        ["git", "config", "--local", "core.hooksPath", ".githooks"],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to set core.hooksPath: {proc.stderr.strip()}")
    return True


def sync_hooks(
    project_root: Path,
    config: HypragentConfig,
    *,
    dry_run: bool = False,
    activate: bool = True,
) -> list[HookPlan]:
    """Write managed `.githooks/` thin wrappers unless `dry_run` is True."""
    plans = plan_hooks_sync(project_root, config)
    if not dry_run:
        for plan in plans:
            if plan.status != "unchanged":
                atomic_write_text(
                    project_root / plan.path,
                    plan.content,
                    executable=True,
                )
        if activate:
            activate_git_hooks(project_root)
    return plans


def check_hooks(project_root: Path, config: HypragentConfig) -> list[str]:
    """Return human-readable drift messages for managed `.githooks/` files."""
    issues: list[str] = []
    for plan in plan_hooks_sync(project_root, config):
        for reason in plan.drift_reasons:
            issues.append(f"{plan.path}: {reason}")
    return issues
