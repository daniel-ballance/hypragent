"""Managed `.githooks/` thin wrapper planner, syncer, and drift checker."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hypragent.config import HypragentConfig
from hypragent.fs import atomic_write_text

MANAGED_HOOK_MARKER = "# Managed by hypragent (`hypragent hooks sync`)."
HYPRAGENT_INSTALL_URL = "git+https://github.com/daniel-ballance/hypragent.git"

HookPlanStatus = Literal["create", "update", "remove", "conflict", "unchanged"]
HookActivationStatus = Literal[
    "activated",
    "would_activate",
    "already_active",
    "skipped_subdirectory",
    "skipped_existing_hooks",
    "skipped_multi_worktree",
    "skipped_custom",
    "no_git",
    "skipped_disabled",
]


class HookPlan(BaseModel):
    """Planned state for one managed git hook script."""

    path: str
    status: HookPlanStatus
    content: str
    drift_reasons: list[str]


class HookActivationResult(BaseModel):
    """Outcome (or dry-run plan) of configuring `core.hooksPath` in git."""

    status: HookActivationStatus
    message: str | None = None


class HookSyncResult(BaseModel):
    """Combined hook file plan and git `core.hooksPath` activation outcome."""

    plans: list[HookPlan]
    activation: HookActivationResult


def _render_wrapper(subcommand_args: str, *, fail_open: bool) -> str:
    install_cmd = f"uv tool install {HYPRAGENT_INSTALL_URL}"
    missing_action = (
        "  echo 'hypragent warning: hypragent not found on PATH; skipping "
        f"prepare-commit-msg (install via `{install_cmd}`).' >&2\n"
        "  exit 0\n"
        if fail_open
        else "  echo 'hypragent error: hypragent not found on PATH. "
        f"Install via `{install_cmd}` or run inside a project venv.' >&2\n"
        "  exit 127\n"
    )
    return (
        "#!/usr/bin/env sh\n"
        f"{MANAGED_HOOK_MARKER} Do not hand-edit.\n"
        "set -eu\n"
        'repo_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"\n'
        'if [ -x "$repo_root/.venv/bin/hypragent" ]; then\n'
        f'  exec "$repo_root/.venv/bin/hypragent" {subcommand_args}\n'
        "fi\n"
        'if [ -x "$repo_root/.venv/Scripts/hypragent.exe" ]; then\n'
        f'  exec "$repo_root/.venv/Scripts/hypragent.exe" {subcommand_args}\n'
        "fi\n"
        'if [ -f "$repo_root/uv.lock" ] '
        '&& grep -Fq \'name = "hypragent"\' "$repo_root/uv.lock"; then\n'
        f"  exec uv run --quiet hypragent {subcommand_args}\n"
        "fi\n"
        "if command -v hypragent >/dev/null 2>&1; then\n"
        f"  exec hypragent {subcommand_args}\n"
        "fi\n"
        f"{missing_action}"
    )


def desired_hooks(config: HypragentConfig) -> dict[str, str]:
    """Return the exact managed `.githooks/*` scripts for the project config."""
    hooks = {
        ".githooks/commit-msg": _render_wrapper(
            'commits check "$repo_root" --hook --file "$1"',
            fail_open=False,
        ),
    }
    if config.commits.rewrite_revert_hook:
        hooks[".githooks/prepare-commit-msg"] = _render_wrapper(
            'commits prepare --path "$repo_root" "$1" "${2:-}" "${3:-}"',
            fail_open=True,
        )
    return hooks


def is_managed_hook(content: str) -> bool:
    """Return True if a hook file carries the hypragent management marker."""
    return MANAGED_HOOK_MARKER in content


def plan_hooks_sync(
    project_root: Path,
    config: HypragentConfig,
    *,
    force: bool = False,
) -> list[HookPlan]:
    """Plan deterministic `.githooks/` wrapper updates and detect drift."""
    plans: list[HookPlan] = []
    wanted = desired_hooks(config)
    for rel_path, expected in wanted.items():
        target = project_root / rel_path
        drift: list[str] = []
        if not target.is_file():
            drift.append("file does not exist")
            status: HookPlanStatus = "create"
        else:
            actual = target.read_text(encoding="utf-8")
            if not is_managed_hook(actual) and not force:
                drift.append(
                    "existing unmanaged hook found (pass `--force` to replace)"
                )
                status = "conflict"
            else:
                if actual != expected:
                    drift.append("hook content drifted from hypragent template")
                if os.name == "posix" and not bool(
                    target.stat().st_mode & stat.S_IXUSR
                ):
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

    stale_prepare = project_root / ".githooks" / "prepare-commit-msg"
    if not config.commits.rewrite_revert_hook and stale_prepare.is_file():
        actual = stale_prepare.read_text(encoding="utf-8")
        if is_managed_hook(actual):
            plans.append(
                HookPlan(
                    path=".githooks/prepare-commit-msg",
                    status="remove",
                    content="",
                    drift_reasons=[
                        "stale managed hook present while `rewrite_revert_hook = false`"
                    ],
                )
            )
    return plans


def git_toplevel(project_root: Path) -> Path | None:
    """Return the enclosing git worktree toplevel directory, or None if not in git."""
    probe = project_root.resolve()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not probe.is_dir():
        return None
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=probe,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    return Path(raw).resolve() if raw else None


def is_inside_git_worktree(project_root: Path) -> bool:
    """Return True if `project_root` is inside a git working tree."""
    return git_toplevel(project_root) is not None


def detect_existing_git_hooks(repo_root: Path) -> list[str]:
    """Return active non-sample hook filenames in the repo's default `.git/hooks/`."""
    proc = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks"],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    raw_dir = proc.stdout.strip()
    if not raw_dir:
        return []
    hooks_dir = Path(raw_dir)
    if not hooks_dir.is_absolute():
        hooks_dir = (repo_root / hooks_dir).resolve()
    if not hooks_dir.is_dir():
        return []
    return sorted(
        entry.name
        for entry in hooks_dir.iterdir()
        if entry.is_file() and not entry.name.endswith(".sample")
    )


