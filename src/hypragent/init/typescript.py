"""Plan-then-apply bootstrapping for standalone and companion TypeScript packages."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from hypragent.config import (
    HypragentConfig,
    Profile,
    WebFramework,
    detect_web_framework,
)
from hypragent.fs import parse_jsonc_object, read_json_object
from hypragent.hooks import is_inside_git_worktree, plan_hooks_sync, sync_hooks
from hypragent.init.common import (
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
)
from hypragent.templates import (
    render_index_html,
    render_react_app,
    render_react_main,
    render_state_test_ts,
    render_state_ts,
    render_svelte_app,
    render_svelte_config,
    render_svelte_main,
    render_tokens_css,
    render_ts_agents_md,
    render_ts_api,
    render_ts_api_test,
    render_ts_ci_workflow,
    render_ts_cli,
    render_ts_cli_test,
    render_ts_gitignore,
    render_ts_index,
    render_ts_makefile,
    render_ts_readme_md,
    render_ts_server,
    render_vite_config,
)
from hypragent.ts_merge import (
    merge_package_json,
    merge_tsconfig_json,
    normalize_npm_name,
)
from hypragent.vscode import plan_vscode_sync, sync_vscode


def _starter_source_files(
    project_name: str,
    *,
    profile: Profile,
    framework: WebFramework | None,
) -> list[tuple[str, str]]:
    if framework == "react":
        return [
            ("index.html", render_index_html(project_name, "react")),
            ("src/styles/tokens.css", render_tokens_css()),
            ("src/lib/state.ts", render_state_ts()),
            ("src/lib/state.test.ts", render_state_test_ts()),
            ("src/App.tsx", render_react_app(project_name)),
            ("src/main.tsx", render_react_main()),
        ]
    if framework == "svelte":
        return [
            ("svelte.config.js", render_svelte_config()),
            ("index.html", render_index_html(project_name, "svelte")),
            ("src/styles/tokens.css", render_tokens_css()),
            ("src/lib/state.ts", render_state_ts()),
            ("src/lib/state.test.ts", render_state_test_ts()),
            ("src/App.svelte", render_svelte_app(project_name)),
            ("src/main.ts", render_svelte_main()),
        ]
    if profile == "cli":
        return [
            ("src/cli.ts", render_ts_cli(project_name)),
            ("src/cli.test.ts", render_ts_cli_test(project_name)),
        ]
    if profile == "api":
        return [
            ("src/api.ts", render_ts_api()),
            ("src/server.ts", render_ts_server()),
            ("src/api.test.ts", render_ts_api_test()),
        ]
    return [
        ("src/lib/state.ts", render_state_ts()),
        ("src/lib/state.test.ts", render_state_test_ts()),
        ("src/index.ts", render_ts_index()),
    ]


def _detect_ts_source_dir(pkg_root: Path) -> str:
    for candidate in ("src", "lib", "app"):
        if (pkg_root / candidate).is_dir():
            return candidate
    return "src"


def _detect_other_js_lockfile(root: Path) -> str | None:
    if (root / "pnpm-lock.yaml").is_file():
        return None
    for name in ("package-lock.json", "yarn.lock", "bun.lock", "bun.lockb"):
        if (root / name).is_file():
            return name
    return None


def plan_ts_package(
    pkg_root: Path,
    *,
    project_name: str,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
    standalone: bool = True,
    dry_run: bool = False,
    path_prefix: str = "",
) -> tuple[bool, WebFramework | None, str, list[PlannedWrite]]:
    """Parse and validate all TS package merges/seeds before writing anything."""
    package_json = pkg_root / "package.json"
    tsconfig_json = pkg_root / "tsconfig.json"
    greenfield = not package_json.is_file()

    existing_pkg_raw = (
        package_json.read_text(encoding="utf-8") if package_json.is_file() else ""
    )
    existing_pkg_data = (
        parse_jsonc_object(existing_pkg_raw, str(package_json))
        if existing_pkg_raw.strip()
        else {}
    )
    effective_framework = (
        framework if framework is not None else detect_web_framework(existing_pkg_data)
    )
    source_dir = "src" if greenfield else _detect_ts_source_dir(pkg_root)
    include_vite_config = greenfield or (pkg_root / "vite.config.ts").is_file()

    merged_pkg = merge_package_json(
        existing_pkg_raw,
        project_name=project_name,
        profile=profile,
        framework=effective_framework,
        standalone=standalone,
        source_dir=source_dir,
        include_vite_config=include_vite_config,
    )
    existing_ts_raw = (
        tsconfig_json.read_text(encoding="utf-8") if tsconfig_json.is_file() else ""
    )
    merged_ts = merge_tsconfig_json(existing_ts_raw, framework=effective_framework)

    writes: list[PlannedWrite] = [
        plan_merged_file(
            package_json, f"{path_prefix}package.json", merged_pkg, dry_run=dry_run
        ),
        plan_merged_file(
            tsconfig_json, f"{path_prefix}tsconfig.json", merged_ts, dry_run=dry_run
        ),
    ]

    if greenfield:
        writes.append(
            plan_seed_file(
                pkg_root,
                "vite.config.ts",
                render_vite_config(profile=profile, framework=effective_framework),
                path_prefix=path_prefix,
                dry_run=dry_run,
            )
        )
        for rel_path, content in _starter_source_files(
            project_name, profile=profile, framework=effective_framework
        ):
            writes.append(
                plan_seed_file(
                    pkg_root,
                    rel_path,
                    content,
                    path_prefix=path_prefix,
                    dry_run=dry_run,
                )
            )
    elif effective_framework == "svelte":
        writes.append(
            plan_seed_file(
                pkg_root,
                "svelte.config.js",
                render_svelte_config(),
                path_prefix=path_prefix,
                dry_run=dry_run,
            )
        )

    return greenfield, effective_framework, merged_pkg, writes


def _resolve_ts_project_name(root: Path, explicit_name: str | None) -> str:
    if explicit_name is not None and explicit_name != "":
        return normalize_npm_name(explicit_name)
    package_json = root / "package.json"
    if package_json.is_file():
        existing = read_json_object(package_json)
        raw_name = existing.get("name")
        if isinstance(raw_name, str) and raw_name.strip():
            return normalize_npm_name(raw_name)
    return normalize_npm_name(root.name)


def _config_from_merged_package_json(
    merged_pkg: str,
    framework: WebFramework | None,
) -> HypragentConfig:
    parsed = parse_jsonc_object(merged_pkg, "package.json")
    raw_hypr = parsed.get("hypragent")
    if isinstance(raw_hypr, dict):
        merged = dict(raw_hypr)
        merged.setdefault("stacks", ["typescript"])
        if "web_framework" not in merged and framework is not None:
            merged["web_framework"] = framework
        return HypragentConfig.model_validate(merged)
    return HypragentConfig(stacks=["typescript"], web_framework=framework)


def _plan_ts_repo_seeds(
    root: Path,
    *,
    project_name: str,
    options: InitOptions,
    framework: WebFramework | None,
    seed_ci: bool,
) -> list[PlannedWrite]:
    writes: list[PlannedWrite] = [
        plan_seed_file(
            root, ".gitignore", render_ts_gitignore(), dry_run=options.dry_run
        ),
        plan_seed_file(
            root,
            "Makefile",
            render_ts_makefile(project_name),
            dry_run=options.dry_run,
        ),
        plan_seed_file(
            root,
            "AGENTS.md",
            render_ts_agents_md(
                project_name, profile=options.profile, framework=framework
            ),
            dry_run=options.dry_run,
        ),
        plan_seed_file(
            root,
            "README.md",
            render_ts_readme_md(
                project_name,
                profile=options.profile,
                framework=framework,
            ),
            dry_run=options.dry_run,
        ),
    ]
    if seed_ci:
        writes.append(
            plan_seed_file(
                root,
                ".github/workflows/ci.yml",
                render_ts_ci_workflow(),
                dry_run=options.dry_run,
            )
        )
    return writes


def init_standalone_typescript(options: InitOptions) -> InitResult:
    """Bootstrap or adopt a standalone TypeScript repository (plan-then-apply)."""
    if options.web_framework is not None and options.profile != "lib":
        raise ValueError(
            "Cannot combine `--web-framework` with `--profile cli` or `--profile api` "
            "in standalone TypeScript mode."
        )

    root = options.target_dir.resolve()
    project_name = _resolve_ts_project_name(root, options.name)
    greenfield, framework, merged_pkg, writes = plan_ts_package(
        root,
        project_name=project_name,
        profile=options.profile,
        framework=options.web_framework,
        standalone=True,
        dry_run=options.dry_run,
    )
    mode: Literal["greenfield", "brownfield"] = (
        "greenfield" if greenfield else "brownfield"
    )
    config = _config_from_merged_package_json(merged_pkg, framework)
    seed_ci, ci_note = should_seed_ci(root, options.with_ci)
    writes.extend(
        _plan_ts_repo_seeds(
            root,
            project_name=project_name,
            options=options,
            framework=framework,
            seed_ci=seed_ci,
        )
    )

    vscode_plans = plan_vscode_sync(root, config)
    hook_plans = plan_hooks_sync(root, config)
    if not options.dry_run:
        root.mkdir(parents=True, exist_ok=True)
        if greenfield and not is_inside_git_worktree(root):
            run_cmd(["git", "init", "-b", "main"], cwd=root)

    actions = apply_planned_writes(writes)
    hook_sync = sync_hooks(
        root,
        config,
        dry_run=options.dry_run,
        activate=True,
        skip_if_multi_worktree=True,
    )
    actions.extend(
        preview_plan_action(
            root, plan.path, plan.status, plan.content, dry_run=options.dry_run
        )
        for plan in hook_sync.plans
    )
    vscode_applied = (
        vscode_plans if options.dry_run else sync_vscode(root, config, dry_run=False)
    )
    actions.extend(
        preview_plan_action(
            root, plan.path, plan.status, plan.content, dry_run=options.dry_run
        )
        for plan in vscode_applied
    )
    other_lockfile = _detect_other_js_lockfile(root)
    lockfile_note = (
        f"Detected `{other_lockfile}` (preserved untouched); hypragent's generated "
        "scripts and `hypragent gate` assume `pnpm`."
        if other_lockfile is not None
        else None
    )
    notes = [
        *([] if ci_note is None else [ci_note]),
        *([] if lockfile_note is None else [lockfile_note]),
        *hook_conflict_notes(hook_plans),
        *(
            []
            if hook_sync.activation.message is None
            else [hook_sync.activation.message]
        ),
    ]
    ok, verified, verify_steps, failed_step, verify_error = run_init_verification(
        root, config, enabled=options.verify, dry_run=options.dry_run
    )
    return InitResult(
        ok=ok,
        mode=mode,
        project_root=str(root),
        project_name=project_name,
        package_name=project_name,
        actions=actions,
        notes=notes,
        verified=verified,
        verify_steps=verify_steps,
        failed_step=failed_step,
        verify_error=verify_error,
    )
