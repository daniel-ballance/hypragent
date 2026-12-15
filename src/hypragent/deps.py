"""Stage 0 dependency lockfile reader, shim joiner, and latest-GA audit."""

from __future__ import annotations

import http.client
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from hypragent.config import (
    HypragentConfig,
    has_typescript_stack,
    resolve_project_root,
)
from hypragent.fs import read_json_object
from hypragent.locks import pnpm_root
from hypragent.shims import ShimEntry, index_shims

Ecosystem = Literal["python", "npm"]

_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PNPM_PKG_RE = re.compile(r"^\s{2}['\"]?/?(@?[^@:'\"]+)@([^'\":(]+)")
_PNPM_IMPORTER_DEP_SECTIONS = frozenset(
    {"dependencies:", "devDependencies:", "optionalDependencies:"}
)


class DependencyStatus(BaseModel):
    """Status of one locked direct or shim-referenced dependency."""

    ecosystem: Ecosystem
    name: str
    locked_version: str | None = None
    locked_versions: list[str] = Field(default_factory=list)
    latest_version: str | None = None
    outdated: bool = False
    shims: list[ShimEntry] = Field(default_factory=list)


class DepAuditReport(BaseModel):
    """Structured Stage 0 dependency and shim-join report."""

    ok: bool
    offline: bool
    dependencies: list[DependencyStatus] = Field(default_factory=list)
    active_shims: list[ShimEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _norm_py_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).strip("-").lower()


def _read_uv_lock_versions(lock_path: Path) -> dict[str, list[str]]:
    if not lock_path.is_file():
        return {}
    parsed = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    packages = parsed.get("package")
    if not isinstance(packages, list):
        return {}
    versions: dict[str, list[str]] = {}
    for pkg in packages:
        if isinstance(pkg, dict):
            name = pkg.get("name")
            version = pkg.get("version")
            if isinstance(name, str) and isinstance(version, str):
                versions.setdefault(_norm_py_name(name), []).append(version)
    return versions


def _extract_req_names(items: object) -> list[str]:
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for req in items:
        if isinstance(req, str):
            match = _REQ_NAME_RE.match(req)
            if match:
                names.append(_norm_py_name(match.group(1)))
    return names


def _read_direct_python_deps(pyproject_path: Path) -> list[str]:
    if not pyproject_path.is_file():
        return []
    parsed = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    names: set[str] = set()
    project = parsed.get("project")
    if isinstance(project, dict):
        names.update(_extract_req_names(project.get("dependencies")))
        opt_deps = project.get("optional-dependencies")
        if isinstance(opt_deps, dict):
            for group_items in opt_deps.values():
                names.update(_extract_req_names(group_items))
    dep_groups = parsed.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_items in dep_groups.values():
            names.update(_extract_req_names(group_items))
    return sorted(names)


def _strip_yaml_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


@dataclass(slots=True)
class _ImporterParserState:
    in_importers: bool = False
    in_importer: bool = False
    in_dep_section: bool = False
    current_pkg: str | None = None


def _parse_pnpm_importer(lines: list[str], importer: str) -> dict[str, str]:
    """Read one workspace package's resolved versions from `pnpm-lock.yaml`."""
    versions: dict[str, str] = {}
    state = _ImporterParserState()

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            state.in_importers = stripped == "importers:"
            state.in_importer = False
            state.in_dep_section = False
            state.current_pkg = None
            continue
        if not state.in_importers:
            continue
        if indent == 2:
            key = _strip_yaml_quotes(stripped.rstrip(":"))
            state.in_importer = key == importer
            state.in_dep_section = False
            state.current_pkg = None
        elif state.in_importer and indent == 4:
            state.in_dep_section = stripped in _PNPM_IMPORTER_DEP_SECTIONS
            state.current_pkg = None
        elif state.in_dep_section and indent == 6 and stripped.endswith(":"):
            state.current_pkg = _strip_yaml_quotes(stripped[:-1])
        elif (
            state.in_dep_section
            and state.current_pkg is not None
            and indent == 8
            and stripped.startswith("version:")
        ):
            raw_ver = _strip_yaml_quotes(stripped[len("version:") :].strip())
            clean_ver = raw_ver.split("(", 1)[0].strip()
            if clean_ver:
                versions[state.current_pkg] = clean_ver
    return versions


