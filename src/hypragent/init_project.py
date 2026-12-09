"""Greenfield and brownfield project bootstrapping via `hypragent init`."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import tomlkit
from pydantic import BaseModel, Field

from hypragent.config import (
    HypragentConfig,
    PackageIndexConfig,
    Profile,
    Stack,
    WebFramework,
    default_stacks,
    has_typescript_stack,
    load_config,
)
from hypragent.fs import atomic_write_text
from hypragent.hooks import check_hooks, sync_hooks
from hypragent.init_ts import (
    ActionKind,
    init_standalone_typescript,
    init_ts_package,
    verify_ts_package,
)
from hypragent.pyproject_merge import (
    _TABLE_TYPES,
    has_configured_uv_index,
    infer_python_minor,
    merge_pyproject_toml,
    normalize_dist_name,
    to_package_name,
)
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
    render_startup_test,
)
from hypragent.vscode import check_vscode, sync_vscode

__all__ = [
    "ActionKind",
    "FileAction",
    "InitOptions",
    "InitResult",
    "init_project",
    "merge_pyproject_toml",
    "normalize_dist_name",
    "to_package_name",
]

PrimaryStack = Literal["auto", "python", "typescript"]


class InitOptions(BaseModel):
    """Inputs for bootstrapping or adopting a repository."""

    target_dir: Path
    name: str | None = None
    primary_stack: PrimaryStack = "auto"
    profile: Profile = "lib"
    stacks: list[Stack] = Field(default_factory=default_stacks)
    web_framework: WebFramework | None = None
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


@dataclass(slots=True, frozen=True)
class _SeedFile:
    path: str
    content: str
    overwrite: bool = False
    executable: bool = False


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


def _has_github_remote(root: Path) -> bool:
    if not (root / ".git").exists():
        return False
    proc = subprocess.run(
        ["git", "remote", "-v"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0 and "github.com" in proc.stdout.lower()


def _should_seed_ci(
    root: Path,
    options: InitOptions,
    *,
    has_custom_index: bool,
) -> tuple[bool, str | None]:
    if options.with_ci is True:
        return True, None
    if options.with_ci is False:
        return False, None
    if has_custom_index:
        return (
            False,
            "Skipped `.github/workflows/ci.yml` because a custom package index is "
            "configured (pass `--ci` to seed it explicitly).",
        )
    if _has_github_remote(root):
        return True, None
    return (
        False,
        "Skipped `.github/workflows/ci.yml` (no `github.com` remote detected; "
        "pass `--ci` to seed it).",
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
    seed_ci: bool,
    future_annotations: bool,
    web_dir: str | None,
) -> list[_SeedFile]:
    seeds: list[_SeedFile] = [
        _SeedFile(".gitignore", render_gitignore(options.stacks), overwrite=greenfield),
        _SeedFile("Makefile", render_makefile(project_name, web_dir=web_dir)),
        _SeedFile(
            "AGENTS.md",
            render_agents_md(
                project_name, package_name, options.profile, web_dir=web_dir
            ),
        ),
        _SeedFile(
            "README.md",
            render_readme_md(
                project_name, package_name, options.profile, web_dir=web_dir
            ),
        ),
    ]
    if seed_ci:
        seeds.append(
            _SeedFile(".github/workflows/ci.yml", render_ci_workflow(web_dir=web_dir))
        )

    if greenfield:
        seeds.append(
            _SeedFile(
                f"src/{package_name}/__init__.py",
                render_package_init(
                    project_name, future_annotations=future_annotations
                ),
                overwrite=True,
            )
        )
        if options.profile == "cli":
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/settings.py",
                    render_settings_module(
                        project_name,
                        package_name,
                        future_annotations=future_annotations,
                    ),
                )
            )
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/cli.py",
                    render_cli_module(
                        project_name,
                        package_name,
                        future_annotations=future_annotations,
                    ),
                )
            )
            seeds.append(
                _SeedFile(
                    "tests/test_startup.py",
                    render_startup_test(
                        package_name,
                        "cli",
                        future_annotations=future_annotations,
                    ),
                )
            )
        elif options.profile == "api":
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/settings.py",
                    render_settings_module(
                        project_name,
                        package_name,
                        future_annotations=future_annotations,
                    ),
                )
            )
            seeds.append(
                _SeedFile(
                    f"src/{package_name}/api.py",
                    render_api_module(
                        project_name, future_annotations=future_annotations
                    ),
                )
            )
            seeds.append(
                _SeedFile(
                    "tests/test_startup.py",
                    render_startup_test(
                        package_name,
                        "api",
                        future_annotations=future_annotations,
                    ),
                )
            )
        seeds.append(
            _SeedFile(
                "tests/test_smoke.py",
                render_smoke_test(
                    project_name,
                    package_name,
                    options.profile,
                    future_annotations=future_annotations,
                ),
            )
        )
    return seeds


def _run_verification(root: Path, config: HypragentConfig) -> list[str]:
    steps: list[tuple[str, list[str]]] = [
        ("uv sync", ["uv", "sync"]),
        ("ruff format --check", ["uv", "run", "ruff", "format", "--check", "."]),
        ("ruff check", ["uv", "run", "ruff", "check", "."]),
        ("ty check", ["uv", "run", "ty", "check"]),
        ("deptry", ["uv", "run", "deptry", "src"]),
        ("vulture", ["uv", "run", "vulture"]),
        ("rumdl check", ["uv", "run", "rumdl", "check", "."]),
        ("pytest", ["uv", "run", "pytest"]),
    ]
    completed: list[str] = []
    for label, cmd in steps:
        _run_cmd(cmd, cwd=root)
        completed.append(label)

    if has_typescript_stack(config.stacks):
        web_root = root / config.web_dir
        if (web_root / "package.json").is_file():
            prefix = f"{config.web_dir}: " if config.web_dir != "." else ""
            completed.extend(
                verify_ts_package(web_root, standalone=False, label_prefix=prefix)
            )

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


def _resolve_effective_index(
    root: Path,
    options: InitOptions,
) -> PackageIndexConfig | None:
    if options.index is not None:
        return options.index
    if (root / "pyproject.toml").is_file():
        return load_config(root).index
    return None


def _prepare_pyproject(
    root: Path,
    *,
    project_name: str,
    package_name: str,
    options: InitOptions,
    index: PackageIndexConfig | None,
    greenfield: bool,
) -> tuple[FileAction, int, bool]:
    pyproject_path = root / "pyproject.toml"
    if greenfield:
        if options.dry_run:
            return (
                FileAction(path="pyproject.toml", kind="would_create"),
                14,
                index is not None,
            )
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
        raw = pyproject_path.read_text(encoding="utf-8")
        merged = merge_pyproject_toml(
            raw,
            project_name=project_name,
            package_name=package_name,
            profile=options.profile,
            stacks=options.stacks,
            web_framework=options.web_framework,
            with_db=options.with_db,
            index=index,
        )
        atomic_write_text(pyproject_path, merged)
        return (
            FileAction(path="pyproject.toml", kind="created"),
            infer_python_minor(merged),
            has_configured_uv_index(merged),
        )

    existing_toml = pyproject_path.read_text(encoding="utf-8")
    merged = merge_pyproject_toml(
        existing_toml,
        project_name=project_name,
        package_name=package_name,
        profile=options.profile,
        stacks=options.stacks,
        web_framework=options.web_framework,
        with_db=options.with_db,
        index=index,
    )
    py_minor = infer_python_minor(merged)
    has_idx = has_configured_uv_index(merged)
    if merged == existing_toml:
        return FileAction(path="pyproject.toml", kind="unchanged"), py_minor, has_idx
    if options.dry_run:
        return FileAction(path="pyproject.toml", kind="would_update"), py_minor, has_idx
    atomic_write_text(pyproject_path, merged)
    return FileAction(path="pyproject.toml", kind="updated"), py_minor, has_idx


def _is_standalone_ts(root: Path, options: InitOptions) -> bool:
    if options.primary_stack == "typescript":
        return True
    if options.primary_stack == "python":
        return False
    return not (root / "pyproject.toml").is_file() and (root / "package.json").is_file()


def _validate_ts_standalone_options(options: InitOptions) -> None:
    if options.python_version is not None and options.python_version != "":
        raise ValueError("`--python` is not applicable to standalone TypeScript repos.")
    if options.index is not None:
        raise ValueError(
            "`--index-url` is not applicable to standalone TypeScript repos."
        )
    if options.with_db:
        raise ValueError(
            "`--with-db` is not applicable to standalone TypeScript repos."
        )
    if "rust-pyo3" in options.stacks:
        raise ValueError(
            "`--with rust-pyo3` is only supported when Python is the primary stack."
        )


def _resolve_companion_web_dir(
    root: Path,
    options: InitOptions,
    *,
    greenfield: bool,
) -> str | None:
    if not has_typescript_stack(options.stacks):
        return None
    if not greenfield:
        existing_web_dir = load_config(root).web_dir
        if existing_web_dir and existing_web_dir != ".":
            return existing_web_dir
    return "web"


def init_project(options: InitOptions) -> InitResult:
    """Bootstrap a greenfield Python or TypeScript repo, or adopt an existing repo."""
    root = options.target_dir.resolve()
    if _is_standalone_ts(root, options):
        _validate_ts_standalone_options(options)
        mode, project_name, raw_actions, notes, verified, verify_steps = (
            init_standalone_typescript(
                root,
                name=options.name,
                profile=options.profile,
                web_framework=options.web_framework,
                with_ci=options.with_ci,
                dry_run=options.dry_run,
                verify=options.verify,
            )
        )
        return InitResult(
            mode=mode,
            project_root=str(root),
            project_name=project_name,
            package_name=project_name,
            actions=[FileAction(path=p, kind=k) for p, k in raw_actions],
            notes=notes,
            verified=verified,
            verify_steps=verify_steps,
        )

    if options.web_framework is not None and not has_typescript_stack(options.stacks):
        raise ValueError(
            "`--web-framework` requires `--stack typescript` (standalone) or "
            "`--with typescript` (full-stack with Python)."
        )

    greenfield = not (root / "pyproject.toml").is_file()
    mode = "greenfield" if greenfield else "brownfield"
    project_name, package_name = _resolve_project_identity(root, options.name)
    effective_index = _resolve_effective_index(root, options)
    web_dir = _resolve_companion_web_dir(root, options, greenfield=greenfield)

    pyproject_action, py_minor, has_custom_index = _prepare_pyproject(
        root,
        project_name=project_name,
        package_name=package_name,
        options=options,
        index=effective_index,
        greenfield=greenfield,
    )
    seed_ci, ci_note = _should_seed_ci(root, options, has_custom_index=has_custom_index)

    actions: list[FileAction] = [pyproject_action]
    actions.extend(
        _seed_file(root, seed, dry_run=options.dry_run)
        for seed in _build_seed_map(
            project_name,
            package_name,
            options,
            greenfield=greenfield,
            seed_ci=seed_ci,
            future_annotations=py_minor < 14,
            web_dir=web_dir,
        )
    )
    if web_dir is not None:
        _, ts_actions = init_ts_package(
            root / web_dir,
            project_name=f"{project_name}-web",
            profile="lib",
            framework=options.web_framework,
            standalone=False,
            dry_run=options.dry_run,
            path_prefix=f"{web_dir}/",
        )
        actions.extend(FileAction(path=p, kind=k) for p, k in ts_actions)

    config = (
        HypragentConfig(
            stacks=list(options.stacks),
            web_framework=options.web_framework,
            web_dir=web_dir or ".",
            index=effective_index,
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
    notes = [
        note for note in (ci_note, hook_sync.activation.message) if note is not None
    ]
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
