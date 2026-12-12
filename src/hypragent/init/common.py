"""Shared models, subprocess helpers, and plan-then-apply utilities for `init`."""

from __future__ import annotations

import difflib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from hypragent.config import (
    HypragentConfig,
    PackageIndexConfig,
    Profile,
    Stack,
    WebFramework,
    default_stacks,
)
from hypragent.fs import atomic_write_text, clean_subprocess_env
from hypragent.gate import run_stage1_gate
from hypragent.hooks import HookPlan, is_inside_git_worktree

PrimaryStack = Literal["auto", "python", "typescript"]

ActionKind = Literal[
    "created",
    "updated",
    "unchanged",
    "skipped_existing",
    "conflict",
    "removed",
    "would_create",
    "would_update",
    "would_remove",
]


class InitOptions(BaseModel):
    """Inputs for bootstrapping or adopting a repository."""

    target_dir: Path
    name: str | None = None
    primary_stack: PrimaryStack = "auto"
    profile: Profile = "lib"
    stacks: list[Stack] = Field(default_factory=default_stacks)
    web_framework: WebFramework | None = None
    web_dir: str | None = None
    python_version: str | None = None
    index: PackageIndexConfig | None = None
    with_ci: bool | None = None
    with_db: bool = False
    dry_run: bool = False
    verify: bool = True


class FileAction(BaseModel):
    """Summary of one file touched (or planned) by `hypragent init`."""

    path: str
    kind: ActionKind
    diff: str | None = None


class InitResult(BaseModel):
    """Structured result of `hypragent init`."""

    ok: bool = True
    mode: Literal["greenfield", "brownfield"]
    project_root: str
    project_name: str
    package_name: str
    actions: list[FileAction]
    notes: list[str] = Field(default_factory=list)
    verified: bool = False
    verify_steps: list[str] = Field(default_factory=list)
    failed_step: str | None = None
    verify_error: str | None = None


@dataclass(slots=True, frozen=True)
class PlannedWrite:
    """One validated, in-memory planned file operation."""

    target: Path
    display_path: str
    content: str | None
    kind: ActionKind
    executable: bool = False
    diff: str | None = None


def render_unified_diff(
    display_path: str,
    old_text: str,
    new_text: str,
    *,
    max_lines: int = 40,
) -> str:
    """Return a concise unified diff for `--dry-run` update previews."""
    lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{display_path}",
            tofile=f"b/{display_path}",
            lineterm="",
            n=2,
        )
    )
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines
        lines = [*lines[:max_lines], f"... ({omitted} more diff line(s) omitted)"]
    return "\n".join(lines)


def run_cmd(argv: list[str], cwd: Path) -> None:
    """Run an external command with a clean uv environment, raising on failure."""
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=clean_subprocess_env(),
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
        details = "\n".join(parts)
        raise RuntimeError(
            f"Command `{' '.join(argv)}` failed (exit {proc.returncode}):\n{details}"
        )


def validate_safe_web_dir(root: Path, raw_web_dir: str) -> str:
    """Validate that `web_dir` resolves strictly inside `root`."""
    cleaned = raw_web_dir.strip()
    if not cleaned or cleaned == ".":
        return "."
    candidate = Path(cleaned)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(
            f"`web_dir` must be a relative path inside the repository: {raw_web_dir!r}."
        )
    resolved_root = root.resolve()
    resolved_target = (resolved_root / candidate).resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(
            f"`web_dir` escapes repository root: {raw_web_dir!r}."
        ) from exc
    return candidate.as_posix().lstrip("./") or "."


def plan_seed_file(
    root: Path,
    rel_path: str,
    content: str,
    *,
    path_prefix: str = "",
    overwrite: bool = False,
    dry_run: bool = False,
    executable: bool = False,
) -> PlannedWrite:
    """Compute a planned create/update/skip action without writing to disk."""
    display = f"{path_prefix}{rel_path}"
    target = root / rel_path
    exists = target.is_file()
    if exists and not overwrite:
        return PlannedWrite(target, display, None, "skipped_existing")
    existing_text = target.read_text(encoding="utf-8") if exists else ""
    if exists and existing_text == content:
        return PlannedWrite(target, display, None, "unchanged")
    if dry_run:
        kind: ActionKind = "would_update" if exists else "would_create"
        diff = render_unified_diff(display, existing_text, content) if exists else None
        return PlannedWrite(
            target, display, None, kind, executable=executable, diff=diff
        )
    kind = "updated" if exists else "created"
    return PlannedWrite(target, display, content, kind, executable=executable)


