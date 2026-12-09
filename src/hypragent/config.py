"""Declarative `[tool.hypragent]` / `package.json["hypragent"]` config loader."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Stack = Literal["python", "rust-pyo3", "typescript", "typescript-web"]
WebFramework = Literal["react", "svelte"]
Profile = Literal["lib", "cli", "api"]


def has_typescript_stack(stacks: Sequence[Stack]) -> bool:
    """Return True if TypeScript (pure or web) is enabled in `stacks`."""
    return "typescript" in stacks or "typescript-web" in stacks


def default_stacks() -> list[Stack]:
    """Return the default enabled stack list."""
    return ["python"]


def default_commit_types() -> list[str]:
    """Return the default policy list of allowed Conventional Commit types."""
    return [
        "feat",
        "fix",
        "refactor",
        "docs",
        "test",
        "perf",
        "chore",
        "ci",
        "build",
        "style",
        "revert",
    ]


class VSCodeConfig(BaseModel):
    """Workspace `.vscode/` parity settings."""

    model_config = ConfigDict(extra="forbid")

    sync: bool = True
    extra_recommendations: list[str] = Field(default_factory=list)
    extra_settings: dict[str, object] = Field(default_factory=dict)


class CommitsConfig(BaseModel):
    """Conventional Commits 1.0.0 policy settings.

    Spec MUST rules are always enforced. Options below configure stricter
    project policy and git-workflow best practices.
    """

    model_config = ConfigDict(extra="forbid")

    allowed_types: list[str] | None = Field(default_factory=default_commit_types)
    require_lowercase_type: bool = True
    require_lowercase_scope: bool = True
    forbid_trailing_period: bool = True
    max_header_length: int | None = 100
    max_line_length: int | None = 100
    forbid_bare_breaking_change: bool = True
    forbid_mid_body_breaking_change: bool = True
    allow_autosquash_in_hook: bool = True
    rewrite_revert_hook: bool = True


class PackageIndexConfig(BaseModel):
    """Generic custom Python package index written to `[[tool.uv.index]]`."""

    model_config = ConfigDict(extra="forbid")

    name: str = "custom"
    url: str
    default: bool = True


class HypragentConfig(BaseModel):
    """Top-level `hypragent` config loaded from `pyproject.toml` or `package.json`."""

    model_config = ConfigDict(extra="forbid")

    stacks: list[Stack] = Field(default_factory=default_stacks)
    web_framework: WebFramework | None = None
    web_dir: str = "."
    index: PackageIndexConfig | None = None
    vscode: VSCodeConfig = Field(default_factory=VSCodeConfig)
    commits: CommitsConfig = Field(default_factory=CommitsConfig)


def _infer_package_json_defaults(parsed: dict[str, object]) -> HypragentConfig:
    deps: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        table = parsed.get(section)
        if isinstance(table, dict):
            deps.update(str(k) for k in table)
    framework: WebFramework | None = None
    if "svelte" in deps:
        framework = "svelte"
    elif "react" in deps:
        framework = "react"
    return HypragentConfig(stacks=["typescript"], web_framework=framework)


def _load_package_json_config(package_json: Path) -> HypragentConfig:
    try:
        loaded: object = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to read {package_json}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"Expected JSON object in {package_json}.")

    raw_config = loaded.get("hypragent")
    if raw_config is None:
        return _infer_package_json_defaults(loaded)
    if not isinstance(raw_config, dict):
        raise ValueError(f'`"hypragent"` in {package_json} must be a JSON object.')

    merged = dict(raw_config)
    merged.setdefault("stacks", ["typescript"])
    try:
        return HypragentConfig.model_validate(merged)
    except ValidationError as exc:
        raise ValueError(f'Invalid `"hypragent"` in {package_json}:\n{exc}') from exc


def load_config(project_root: Path) -> HypragentConfig:
    """Load `hypragent` config from `pyproject.toml`, or `package.json` if TS-only."""
    pyproject_path = project_root / "pyproject.toml"
    if pyproject_path.is_file():
        try:
            parsed = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ValueError(f"Failed to read {pyproject_path}: {exc}") from exc

        tool_section = parsed.get("tool")
        if not isinstance(tool_section, dict):
            return HypragentConfig()

        raw_config = tool_section.get("hypragent")
        if raw_config is None:
            return HypragentConfig()
        if not isinstance(raw_config, dict):
            raise ValueError(
                f"[tool.hypragent] in {pyproject_path} must be a TOML table."
            )

        try:
            return HypragentConfig.model_validate(raw_config)
        except ValidationError as exc:
            raise ValueError(
                f"Invalid [tool.hypragent] in {pyproject_path}:\n{exc}"
            ) from exc

    package_json = project_root / "package.json"
    if package_json.is_file():
        return _load_package_json_config(package_json)

    return HypragentConfig()