def list_git_worktrees(project_root: Path) -> list[Path]:
    """Return non-bare worktree roots registered for this git repository."""
    proc = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return []

    worktrees: list[Path] = []
    current_path: Path | None = None
    is_bare = False
    for line in [*proc.stdout.splitlines(), ""]:
        if line == "":
            if current_path is not None and not is_bare:
                worktrees.append(current_path)
            current_path = None
            is_bare = False
        elif line.startswith("worktree "):
            current_path = Path(line[len("worktree ") :].strip())
        elif line.strip() == "bare":
            is_bare = True
    return worktrees


def _effective_hooks_path(project_root: Path) -> str:
    proc = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _worktree_config_enabled(project_root: Path) -> bool:
    proc = subprocess.run(
        ["git", "config", "--bool", "--get", "extensions.worktreeConfig"],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0 and proc.stdout.strip().lower() == "true"


def plan_hook_activation(
    project_root: Path,
    *,
    skip_if_multi_worktree: bool = False,
    force: bool = False,
) -> HookActivationResult:
    """Preview `core.hooksPath` activation without mutating git configuration."""
    resolved = project_root.resolve()
    toplevel = git_toplevel(resolved)
    if toplevel is None:
        return HookActivationResult(status="no_git")

    if resolved != toplevel:
        return HookActivationResult(
            status="skipped_subdirectory",
            message=(
                "Skipped setting git core.hooksPath because this project is inside "
                f"parent git repository `{toplevel}` (manage hooks at the repo root)."
            ),
        )

    existing = _effective_hooks_path(resolved)
    if existing == ".githooks":
        return HookActivationResult(status="already_active")
    if existing:
        return HookActivationResult(
            status="skipped_custom",
            message=f"Kept existing git core.hooksPath={existing!r}.",
        )

    if not force:
        existing_default_hooks = detect_existing_git_hooks(toplevel)
        if existing_default_hooks:
            names = ", ".join(existing_default_hooks)
            return HookActivationResult(
                status="skipped_existing_hooks",
                message=(
                    "Skipped setting core.hooksPath=.githooks because existing "
                    f"`.git/hooks/` scripts were detected ({names}); run "
                    "`hypragent hooks sync --force` to switch."
                ),
            )

    worktrees = list_git_worktrees(resolved)
    use_worktree_scope = _worktree_config_enabled(resolved)
    if skip_if_multi_worktree and len(worktrees) > 1 and not use_worktree_scope:
        return HookActivationResult(
            status="skipped_multi_worktree",
            message=(
                "Skipped setting shared git core.hooksPath=.githooks because "
                f"{len(worktrees)} git worktrees share this repo config. "
                "Run `hypragent hooks sync` once all worktrees have `.githooks/` "
                "(or enable `extensions.worktreeConfig`)."
            ),
        )

    scope_desc = "worktree git config" if use_worktree_scope else "git config"
    return HookActivationResult(
        status="would_activate",
        message=f"Would set {scope_desc} core.hooksPath=.githooks.",
    )


def activate_git_hooks(
    project_root: Path,
    *,
    skip_if_multi_worktree: bool = False,
    force: bool = False,
) -> HookActivationResult:
    """Configure `core.hooksPath = .githooks` safely (root-only, non-destructive)."""
    plan = plan_hook_activation(
        project_root,
        skip_if_multi_worktree=skip_if_multi_worktree,
        force=force,
    )
    if plan.status != "would_activate":
        return plan

    resolved = project_root.resolve()
    use_worktree_scope = _worktree_config_enabled(resolved)
    scope_flag = "--worktree" if use_worktree_scope else "--local"
    proc = subprocess.run(
        ["git", "config", scope_flag, "core.hooksPath", ".githooks"],
        cwd=resolved,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to set core.hooksPath: {proc.stderr.strip()}")

    if use_worktree_scope:
        return HookActivationResult(
            status="activated",
            message="Set worktree git config core.hooksPath=.githooks.",
        )

    worktrees = list_git_worktrees(resolved)
    missing_siblings = [
        wt
        for wt in worktrees
        if wt.resolve() != resolved and not (wt / ".githooks").is_dir()
    ]
    if missing_siblings:
        return HookActivationResult(
            status="activated",
            message=(
                "Set shared git config core.hooksPath=.githooks "
                f"(warning: {len(missing_siblings)} sibling worktree(s) lack "
                "`.githooks/` and will run no hooks until synced)."
            ),
        )
    return HookActivationResult(
        status="activated",
        message="Set git config core.hooksPath=.githooks.",
    )


def sync_hooks(
    project_root: Path,
    config: HypragentConfig,
    *,
    dry_run: bool = False,
    activate: bool = True,
    skip_if_multi_worktree: bool = False,
    force: bool = False,
) -> HookSyncResult:
    """Write managed `.githooks/` thin wrappers unless `dry_run` is True."""
    plans = plan_hooks_sync(project_root, config, force=force)
    if not dry_run:
        for plan in plans:
            if plan.status in {"create", "update"}:
                atomic_write_text(
                    project_root / plan.path,
                    plan.content,
                    executable=True,
                )
            elif plan.status == "remove":
                (project_root / plan.path).unlink(missing_ok=True)
    if not activate:
        return HookSyncResult(
            plans=plans,
            activation=HookActivationResult(status="skipped_disabled"),
        )
    if dry_run:
        activation = plan_hook_activation(
            project_root,
            skip_if_multi_worktree=skip_if_multi_worktree,
            force=force,
        )
        return HookSyncResult(plans=plans, activation=activation)
    activation = activate_git_hooks(
        project_root,
        skip_if_multi_worktree=skip_if_multi_worktree,
        force=force,
    )
    return HookSyncResult(plans=plans, activation=activation)


def check_hooks(project_root: Path, config: HypragentConfig) -> list[str]:
    """Return human-readable drift messages for managed `.githooks/` files."""
    return [
        f"{plan.path}: {reason}"
        for plan in plan_hooks_sync(project_root, config)
        for reason in plan.drift_reasons
    ]


def hook_activation_warning(project_root: Path) -> str | None:
    """Return a non-fatal warning if git hooks are inactive or in a subdirectory."""
    resolved = project_root.resolve()
    toplevel = git_toplevel(resolved)
    if toplevel is None:
        return None
    if resolved != toplevel:
        return (
            f"Project is inside parent git repo `{toplevel}`; `.githooks/` here is "
            "not active unless hooks are configured at the repository root."
        )
    active = _effective_hooks_path(resolved)
    if active != ".githooks":
        return (
            "Git hooks are not active (`core.hooksPath` is "
            f"{active or '<unset>'!r}); run `hypragent hooks sync` to activate."
        )
    return None