def _read_pnpm_lock_versions(lock_path: Path, importer: str) -> dict[str, list[str]]:
    if not lock_path.is_file():
        return {}
    lines = lock_path.read_text(encoding="utf-8").splitlines()
    versions: dict[str, list[str]] = {}
    in_packages = False
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace():
            in_packages = stripped == "packages:"
            continue
        if not in_packages:
            continue
        match = _PNPM_PKG_RE.match(line)
        if match:
            name, ver = match.group(1).strip(), match.group(2).strip()
            versions.setdefault(name, []).append(ver)
    # Selected importer versions take precedence over multi-version `packages:` entries.
    versions.update({k: [v] for k, v in _parse_pnpm_importer(lines, importer).items()})
    return versions


def _read_direct_npm_deps(package_json: Path) -> list[str]:
    if not package_json.is_file():
        return []
    data = read_json_object(package_json)
    names: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        table = data.get(section)
        if isinstance(table, dict):
            names.update(str(k) for k in table)
    return sorted(names)


def _fetch_json_https(
    host: str, path: str, *, timeout: float = 5.0
) -> dict[str, object] | None:
    conn = http.client.HTTPSConnection(host, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Accept": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        loaded: object = json.loads(resp.read().decode("utf-8"))
        if not isinstance(loaded, dict):
            return None
        normalized: dict[str, object] = {str(k): v for k, v in loaded.items()}
        return normalized
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        conn.close()


def _fetch_pypi_latest(name: str) -> str | None:
    payload = _fetch_json_https("pypi.org", f"/pypi/{quote(name)}/json")
    if payload is None:
        return None
    info = payload.get("info")
    if isinstance(info, dict):
        ver = info.get("version")
        if isinstance(ver, str):
            return ver
    return None


def _fetch_npm_latest(name: str) -> str | None:
    payload = _fetch_json_https(
        "registry.npmjs.org", f"/{quote(name, safe='@/')}/latest"
    )
    if payload is None:
        return None
    ver = payload.get("version")
    return ver if isinstance(ver, str) else None


def _audit_python_deps(
    root: Path,
    shims_by_pkg: dict[str, list[ShimEntry]],
    *,
    offline: bool,
    statuses: list[DependencyStatus],
    warnings: list[str],
) -> None:
    locked_py = _read_uv_lock_versions(root / "uv.lock")
    direct_py = set(_read_direct_python_deps(root / "pyproject.toml"))
    direct_py.update(shims_by_pkg.keys() & locked_py.keys())
    for name in sorted(direct_py):
        versions = locked_py.get(name, [])
        locked = versions[-1] if versions else None
        latest = None if offline else _fetch_pypi_latest(name)
        outdated = latest is not None and locked is not None and latest != locked
        pkg_shims = shims_by_pkg.get(name, [])
        if outdated and pkg_shims:
            warnings.append(
                f"Python `{name}` has newer release {latest} (locked {locked}) "
                f"and {len(pkg_shims)} active SHIM(s) to re-evaluate."
            )
        statuses.append(
            DependencyStatus(
                ecosystem="python",
                name=name,
                locked_version=locked,
                locked_versions=versions,
                latest_version=latest,
                outdated=outdated,
                shims=pkg_shims,
            )
        )


def _audit_npm_deps(
    ts_root: Path,
    workspace: Path,
    shims_by_pkg: dict[str, list[ShimEntry]],
    *,
    offline: bool,
    statuses: list[DependencyStatus],
    warnings: list[str],
) -> None:
    locked_npm = _read_pnpm_lock_versions(
        workspace / "pnpm-lock.yaml", ts_root.relative_to(workspace).as_posix()
    )
    locked_npm_lower = {k.lower(): k for k in locked_npm}
    direct_npm = set(_read_direct_npm_deps(ts_root / "package.json"))
    for key in shims_by_pkg:
        canonical = locked_npm_lower.get(key)
        if canonical is not None:
            direct_npm.add(canonical)
    for name in sorted(direct_npm):
        versions = locked_npm.get(name, [])
        locked = versions[0] if versions else None
        latest = None if offline else _fetch_npm_latest(name)
        outdated = latest is not None and locked is not None and latest != locked
        pkg_shims = shims_by_pkg.get(name.lower(), [])
        if outdated and pkg_shims:
            warnings.append(
                f"npm `{name}` has newer release {latest} (locked {locked}) "
                f"and {len(pkg_shims)} active SHIM(s) to re-evaluate."
            )
        statuses.append(
            DependencyStatus(
                ecosystem="npm",
                name=name,
                locked_version=locked,
                locked_versions=versions,
                latest_version=latest,
                outdated=outdated,
                shims=pkg_shims,
            )
        )


def _release(value: str) -> tuple[int, ...] | None:
    """Compare numeric releases only. A prerelease needs human interpretation."""
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})*", value):
        return None
    parts = [int(part) for part in value.split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _retirement_warnings(dep: DependencyStatus) -> list[str]:
    warnings = []
    if not dep.shims or not dep.locked_versions:
        return warnings
    releases = [_release(version) for version in dep.locked_versions]
    for shim in dep.shims:
        review_at = shim.review_at
        if review_at is None:
            continue
        threshold = _release(review_at)
        if threshold is not None and all(
            version is not None and version >= threshold for version in releases
        ):
            warnings.append(
                f"{shim.path}:{shim.line} SHIM({shim.package}) reached its review "
                f"threshold ({review_at}, locked {', '.join(dep.locked_versions)}). "
                "Re-test without the shim and remove it or revise the condition."
            )
    return warnings


def audit_dependencies(
    project_root: Path,
    config: HypragentConfig,
    *,
    offline: bool = False,
    strict: bool = False,
) -> DepAuditReport:
    """Inspect locked dependency versions and join them against active `SHIM()` tags."""
    root = resolve_project_root(project_root)
    shims = index_shims(root, config)
    python_shims: dict[str, list[ShimEntry]] = {}
    npm_shims: dict[str, list[ShimEntry]] = {}
    for entry in shims:
        if entry.path.endswith(".py"):
            python_shims.setdefault(_norm_py_name(entry.package), []).append(entry)
        else:
            npm_shims.setdefault(entry.package.lower(), []).append(entry)

    statuses: list[DependencyStatus] = []
    warnings: list[str] = []

    if "python" in config.stacks:
        _audit_python_deps(
            root,
            python_shims,
            offline=offline,
            statuses=statuses,
            warnings=warnings,
        )

    workspace = pnpm_root(root, config)
    ts_root = root / config.web_dir if "python" in config.stacks else root
    if has_typescript_stack(config.stacks):
        _audit_npm_deps(
            ts_root,
            workspace,
            npm_shims,
            offline=offline,
            statuses=statuses,
            warnings=warnings,
        )

    for manifest, lock, enabled in (
        (root / "pyproject.toml", root / "uv.lock", "python" in config.stacks),
        (
            ts_root / "package.json",
            workspace / "pnpm-lock.yaml",
            has_typescript_stack(config.stacks),
        ),
    ):
        if enabled and manifest.is_file() and not lock.is_file():
            warnings.append(
                f"Missing {lock.name} beside {manifest.name}. Sync dependencies first."
            )
    warnings.extend(
        f"No locked version for {dep.ecosystem} dependency {dep.name}."
        for dep in statuses
        if dep.locked_version is None
    )
    for dep in statuses:
        warnings.extend(_retirement_warnings(dep))
    matched = {(s.path, s.line) for dep in statuses for s in dep.shims}
    warnings.extend(
        f"{s.path}:{s.line} SHIM({s.package}) has no matching locked dependency."
        for s in shims
        if (s.path, s.line) not in matched
    )
    return DepAuditReport(
        ok=not (strict and bool(warnings)),
        offline=offline,
        dependencies=statuses,
        active_shims=shims,
        warnings=warnings,
    )
