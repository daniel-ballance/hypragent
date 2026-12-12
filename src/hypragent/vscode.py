"""Workspace `.vscode/` parity planner, merger, syncer, and drift checker."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.fs import (
    atomic_write_text,
    format_json,
    format_jsonc_update,
    read_json_object,
)

PlanStatus = Literal["create", "update", "unchanged"]

_MACHINE_PATH_RE = re.compile(
    r"^(?:/(?:Users|home|root|opt/homebrew|usr/local|private/var)/"
    r"|[A-Za-z]:[/\\]"
    r"|~[/\\])"
)


class FilePlan(BaseModel):
    """Planned state for one managed `.vscode/` file."""

    path: str
    status: PlanStatus
    content: str
    drift_reasons: list[str]


def desired_extensions(config: HypragentConfig) -> list[str]:
    """Compute ordered, deduplicated VS Code extensions for the active stacks."""
    ordered: list[str] = []

    def add(extension_id: str) -> None:
        if extension_id not in ordered:
            ordered.append(extension_id)

    if "python" in config.stacks:
        add("ms-python.python")
        add("charliermarsh.ruff")
        add("astral-sh.ty")

    if "rust-pyo3" in config.stacks:
        add("rust-lang.rust-analyzer")

    if has_typescript_stack(config.stacks):
        add("oxc.oxc-vscode")
        if config.web_framework == "svelte":
            add("svelte.svelte-vscode")

    add("rvben.rumdl")
    if "python" in config.stacks or "rust-pyo3" in config.stacks:
        add("tamasfe.even-better-toml")

    for extra in config.vscode.extra_recommendations:
        add(extra)

    return ordered


def _ts_sdk_path(web_dir: str) -> str:
    cleaned = Path(web_dir.strip() or ".").as_posix().lstrip("./").strip("/")
    if not cleaned or cleaned == ".":
        return "node_modules/typescript/lib"
    return f"{cleaned}/node_modules/typescript/lib"


def desired_settings(config: HypragentConfig) -> dict[str, object]:
    """Compute hypragent-managed `.vscode/settings.json` keys for the active stacks."""
    settings: dict[str, object] = {
        "files.eol": "\n",
        "files.insertFinalNewline": True,
        "files.trimTrailingWhitespace": True,
        "editor.formatOnSave": True,
    }

    if "python" in config.stacks:
        settings.update(
            {
                "python.defaultInterpreterPath": "${workspaceFolder}/.venv",
                "python.languageServer": "None",
                "ty.disableLanguageServices": False,
                "python.testing.pytestEnabled": True,
                "python.testing.unittestEnabled": False,
                "[python]": {
                    "editor.defaultFormatter": "charliermarsh.ruff",
                    "editor.formatOnSave": True,
                    "editor.codeActionsOnSave": {
                        "source.fixAll.ruff": "explicit",
                        "source.organizeImports.ruff": "explicit",
                    },
                },
            }
        )

    if "rust-pyo3" in config.stacks:
        settings.update(
            {
                "rust-analyzer.check.command": "clippy",
                "rust-analyzer.check.extraArgs": [
                    "--all-targets",
                    "--",
                    "-D",
                    "warnings",
                ],
                "[rust]": {
                    "editor.defaultFormatter": "rust-lang.rust-analyzer",
                    "editor.formatOnSave": True,
                },
            }
        )

    if has_typescript_stack(config.stacks):
        oxc_actions: dict[str, object] = {"source.fixAll.oxc": "explicit"}
        oxc_code_block: dict[str, object] = {
            "editor.defaultFormatter": "oxc.oxc-vscode",
            "editor.formatOnSave": True,
            "editor.codeActionsOnSave": dict(oxc_actions),
        }
        settings.update(
            {
                "typescript.tsdk": _ts_sdk_path(config.web_dir),
                "oxc.typeAware": True,
                "[typescript]": dict(oxc_code_block),
                "[typescriptreact]": dict(oxc_code_block),
                "[javascript]": dict(oxc_code_block),
                "[javascriptreact]": dict(oxc_code_block),
                "[json]": {
                    "editor.defaultFormatter": "oxc.oxc-vscode",
                    "editor.formatOnSave": True,
                },
                "[css]": {
                    "editor.defaultFormatter": "oxc.oxc-vscode",
                    "editor.formatOnSave": True,
                },
            }
        )
        if config.web_framework == "svelte":
            settings["[svelte]"] = {
                "editor.defaultFormatter": "oxc.oxc-vscode",
                "editor.formatOnSave": True,
                "editor.codeActionsOnSave": dict(oxc_actions),
            }

    settings["[markdown]"] = {
        "editor.defaultFormatter": "rvben.rumdl",
        "editor.formatOnSave": True,
        "editor.codeActionsOnSave": {"source.fixAll.rumdl": "explicit"},
        "files.trimTrailingWhitespace": False,
    }
    if "python" in config.stacks or "rust-pyo3" in config.stacks:
        settings["[toml]"] = {"editor.formatOnSave": True}

    if config.vscode.extra_settings:
        settings = merge_settings(settings, config.vscode.extra_settings)

    return settings


def merge_settings(
    existing: dict[str, object],
    managed: dict[str, object],
) -> dict[str, object]:
    """Recursively merge managed keys without clobbering unrelated user keys."""
    merged: dict[str, object] = deepcopy(existing)
    for key, managed_val in managed.items():
        current_val = merged.get(key)
        if isinstance(current_val, dict) and isinstance(managed_val, dict):
            current_dict = {str(k): v for k, v in current_val.items()}
            managed_dict = {str(k): v for k, v in managed_val.items()}
            merged[key] = merge_settings(current_dict, managed_dict)
        else:
            merged[key] = deepcopy(managed_val)
    return merged


def merge_extensions(
    existing: dict[str, object],
    required: list[str],
) -> dict[str, object]:
    """Ensure required extension IDs appear in `recommendations`, keeping extras."""
    merged: dict[str, object] = deepcopy(existing)
    raw_recs = existing.get("recommendations")
    existing_recs = (
        [item for item in raw_recs if isinstance(item, str)]
        if isinstance(raw_recs, list)
        else []
    )

    combined: list[str] = []
    if set(required).issubset(set(existing_recs)):
        # Already contains all required entries; keep existing order deduplicated.
        source = tuple(existing_recs)
    else:
        source = (*required, *existing_recs)
    for ext in source:
        if ext not in combined:
            combined.append(ext)

    merged["recommendations"] = combined
    return merged


def _values_equal_strict(actual: object, expected: object) -> bool:
    """Strict JSON scalar/container comparison (distinguishes `1` from `True`)."""
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _values_equal_strict(a, b) for a, b in zip(actual, expected, strict=True)
        )
    if isinstance(actual, dict) and isinstance(expected, dict):
        return set(actual.keys()) == set(expected.keys()) and all(
            _values_equal_strict(actual[k], expected[k]) for k in expected
        )
    return actual == expected


def _settings_drift(
    existing: dict[str, object],
    managed: dict[str, object],
    prefix: str = "",
) -> list[str]:
    reasons: list[str] = []
    for key, expected in managed.items():
        dotted = f"{prefix}.{key}" if prefix else key
        if key not in existing:
            reasons.append(f"missing setting `{dotted}`")
            continue
        actual = existing[key]
        if isinstance(expected, dict):
            if not isinstance(actual, dict):
                reasons.append(f"setting `{dotted}` should be a JSON object")
                continue
            actual_dict = {str(k): v for k, v in actual.items()}
            expected_dict = {str(k): v for k, v in expected.items()}
            reasons.extend(_settings_drift(actual_dict, expected_dict, dotted))
        elif not _values_equal_strict(actual, expected):
            reasons.append(f"setting `{dotted}` is {actual!r}, expected {expected!r}")
    return reasons


def _hardcoded_path_issues(value: object, prefix: str = "") -> list[str]:
    """Flag machine-specific absolute paths in `.vscode/settings.json`."""
    if isinstance(value, str):
        if _MACHINE_PATH_RE.match(value.strip()):
            return [
                f"setting `{prefix}` contains machine-specific path {value!r}; "
                "use a workspace-relative path or `${workspaceFolder}`"
            ]
        return []
    if isinstance(value, list):
        issues: list[str] = []
        for idx, item in enumerate(value):
            issues.extend(_hardcoded_path_issues(item, f"{prefix}[{idx}]"))
        return issues
    if isinstance(value, dict):
        issues = []
        for key, item in value.items():
            dotted = f"{prefix}.{key}" if prefix else str(key)
            issues.extend(_hardcoded_path_issues(item, dotted))
        return issues
    return []


def _extensions_drift(existing: dict[str, object], required: list[str]) -> list[str]:
    raw_recs = existing.get("recommendations")
    if not isinstance(raw_recs, list):
        return ["missing `recommendations` list"]
    present = {item for item in raw_recs if isinstance(item, str)}
    return [f"missing extension `{ext}`" for ext in required if ext not in present]


def plan_vscode_sync(project_root: Path, config: HypragentConfig) -> list[FilePlan]:
    """Plan deterministic `.vscode/` settings and extensions updates."""
    if not config.vscode.sync:
        return []

    vscode_dir = project_root / ".vscode"
    plans: list[FilePlan] = []

    settings_path = vscode_dir / "settings.json"
    managed_settings = desired_settings(config)
    if settings_path.is_file():
        current_settings = read_json_object(settings_path)
        managed_drift = _settings_drift(current_settings, managed_settings)
        drift = [*managed_drift, *_hardcoded_path_issues(current_settings)]
        merged_settings = merge_settings(current_settings, managed_settings)
        current_text = settings_path.read_text(encoding="utf-8")
        status: PlanStatus = "update" if managed_drift else "unchanged"
        rendered = (
            format_jsonc_update(current_text, merged_settings)
            if managed_drift
            else current_text
        )
    else:
        drift = ["file does not exist", *_hardcoded_path_issues(managed_settings)]
        rendered = format_json(managed_settings)
        status = "create"
    plans.append(
        FilePlan(
            path=".vscode/settings.json",
            status=status,
            content=rendered,
            drift_reasons=drift,
        )
    )

    ext_path = vscode_dir / "extensions.json"
    required_exts = desired_extensions(config)
    if ext_path.is_file():
        current_exts = read_json_object(ext_path)
        ext_drift = _extensions_drift(current_exts, required_exts)
        merged_exts = merge_extensions(current_exts, required_exts)
        ext_current_text = ext_path.read_text(encoding="utf-8")
        ext_status: PlanStatus = "update" if ext_drift else "unchanged"
        ext_rendered = (
            format_jsonc_update(ext_current_text, merged_exts)
            if ext_drift
            else ext_current_text
        )
    else:
        ext_drift = ["file does not exist"]
        ext_rendered = format_json({"recommendations": required_exts})
        ext_status = "create"
    plans.append(
        FilePlan(
            path=".vscode/extensions.json",
            status=ext_status,
            content=ext_rendered,
            drift_reasons=ext_drift,
        )
    )

    return plans


def sync_vscode(
    project_root: Path,
    config: HypragentConfig,
    *,
    dry_run: bool = False,
) -> list[FilePlan]:
    """Write `.vscode/` parity files unless `dry_run` is True or `vscode.sync=False`."""
    plans = plan_vscode_sync(project_root, config)
    if not dry_run:
        for plan in plans:
            if plan.status != "unchanged":
                atomic_write_text(project_root / plan.path, plan.content)
    return plans


def check_vscode(project_root: Path, config: HypragentConfig) -> list[str]:
    """Return drift messages for `.vscode/` files (empty list means in sync)."""
    if not config.vscode.sync:
        return []
    return [
        f"{plan.path}: {reason}"
        for plan in plan_vscode_sync(project_root, config)
        for reason in plan.drift_reasons
    ]
