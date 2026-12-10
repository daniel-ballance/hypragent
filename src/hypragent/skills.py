"""Managed bundled agent skill (`SKILL.md`) planner, syncer, and drift checker."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hypragent.config import HypragentConfig
from hypragent.fs import atomic_write_text
from hypragent.templates.skills import (
    BUNDLED_SKILLS,
    MANAGED_SKILL_MARKER,
    render_skill_markdown,
)

SkillPlanStatus = Literal["create", "update", "remove", "conflict", "unchanged"]


class SkillPlan(BaseModel):
    """Planned state for one managed bundled skill file."""

    slug: str
    path: str
    status: SkillPlanStatus
    content: str
    drift_reasons: list[str]


def is_managed_skill(content: str) -> bool:
    """Return True if a `SKILL.md` carries the hypragent management marker."""
    return MANAGED_SKILL_MARKER in content


def _plan_enabled_skill(
    project_root: Path, rel_path: str, slug: str, *, force: bool
) -> SkillPlan:
    expected = render_skill_markdown(slug)
    target = project_root / rel_path
    drift: list[str] = []
    status: SkillPlanStatus = "unchanged"
    if not target.is_file():
        drift.append("file does not exist")
        status = "create"
    else:
        actual = target.read_text(encoding="utf-8")
        if actual != expected:
            if is_managed_skill(actual) or force:
                drift.append("skill content drifted from hypragent template")
                status = "update"
            else:
                drift.append(
                    "existing unmanaged skill found (pass `--force` to replace)"
                )
                status = "conflict"
    return SkillPlan(
        slug=slug,
        path=rel_path,
        status=status,
        content=expected,
        drift_reasons=drift,
    )


def plan_skills_sync(
    project_root: Path,
    config: HypragentConfig,
    *,
    force: bool = False,
) -> list[SkillPlan]:
    """Plan deterministic bundled skill updates and detect drift."""
    enabled = list(dict.fromkeys(config.skills.enabled))
    unknown = [slug for slug in enabled if slug not in BUNDLED_SKILLS]
    if unknown:
        available = ", ".join(sorted(BUNDLED_SKILLS))
        raise ValueError(
            f"Unknown bundled skill(s) in [tool.hypragent.skills] enabled: "
            f"{', '.join(repr(slug) for slug in unknown)} (available: {available})."
        )

    target_dir = config.skills.target_dir
    plans = [
        _plan_enabled_skill(
            project_root, f"{target_dir}/{slug}/SKILL.md", slug, force=force
        )
        for slug in enabled
    ]

    for skill_file in sorted((project_root / target_dir).glob("*/SKILL.md")):
        slug = skill_file.parent.name
        if slug in enabled or not skill_file.is_file():
            continue
        if is_managed_skill(skill_file.read_text(encoding="utf-8")):
            plans.append(
                SkillPlan(
                    slug=slug,
                    path=f"{target_dir}/{slug}/SKILL.md",
                    status="remove",
                    content="",
                    drift_reasons=[
                        "stale managed skill present but not enabled in "
                        "`[tool.hypragent.skills]`"
                    ],
                )
            )
    return plans


def sync_skills(
    project_root: Path,
    config: HypragentConfig,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> list[SkillPlan]:
    """Write managed bundled skills (and drop stale ones) unless `dry_run`."""
    plans = plan_skills_sync(project_root, config, force=force)
    if dry_run:
        return plans
    for plan in plans:
        target = project_root / plan.path
        if plan.status in {"create", "update"}:
            atomic_write_text(target, plan.content)
        elif plan.status == "remove":
            target.unlink(missing_ok=True)
            if not any(target.parent.iterdir()):
                target.parent.rmdir()
    return plans


def check_skills(project_root: Path, config: HypragentConfig) -> list[str]:
    """Return human-readable drift messages for managed bundled skills."""
    return [
        f"{plan.path}: {reason}"
        for plan in plan_skills_sync(project_root, config)
        for reason in plan.drift_reasons
    ]
