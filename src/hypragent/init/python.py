"""Plan-then-apply bootstrapping for Python and full-stack Python + TypeScript."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import tomlkit

from hypragent.config import (
    HypragentConfig,
    PackageIndexConfig,
    Stack,
    WebFramework,
    detect_python_source_dirs,
    has_typescript_stack,
    load_config,
    parse_pyproject_config,
)
from hypragent.hooks import plan_hooks_sync, sync_hooks
from hypragent.init.common import (
    FileAction,
    InitOptions,
    InitResult,
    PlannedWrite,
    apply_planned_writes,
    hook_conflict_notes,
    plan_merged_file,
    plan_seed_file,
    preview_plan_action,
    run_cmd,
    run_init_verification,
    should_seed_ci,
    validate_safe_web_dir,
)
from hypragent.init.typescript import plan_ts_package
from hypragent.pyproject_merge import (
    TABLE_TYPES,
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
from hypragent.vscode import plan_vscode_sync, sync_vscode


def _resolve_python_identity(
    root: Path,
    explicit_name: str | None,
) -> tuple[str, str]:
    pyproject = root / "pyproject.toml"
    if explicit_name is not None and explicit_name != "":
        project_name = normalize_dist_name(explicit_name)
    elif pyproject.is_file():
        doc = tomlkit.parse(pyproject.read_text(encoding="utf-8"))
        project_table = doc.get("project")
        raw = (
            project_table.get("name")
            if isinstance(project_table, TABLE_TYPES)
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


def _resolve_companion_web_dir(
    root: Path,
    options: InitOptions,
    *,
    effective_stacks: list[Stack],
    existing_config: HypragentConfig | None,
) -> str | None:
    if not has_typescript_stack(effective_stacks):
        return None
    if options.web_dir is not None and options.web_dir != "":
        return validate_safe_web_dir(root, options.web_dir)
    if existing_config is not None and existing_config.web_dir != ".":
        return validate_safe_web_dir(root, existing_config.web_dir)
    return "web"


def _plan_python_profile_sources(
    root: Path,
    *,
    project_name: str,
    package_name: str,
    options: InitOptions,
    future_annotations: bool,
    preexisting: set[str],
) -> list[PlannedWrite]:
    init_rel = f"src/{package_name}/__init__.py"
    writes: list[PlannedWrite] = [
        plan_seed_file(
            root,
            init_rel,
            render_package_init(project_name, future_annotations=future_annotations),
            overwrite=init_rel not in preexisting,
            dry_run=options.dry_run,
        )
    ]
    if "rust-pyo3" in options.stacks:
        writes.append(
            plan_seed_file(
                root,
                "tests/test_native.py",
                "import importlib\n\n\n"
                "def test_native_extension_loads() -> None:\n"
                f'    importlib.import_module("{package_name}._core")\n',
                dry_run=options.dry_run,
            )
        )
    if options.profile in {"cli", "api"}:
        entry_rel = (
            f"src/{package_name}/cli.py"
            if options.profile == "cli"
            else f"src/{package_name}/api.py"
        )
        entry_content = (
            render_cli_module(
                project_name, package_name, future_annotations=future_annotations
            )
            if options.profile == "cli"
            else render_api_module(project_name, future_annotations=future_annotations)
        )
        writes.extend(
            [
                plan_seed_file(
                    root,
                    f"src/{package_name}/settings.py",
                    render_settings_module(
                        project_name,
                        package_name,
                        future_annotations=future_annotations,
                    ),
                    dry_run=options.dry_run,
                ),
                plan_seed_file(root, entry_rel, entry_content, dry_run=options.dry_run),
                plan_seed_file(
                    root,
                    "tests/test_startup.py",
                    render_startup_test(
                        package_name,
                        options.profile,
                        future_annotations=future_annotations,
                    ),
                    dry_run=options.dry_run,
                ),
            ]
        )
    writes.append(
        plan_seed_file(
            root,
            "tests/test_smoke.py",
            render_smoke_test(
                project_name,
                package_name,
                options.profile,
                future_annotations=future_annotations,
            ),
            dry_run=options.dry_run,
        )
    )
    return writes


def _plan_python_seeds(
    root: Path,
    *,
    project_name: str,
    package_name: str,
    options: InitOptions,
    config: HypragentConfig,
    greenfield: bool,
    seed_ci: bool,
    future_annotations: bool,
    web_dir: str | None,
    preexisting: set[str],
) -> list[PlannedWrite]:
    overwrite_gitignore = greenfield and ".gitignore" not in preexisting
    writes: list[PlannedWrite] = [
        plan_seed_file(
            root,
            ".gitignore",
            render_gitignore(config.stacks),
            overwrite=overwrite_gitignore,
            dry_run=options.dry_run,
        ),
        plan_seed_file(
            root,
            "Makefile",
            render_makefile(project_name, web_dir=web_dir),
            dry_run=options.dry_run,
        ),
        plan_seed_file(
            root,
            "AGENTS.md",
            render_agents_md(
                project_name, package_name, options.profile, web_dir=web_dir
            ),
            dry_run=options.dry_run,
        ),
        plan_seed_file(
            root,
            "README.md",
            render_readme_md(
                project_name,
                package_name,
                options.profile,
                web_dir=web_dir,
            ),
            dry_run=options.dry_run,
        ),
    ]
    if seed_ci:
        writes.append(
            plan_seed_file(
                root,
                ".github/workflows/ci.yml",
                render_ci_workflow(config=config, web_dir=web_dir),
                dry_run=options.dry_run,
            )
        )
    if greenfield:
        writes.extend(
            _plan_python_profile_sources(
                root,
                project_name=project_name,
                package_name=package_name,
                options=options,
                future_annotations=future_annotations,
                preexisting=preexisting,
            )
        )
    return writes


def _effective_stacks(
    existing_config: HypragentConfig | None,
    requested: list[Stack],
) -> list[Stack]:
    merged: list[Stack] = list(existing_config.stacks) if existing_config else []
    for stack in requested:
        if stack in merged:
            continue
        if stack in {"typescript", "typescript-web"} and has_typescript_stack(merged):
            continue
        merged.append(stack)
    return merged


def _snapshot_preexisting(root: Path, package_name: str) -> set[str]:
    candidates = [".gitignore", f"src/{package_name}/__init__.py"]
    return {rel for rel in candidates if (root / rel).is_file()}


def _run_uv_init(
    root: Path,
    *,
    project_name: str,
    stacks: list[Stack],
    python_version: str | None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    backend = "maturin" if "rust-pyo3" in stacks else "uv"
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
    if python_version is not None and python_version != "":
        uv_cmd.extend(["--python", python_version])
    run_cmd(uv_cmd, cwd=root)


def _prepare_pyproject_plan(
    root: Path,
    *,
    project_name: str,
    package_name: str,
    options: InitOptions,
    effective_stacks: list[Stack],
    detected_web_fw: WebFramework | None,
    web_dir: str | None,
    effective_index: PackageIndexConfig | None,
    greenfield: bool,
) -> tuple[PlannedWrite, HypragentConfig, int, bool, str | None]:
    pyproject_path = root / "pyproject.toml"
    if not greenfield:
        existing_toml = pyproject_path.read_text(encoding="utf-8")
        source_roots = detect_python_source_dirs(root, include_tests=True) or [
            "src",
            "tests",
        ]
        has_cli = (root / "src" / package_name / "cli.py").is_file() or (
            root / package_name / "cli.py"
        ).is_file()
        cli_note = (
            "Skipped adding `[project.scripts]` because no `cli.py` module was found."
            if options.profile == "cli" and not has_cli
            else None
        )
        merged_toml = merge_pyproject_toml(
            existing_toml,
            project_name=project_name,
            package_name=package_name,
            profile=options.profile,
            stacks=effective_stacks,
            web_framework=detected_web_fw,
            with_db=options.with_db,
            web_dir=web_dir,
            index=effective_index,
            add_cli_script=has_cli,
            source_roots=source_roots,
        )
        return (
            plan_merged_file(
                pyproject_path,
                "pyproject.toml",
                merged_toml,
                dry_run=options.dry_run,
            ),
            parse_pyproject_config(merged_toml, str(pyproject_path)),
            infer_python_minor(merged_toml),
            has_configured_uv_index(merged_toml),
            cli_note,
        )

    preview_cfg = HypragentConfig(
        stacks=effective_stacks,
        web_framework=detected_web_fw,
        web_dir=web_dir or ".",
        index=effective_index,
    )
    if options.dry_run:
        return (
            PlannedWrite(pyproject_path, "pyproject.toml", None, "would_create"),
            preview_cfg,
            14,
            effective_index is not None,
            None,
        )

    plan_vscode_sync(root, preview_cfg)
    _run_uv_init(
        root,
        project_name=project_name,
        stacks=effective_stacks,
        python_version=options.python_version,
    )
    raw_toml = pyproject_path.read_text(encoding="utf-8")
    merged_toml = merge_pyproject_toml(
        raw_toml,
        project_name=project_name,
        package_name=package_name,
        profile=options.profile,
        stacks=effective_stacks,
        web_framework=detected_web_fw,
        with_db=options.with_db,
        web_dir=web_dir,
        index=effective_index,
        add_cli_script=True,
        source_roots=["src", "tests"],
        seed_starter_stages=True,
    )
    return (
        PlannedWrite(pyproject_path, "pyproject.toml", merged_toml, "created"),
        parse_pyproject_config(merged_toml, str(pyproject_path)),
        infer_python_minor(merged_toml),
        has_configured_uv_index(merged_toml),
        None,
    )


def _apply_parity_and_notes(
    root: Path,
    config: HypragentConfig,
    *,
    writes: list[PlannedWrite],
    dry_run: bool,
    extra_notes: list[str],
) -> tuple[list[FileAction], list[str]]:
    vscode_plans = plan_vscode_sync(root, config)
    hook_plans = plan_hooks_sync(root, config)
    actions = apply_planned_writes(writes)
    hook_sync = sync_hooks(
        root,
        config,
        dry_run=dry_run,
        activate=True,
        skip_if_multi_worktree=True,
    )
    actions.extend(
        preview_plan_action(root, plan.path, plan.status, plan.content, dry_run=dry_run)
        for plan in hook_sync.plans
    )
    vscode_applied = (
        vscode_plans if dry_run else sync_vscode(root, config, dry_run=False)
    )
    actions.extend(
        preview_plan_action(root, plan.path, plan.status, plan.content, dry_run=dry_run)
        for plan in vscode_applied
    )
    notes = [
        *extra_notes,
        *hook_conflict_notes(hook_plans),
        *(
            []
            if hook_sync.activation.message is None
            else [hook_sync.activation.message]
        ),
    ]
    return actions, notes


def init_python_repo(options: InitOptions) -> InitResult:
    """Bootstrap a greenfield Python repo via `uv init` or adopt an existing repo."""
    root = options.target_dir.resolve()
    greenfield = not (root / "pyproject.toml").is_file()
    mode: Literal["greenfield", "brownfield"] = (
        "greenfield" if greenfield else "brownfield"
    )
    project_name, package_name = _resolve_python_identity(root, options.name)
    existing_config = None if greenfield else load_config(root)
    effective_stacks = _effective_stacks(existing_config, options.stacks)
    effective_index: PackageIndexConfig | None = (
        options.index
        if options.index is not None
        else (existing_config.index if existing_config is not None else None)
    )
    if options.web_framework is not None and not has_typescript_stack(effective_stacks):
        raise ValueError(
            "`--web-framework` requires `--stack typescript` (standalone) or "
            "`--with typescript` (full-stack with Python)."
        )

    web_dir = _resolve_companion_web_dir(
        root,
        options,
        effective_stacks=effective_stacks,
        existing_config=existing_config,
    )
    preexisting = _snapshot_preexisting(root, package_name)
    ts_writes: list[PlannedWrite] = []
    detected_web_fw: WebFramework | None = (
        options.web_framework
        if options.web_framework is not None
        else (existing_config.web_framework if existing_config is not None else None)
    )
    if web_dir is not None:
        _, detected_web_fw, _, ts_writes = plan_ts_package(
            root / web_dir,
            project_name=f"{project_name}-web",
            profile="lib",
            framework=detected_web_fw,
            standalone=False,
            dry_run=options.dry_run,
            path_prefix=f"{web_dir}/",
        )

    pyproject_write, config, py_minor, has_custom_index, cli_note = (
        _prepare_pyproject_plan(
            root,
            project_name=project_name,
            package_name=package_name,
            options=options,
            effective_stacks=effective_stacks,
            detected_web_fw=detected_web_fw,
            web_dir=web_dir,
            effective_index=effective_index,
            greenfield=greenfield,
        )
    )
    seed_ci, ci_note = should_seed_ci(
        root, options.with_ci, has_custom_index=has_custom_index
    )
    writes: list[PlannedWrite] = [
        pyproject_write,
        *_plan_python_seeds(
            root,
            project_name=project_name,
            package_name=package_name,
            options=options,
            config=config,
            greenfield=greenfield,
            seed_ci=seed_ci,
            future_annotations=py_minor < 14,
            web_dir=web_dir,
            preexisting=preexisting,
        ),
        *ts_writes,
    ]
    stale_note = (
        f"Added companion `{web_dir}/` stack, but kept your existing `Makefile` "
        "(update `make check` / `make test` or run `hypragent gate`)."
        if (
            not greenfield
            and web_dir is not None
            and existing_config is not None
            and not has_typescript_stack(existing_config.stacks)
            and (root / "Makefile").is_file()
        )
        else None
    )
    extra_notes = [note for note in (ci_note, cli_note, stale_note) if note is not None]
    actions, notes = _apply_parity_and_notes(
        root,
        config,
        writes=writes,
        dry_run=options.dry_run,
        extra_notes=extra_notes,
    )
    ok, verified, verify_steps, failed_step, verify_error = run_init_verification(
        root, config, enabled=options.verify, dry_run=options.dry_run
    )
    return InitResult(
        ok=ok,
        mode=mode,
        project_root=str(root),
        project_name=project_name,
        package_name=package_name,
        actions=actions,
        notes=notes,
        verified=verified,
        verify_steps=verify_steps,
        failed_step=failed_step,
        verify_error=verify_error,
    )
