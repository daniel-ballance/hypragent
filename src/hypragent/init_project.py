"""Greenfield and brownfield project bootstrapping via `hypragent init`."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import tomlkit
from pydantic import BaseModel, Field
from tomlkit.container import Container, OutOfOrderTableProxy
from tomlkit.items import AbstractTable, Array

from hypragent.config import (
    HypragentConfig,
    Profile,
    Stack,
    WebFramework,
    default_stacks,
    load_config,
)
from hypragent.fs import atomic_write_text
from hypragent.hooks import check_hooks, sync_hooks
from hypragent.templates import (
    render_agents_md,
    render_api_module,
    render_ci_workflow,
    render_cli_module,
    render_gitignore,
    render_makefile,
    render_package_init,
    render_readme_md,
    render_settings_module,
    render_smoke_test,
)
from hypragent.vscode import check_vscode, sync_vscode

ActionKind = Literal[
    "created",
    "updated",
    "unchanged",
    "skipped_existing",
    "would_create",
    "would_update",
]

_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PY_VERSION_RE = re.compile(r"3\.(\d+)")

_BASE_DEV_DEPS: tuple[str, ...] = (
    "hypothesis>=6.100.0",
    "pytest>=8.3.0",
    "ruff>=0.15.0",
    "rumdl>=0.4.0",
    "ty>=1.0.0",
)

_PROFILE_DEPS: dict[Profile, tuple[str, ...]] = {
    "lib": (),
    "cli": ("pydantic-settings>=2.8.0", "rich>=14.0.0", "typer>=0.15.0"),
    "api": ("fastapi>=0.115.0", "pydantic-settings>=2.8.0", "uvicorn>=0.34.0"),
}

_BANNED_APIS: dict[str, str] = {
    "argparse": "Use Typer and Rich for CLI commands.",
    "requests": "Use httpx2 (or httpx) for HTTP requests.",
    "aiohttp": "Use httpx2 (or httpx) for HTTP requests.",
    "urllib.request": "Use httpx2 (or httpx) for HTTP requests.",
}


class InitOptions(BaseModel):
    """Inputs for bootstrapping or adopting a repository."""

    target_dir: Path
    name: str | None = None
    profile: Profile = "lib"
    stacks: list[Stack] = Field(default_factory=default_stacks)
    web_framework: WebFramework | None = None
    python_version: str | None = None
    with_ci: bool = True
    with_db: bool = False
    dry_run: bool = False
    verify: bool = True


class FileAction(BaseModel):
    """Summary of one file touched (or planned) by `hypragent init`."""

    path: str
    kind: ActionKind


class InitResult(BaseModel):
    """Structured result of `hypragent init`."""

    mode: Literal["greenfield", "brownfield"]
    project_root: str
    project_name: str
    package_name: str
    actions: list[FileAction]
    notes: list[str] = Field(default_factory=list)
    verified: bool = False
    verify_steps: list[str] = Field(default_factory=list)


def normalize_dist_name(raw_name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", raw_name).strip("-").lower()


def to_package_name(project_name: str) -> str:
    """Convert a project distribution name into a valid Python import package name."""
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", project_name).strip("_").lower()
    if not cleaned or cleaned[0].isdigit():
        raise ValueError(
            f"Cannot derive a valid Python package name from {project_name!r}."
        )
    return cleaned


def _req_key(requirement: str) -> str:
    match = _REQ_NAME_RE.match(requirement)
    return normalize_dist_name(match.group(1)) if match else requirement.strip().lower()


TableLike = Container | AbstractTable | OutOfOrderTableProxy
_TABLE_TYPES = (Container, AbstractTable, OutOfOrderTableProxy)


def _ensure_table(parent: TableLike, *keys: str) -> TableLike:
    current: TableLike = parent
    for index, key in enumerate(keys):
        existing = current.get(key)
        if existing is None:
            table = tomlkit.table(is_super_table=index < len(keys) - 1)
            current[key] = table
            current = table
        elif isinstance(existing, _TABLE_TYPES):
            current = existing
        else:
            raise ValueError(f"Expected TOML table at `{'.'.join(keys)}`.")
    return current


def _ensure_list_items(
    parent: TableLike,
    key: str,
    items: Sequence[str],
    *,
    by_req: bool,
) -> None:
    if not items:
        return
    existing = parent.get(key)
    if existing is None:
        arr = tomlkit.array()
        arr.multiline(True)
        parent[key] = arr
    elif isinstance(existing, Array):
        arr = existing
    else:
        raise ValueError(f"Expected TOML array at `{key}`.")

    seen = {_req_key(str(v)) if by_req else str(v) for v in arr}
    for item in items:
        token = _req_key(item) if by_req else item
        if token not in seen:
            arr.append(item)
            seen.add(token)


def _set_default(table: TableLike, key: str, value: object) -> None:
    if key not in table:
        table[key] = value


def _infer_ruff_target(doc: tomlkit.TOMLDocument) -> str:
    project = doc.get("project")
    if isinstance(project, _TABLE_TYPES):
        requires = project.get("requires-python")
        if isinstance(requires, str):
            match = _PY_VERSION_RE.search(requires)
            if match:
                return f"py3{match.group(1)}"
    return "py312"


def merge_pyproject_toml(
    raw_toml: str,
    *,
    project_name: str,
    package_name: str,
    profile: Profile,
    stacks: list[Stack],
    web_framework: WebFramework | None,
    with_db: bool,
) -> str:
    """Merge strict hypragent defaults into `pyproject.toml`, preserving comments."""
    doc = tomlkit.parse(raw_toml)
    project = _ensure_table(doc, "project")

    runtime_deps = list(_PROFILE_DEPS[profile])
    if with_db:
        runtime_deps.append("sqlmodel>=0.0.24")
    _ensure_list_items(project, "dependencies", runtime_deps, by_req=True)

    if profile == "cli":
        scripts = _ensure_table(project, "scripts")
        _set_default(scripts, project_name, f"{package_name}.cli:app")

    dep_groups = _ensure_table(doc, "dependency-groups")
    dev_deps = list(_BASE_DEV_DEPS)
    if profile == "api":
        dev_deps.append("httpx>=0.28.0")
    _ensure_list_items(dep_groups, "dev", sorted(dev_deps), by_req=True)

    ruff = _ensure_table(doc, "tool", "ruff")
    _set_default(ruff, "target-version", _infer_ruff_target(doc))
    _set_default(ruff, "line-length", 88)
    _set_default(ruff, "src", ["src", "tests"])

    ruff_lint = _ensure_table(doc, "tool", "ruff", "lint")
    _set_default(
        ruff_lint,
        "select",
        [
            "E",
            "F",
            "W",
            "I",
            "B",
            "UP",
            "SIM",
            "C4",
            "C90",
            "PLR0912",
            "PLR0915",
            "PERF",
            "TID251",
            "RUF",
        ],
    )
    ruff_mccabe = _ensure_table(doc, "tool", "ruff", "lint", "mccabe")
    _set_default(ruff_mccabe, "max-complexity", 15)

    banned_parent = _ensure_table(
        doc, "tool", "ruff", "lint", "flake8-tidy-imports", "banned-api"
    )
    for mod, msg in _BANNED_APIS.items():
        if mod not in banned_parent:
            inline = tomlkit.inline_table()
            inline.append("msg", msg)
            banned_parent[mod] = inline

    ty_terminal = _ensure_table(doc, "tool", "ty", "terminal")
    _set_default(ty_terminal, "error-on-warning", True)
    ty_rules = _ensure_table(doc, "tool", "ty", "rules")
    _set_default(ty_rules, "all", "error")

    pytest_ini = _ensure_table(doc, "tool", "pytest", "ini_options")
    _set_default(pytest_ini, "testpaths", ["tests"])
    _set_default(pytest_ini, "addopts", ["--strict-markers", "--strict-config", "-ra"])

    rumdl = _ensure_table(doc, "tool", "rumdl")
    _set_default(rumdl, "disable", ["MD013"])
    rumdl_md029 = _ensure_table(doc, "tool", "rumdl", "MD029")
    _set_default(rumdl_md029, "style", "ordered")

    hypr = _ensure_table(doc, "tool", "hypragent")
    _set_default(hypr, "stacks", list(stacks))
    if web_framework is not None:
        _set_default(hypr, "web_framework", web_framework)
    hypr_vscode = _ensure_table(doc, "tool", "hypragent", "vscode")
    _set_default(hypr_vscode, "sync", True)

    rendered = tomlkit.dumps(doc)
    return rendered if rendered.endswith("\n") else rendered + "\n"


def _clean_uv_env() -> dict[str, str]:
    """Strip outer virtualenv/project vars so inner `uv` targets the new repo."""
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    env.pop("UV_PROJECT", None)
    return env


def _run_cmd(argv: list[str], cwd: Path) -> None:
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=_clean_uv_env(),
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


def _resolve_project_identity(root: Path, explicit_name: str | None) -> tuple[str, str]:
    pyproject = root / "pyproject.toml"
    if explicit_name is not None and explicit_name != "":
        project_name = normalize_dist_name(explicit_name)
    elif pyproject.is_file():
        doc = tomlkit.parse(pyproject.read_text(encoding="utf-8"))
        project_table = doc.get("project")
        raw = (
            project_table.get("name")
            if isinstance(project_table, _TABLE_TYPES)
            else None
        )
        project_name = (
            normalize_dist_name(str(raw))
            if isinstance(raw, str) and raw
            else normalize_dist_name(root.name)
        )
    else:
        project_name = normalize_dist_name(root.name)
    return project_name, to_package_name(project_name)


@dataclass(slots=True, frozen=True)
class _SeedFile:
    path: str
    content: str
    overwrite: bool = False
    executable: bool = False


def _seed_file(root: Path, seed: _SeedFile, *, dry_run: bool) -> FileAction:
    target = root / seed.path
    exists = target.is_file()
    if exists and not seed.overwrite:
        return FileAction(path=seed.path, kind="skipped_existing")
    if exists and target.read_text(encoding="utf-8") == seed.content:
        return FileAction(path=seed.path, kind="unchanged")
    if dry_run:
        return FileAction(
            path=seed.path, kind="would_update" if exists else "would_create"
        )
    atomic_write_text(target, seed.content, executable=seed.executable)
    return FileAction(path=seed.path, kind="updated" if exists else "created")


def _build_seed_map(
    project_name: str,
    package_name: str,
    options: InitOptions,
    *,
    greenfield: bool,
) -> list[_SeedFile]:
    seeds: list[_SeedFile] = [
        _SeedFile(".gitignore", render_gitignore(options.stacks), overwrite=greenfield),
        _SeedFile("Makefile", render_makefile(project_name)),
        _SeedFile(
            "AGENTS.md",
            render_agents_md(project_name, package_name, options.profile),
        ),
        _SeedFile(
            "README.md",
            render_readme_md(project_name, package_name, options.profile),
        ),
    ]
    if options.with_ci:
        seeds.append(_SeedFile(".github/workflows/ci.yml", render_ci_workflow()))

    if greenfield:
        seeds.append(
            _SeedFile(
                f"src/{package_name}/__init__.py",
                render_package_init(project_name),
                overwrite=True,
            )
        )
        if options.profile == "cli":
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/settings.py",
                    render_settings_module(project_name, package_name),
                )
            )
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/cli.py",
                    render_cli_module(project_name, package_name),
                )
            )
        elif options.profile == "api":
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/settings.py",
                    render_settings_module(project_name, package_name),
                )
            )
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/api.py",
                    render_api_module(project_name),
                )
            )
        seeds.append(
            _SeedFile(
                "tests/test_smoke.py",
                render_smoke_test(project_name, package_name, options.profile),
            )
        )
    return seeds


def _run_verification(root: Path, config: HypragentConfig) -> list[str]:
    steps: list[tuple[str, list[str]]] = [
        ("uv sync", ["uv", "sync"]),
        ("ruff format --check", ["uv", "run", "ruff", "format", "--check", "."]),
        ("ruff check", ["uv", "run", "ruff", "check", "."]),
        ("ty check", ["uv", "run", "ty", "check"]),
        ("rumdl check", ["uv", "run", "rumdl", "check", "."]),
        ("pytest", ["uv", "run", "pytest"]),
    ]
    completed: list[str] = []
    for label, cmd in steps:
        _run_cmd(cmd, cwd=root)
        completed.append(label)

    drift = check_vscode(root, config)
    if drift:
        raise RuntimeError("VS Code parity check failed:\n" + "\n".join(drift))
    completed.append("vscode check")

    hook_drift = check_hooks(root, config)
    if hook_drift:
        raise RuntimeError("Git hooks parity check failed:\n" + "\n".join(hook_drift))
    completed.append("hooks check")
    return completed


def _plan_status_to_action(status: str, *, dry_run: bool) -> ActionKind:
    if status == "unchanged":
        return "unchanged"
    if dry_run:
        return "would_create" if status == "create" else "would_update"
    return "created" if status == "create" else "updated"


def _prepare_pyproject(
    root: Path,
    *,
    project_name: str,
    package_name: str,
    options: InitOptions,
    greenfield: bool,
) -> FileAction:
    pyproject_path = root / "pyproject.toml"
    if greenfield:
        if options.dry_run:
            return FileAction(path="pyproject.toml", kind="would_create")
        root.mkdir(parents=True, exist_ok=True)
        backend = "maturin" if "rust-pyo3" in options.stacks else "uv"
        uv_cmd = [
            "uv",
            "init",
            "--lib",
            "--build-backend",
            backend,
            "--no-workspace",
            "--no-readme",
            "--name",
            project_name,
        ]
        if options.python_version is not None and options.python_version != "":
            uv_cmd.extend(["--python", options.python_version])
        _run_cmd(uv_cmd, cwd=root)
        merged = merge_pyproject_toml(
            pyproject_path.read_text(encoding="utf-8"),
            project_name=project_name,
            package_name=package_name,
            profile=options.profile,
            stacks=options.stacks,
            web_framework=options.web_framework,
            with_db=options.with_db,
        )
        atomic_write_text(pyproject_path, merged)
        return FileAction(path="pyproject.toml", kind="created")

    existing_toml = pyproject_path.read_text(encoding="utf-8")
    merged = merge_pyproject_toml(
        existing_toml,
        project_name=project_name,
        package_name=package_name,
        profile=options.profile,
        stacks=options.stacks,
        web_framework=options.web_framework,
        with_db=options.with_db,
    )
    if merged == existing_toml:
        return FileAction(path="pyproject.toml", kind="unchanged")
    if options.dry_run:
        return FileAction(path="pyproject.toml", kind="would_update")
    atomic_write_text(pyproject_path, merged)
    return FileAction(path="pyproject.toml", kind="updated")


def init_project(options: InitOptions) -> InitResult:
    """Bootstrap a greenfield repo via `uv init` or adopt an existing repo."""
    root = options.target_dir.resolve()
    greenfield = not (root / "pyproject.toml").is_file()
    mode: Literal["greenfield", "brownfield"] = (
        "greenfield" if greenfield else "brownfield"
    )
    project_name, package_name = _resolve_project_identity(root, options.name)

    actions: list[FileAction] = [
        _prepare_pyproject(
            root,
            project_name=project_name,
            package_name=package_name,
            options=options,
            greenfield=greenfield,
        )
    ]
    actions.extend(
        _seed_file(root, seed, dry_run=options.dry_run)
        for seed in _build_seed_map(
            project_name,
            package_name,
            options,
            greenfield=greenfield,
        )
    )

    config = (
        HypragentConfig(
            stacks=list(options.stacks), web_framework=options.web_framework
        )
        if options.dry_run and greenfield
        else load_config(root)
    )
    hook_sync = sync_hooks(
        root,
        config,
        dry_run=options.dry_run,
        activate=True,
        skip_if_multi_worktree=True,
    )
    actions.extend(
        FileAction(
            path=plan.path,
            kind=_plan_status_to_action(plan.status, dry_run=options.dry_run),
        )
        for plan in hook_sync.plans
    )
    notes = (
        [hook_sync.activation.message]
        if hook_sync.activation.message is not None
        else []
    )
    actions.extend(
        FileAction(
            path=plan.path,
            kind=_plan_status_to_action(plan.status, dry_run=options.dry_run),
        )
        for plan in sync_vscode(root, config, dry_run=options.dry_run)
    )

    verified = False
    verify_steps: list[str] = []
    if options.verify and not options.dry_run:
        verify_steps = _run_verification(root, config)
        verified = True

    return InitResult(
        mode=mode,
        project_root=str(root),
        project_name=project_name,
        package_name=package_name,
        actions=actions,
        notes=notes,
        verified=verified,
        verify_steps=verify_steps,
    )