def plan_merged_file(
    target: Path,
    display_path: str,
    merged_content: str,
    *,
    dry_run: bool,
) -> PlannedWrite:
    """Compute a planned write for a merged manifest file without touching disk."""
    exists = target.is_file()
    existing_text = target.read_text(encoding="utf-8") if exists else ""
    if exists and existing_text == merged_content:
        return PlannedWrite(target, display_path, None, "unchanged")
    if dry_run:
        kind: ActionKind = "would_update" if exists else "would_create"
        diff = (
            render_unified_diff(display_path, existing_text, merged_content)
            if exists
            else None
        )
        return PlannedWrite(target, display_path, None, kind, diff=diff)
    kind = "updated" if exists else "created"
    return PlannedWrite(target, display_path, merged_content, kind)


def apply_planned_writes(writes: list[PlannedWrite]) -> list[FileAction]:
    """Commit all planned writes to disk and return their recorded `FileAction`s."""
    actions: list[FileAction] = []
    for item in writes:
        if item.content is not None:
            atomic_write_text(item.target, item.content, executable=item.executable)
        actions.append(
            FileAction(path=item.display_path, kind=item.kind, diff=item.diff)
        )
    return actions


def preview_plan_action(
    root: Path,
    rel_path: str,
    status: str,
    new_content: str,
    *,
    dry_run: bool,
) -> FileAction:
    """Build a `FileAction` from a sync plan, attaching unified diff on dry-run."""
    kind = plan_status_to_action(status, dry_run=dry_run)
    diff: str | None = None
    if dry_run and kind == "would_update":
        target = root / rel_path
        if target.is_file():
            diff = render_unified_diff(
                rel_path, target.read_text(encoding="utf-8"), new_content
            )
    return FileAction(path=rel_path, kind=kind, diff=diff)


def plan_status_to_action(status: str, *, dry_run: bool) -> ActionKind:
    """Translate a `FilePlan` / `HookPlan` status to an `ActionKind`."""
    if status == "unchanged":
        return "unchanged"
    if status == "conflict":
        return "conflict"
    if status == "remove":
        return "would_remove" if dry_run else "removed"
    if dry_run:
        return "would_create" if status == "create" else "would_update"
    return "created" if status == "create" else "updated"


def hook_conflict_notes(plans: list[HookPlan]) -> list[str]:
    """Build user-facing notes for any unmanaged custom hooks preserved by init."""
    return [
        f"Preserved existing unmanaged hook `{plan.path}` "
        "(run `hypragent hooks sync --force` to adopt hypragent's wrapper)."
        for plan in plans
        if plan.status == "conflict"
    ]


def has_github_remote(root: Path) -> bool:
    """Return True if `root` is inside a git repo with a `github.com` remote."""
    if not is_inside_git_worktree(root):
        return False
    proc = subprocess.run(
        ["git", "remote", "-v"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0 and "github.com" in proc.stdout.lower()


def should_seed_ci(
    root: Path,
    with_ci: bool | None,
    *,
    has_custom_index: bool = False,
) -> tuple[bool, str | None]:
    """Determine whether to seed `.github/workflows/ci.yml` plus any note."""
    if with_ci is True:
        return True, None
    if with_ci is False:
        return False, None
    if has_custom_index:
        return (
            False,
            "Skipped `.github/workflows/ci.yml` because a custom package index is "
            "configured (pass `--ci` to seed it explicitly).",
        )
    if has_github_remote(root):
        return True, None
    return (
        False,
        "Skipped `.github/workflows/ci.yml` (no `github.com` remote detected; "
        "pass `--ci` to seed it).",
    )


def run_init_verification(
    root: Path,
    config: HypragentConfig,
    *,
    enabled: bool,
    dry_run: bool,
) -> tuple[bool, bool, list[str], str | None, str | None]:
    """Run the unified Stage 1 gate after init when verification is enabled."""
    if not enabled or dry_run:
        return True, False, [], None, None
    gate = run_stage1_gate(root, config, include_sync=True, fail_fast=True)
    passed = [step.name for step in gate.steps if step.status == "pass"]
    if gate.ok:
        return True, True, passed, None, None
    error_detail: str | None = None
    if gate.failed_step == "no checks ran":
        error_detail = "No checks ran. Review gate.skip."
    elif gate.steps:
        last = gate.steps[-1]
        error_detail = f"Step `{last.name}` (`{last.command}`) failed:\n{last.output}"
    error_detail = (
        f"{error_detail}\nSetup changes remain on disk. Review the listed files, "
        "fix the failure and rerun hypragent gate --sync at the project root."
    )
    return False, False, passed, gate.failed_step, error_detail
