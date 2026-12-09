"""Greenfield and brownfield bootstrapping for standalone and companion TypeScript."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from hypragent.config import HypragentConfig, Profile, WebFramework, load_config
from hypragent.fs import atomic_write_text, read_json_object
from hypragent.hooks import check_hooks, sync_hooks
from hypragent.ts_merge import (
    detect_web_framework,
    merge_package_json,
    merge_tsconfig_json,
    normalize_npm_name,
)
from hypragent.ts_templates import (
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
from hypragent.vscode import check_vscode, sync_vscode

ActionKind = Literal[
    "created",
    "updated",
    "unchanged",
    "skipped_existing",
    "would_create",
    "would_update",
]


def _run_ts_cmd(argv: list[str], cwd: Path) -> None:
    proc = subprocess.run(
        argv,
        cwd=cwd,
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


def _merge_json_file(
    path: Path,
    display_path: str,
    merger: Callable[[str], str],
    *,
    dry_run: bool,
) -> tuple[str, ActionKind]:
    exists = path.is_file()
    existing = path.read_text(encoding="utf-8") if exists else ""
    merged = merger(existing)
    if exists and merged == existing:
        return display_path, "unchanged"
    if dry_run:
        return display_path, "would_update" if exists else "would_create"
    atomic_write_text(path, merged)
    return display_path, "updated" if exists else "created"


def _write_seed(
    pkg_root: Path,
    rel_path: str,
    content: str,
    *,
    path_prefix: str = "",
    overwrite: bool = False,
    dry_run: bool = False,
) -> tuple[str, ActionKind]:
    display = f"{path_prefix}{rel_path}"
    target = pkg_root / rel_path
    exists = target.is_file()
    if exists and not overwrite:
        return display, "skipped_existing"
    if exists and target.read_text(encoding="utf-8") == content:
        return display, "unchanged"
    if dry_run:
        return display, "would_update" if exists else "would_create"
    atomic_write_text(target, content)
    return display, "updated" if exists else "created"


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


def init_ts_package(
    pkg_root: Path,
    *,
    project_name: str,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
    standalone: bool = True,
    dry_run: bool = False,
    path_prefix: str = "",
) -> tuple[bool, list[tuple[str, ActionKind]]]:
    """Merge TS config and seed starter sources in `pkg_root` (standalone or `web/`)."""
    package_json = pkg_root / "package.json"
    greenfield = not package_json.is_file()
    if not dry_run:
        pkg_root.mkdir(parents=True, exist_ok=True)

    actions: list[tuple[str, ActionKind]] = [
        _merge_json_file(
            package_json,
            f"{path_prefix}package.json",
            lambda raw: merge_package_json(
                raw,
                project_name=project_name,
                profile=profile,
                framework=framework,
                standalone=standalone,
            ),
            dry_run=dry_run,
        ),
        _merge_json_file(
            pkg_root / "tsconfig.json",
            f"{path_prefix}tsconfig.json",
            lambda raw: merge_tsconfig_json(raw, framework=framework),
            dry_run=dry_run,
        ),
        _write_seed(
            pkg_root,
            "vite.config.ts",
            render_vite_config(profile=profile, framework=framework),
            path_prefix=path_prefix,
            dry_run=dry_run,
        ),
    ]

    if greenfield:
        for rel_path, content in _starter_source_files(
            project_name, profile=profile, framework=framework
        ):
            actions.append(
                _write_seed(
                    pkg_root,
                    rel_path,
                    content,
                    path_prefix=path_prefix,
                    dry_run=dry_run,
                )
            )
    elif framework == "svelte":
        actions.append(
            _write_seed(
                pkg_root,
                "svelte.config.js",
                render_svelte_config(),
                path_prefix=path_prefix,
                dry_run=dry_run,
            )
        )

    return greenfield, actions


def verify_ts_package(
    pkg_root: Path,
    *,
    standalone: bool,
    label_prefix: str = "",
) -> list[str]:
    """Run pnpm install and Stage 1 TypeScript checks in `pkg_root`."""
    steps: list[tuple[str, list[str]]] = [
        ("pnpm install", ["pnpm", "install"]),
        ("pnpm fmt:check", ["pnpm", "run", "fmt:check"]),
        ("pnpm lint", ["pnpm", "run", "lint"]),
        ("pnpm check", ["pnpm", "run", "check"]),
        ("pnpm deadcode", ["pnpm", "run", "deadcode"]),
        ("pnpm test", ["pnpm", "test"]),
        ("pnpm build", ["pnpm", "run", "build"]),
    ]
    if standalone:
        steps.append(("pnpm md:check", ["pnpm", "run", "md:check"]))

    completed: list[str] = []
    for label, cmd in steps:
        _run_ts_cmd(cmd, cwd=pkg_root)
        completed.append(f"{label_prefix}{label}")
    return completed


def _resolve_ts_identity(
    root: Path,
    *,
    explicit_name: str | None,
    explicit_framework: WebFramework | None,
) -> tuple[str, WebFramework | None]:
    package_json = root / "package.json"
    existing_data = read_json_object(package_json) if package_json.is_file() else {}
    raw_name = existing_data.get("name")
    if explicit_name is not None and explicit_name != "":
        project_name = normalize_npm_name(explicit_name)
    elif isinstance(raw_name, str) and raw_name.strip():
        project_name = normalize_npm_name(raw_name)
    else:
        project_name = normalize_npm_name(root.name)

    framework = (
        explicit_framework
        if explicit_framework is not None
        else detect_web_framework(existing_data)
    )
    return project_name, framework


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


def _should_seed_ts_ci(root: Path, with_ci: bool | None) -> tuple[bool, str | None]:
    if with_ci is True:
        return True, None
    if with_ci is False:
        return False, None
    if _has_github_remote(root):
        return True, None
    return (
        False,
        "Skipped `.github/workflows/ci.yml` (no `github.com` remote detected; "
        "pass `--ci` to seed it).",
    )


def _plan_status_to_action(status: str, *, dry_run: bool) -> ActionKind:
    if status == "unchanged":
        return "unchanged"
    if dry_run:
        return "would_create" if status == "create" else "would_update"
    return "created" if status == "create" else "updated"


def init_standalone_typescript(
    root: Path,
    *,
    name: str | None,
    profile: Profile,
    web_framework: WebFramework | None,
    with_ci: bool | None,
    dry_run: bool,
    verify: bool,
) -> tuple[
    Literal["greenfield", "brownfield"],
    str,
    list[tuple[str, ActionKind]],
    list[str],
    bool,
    list[str],
]:
    """Bootstrap or adopt a standalone TypeScript repository."""
    if web_framework is not None and profile != "lib":
        raise ValueError(
            "Cannot combine `--web-framework` with `--profile cli` or `--profile api` "
            "in standalone TypeScript mode."
        )

    project_name, framework = _resolve_ts_identity(
        root,
        explicit_name=name,
        explicit_framework=web_framework,
    )
    greenfield_before = not (root / "package.json").is_file()
    if greenfield_before and not dry_run:
        root.mkdir(parents=True, exist_ok=True)
        if not (root / ".git").exists():
            _run_ts_cmd(["git", "init", "-b", "main"], cwd=root)

    greenfield, actions = init_ts_package(
        root,
        project_name=project_name,
        profile=profile,
        framework=framework,
        standalone=True,
        dry_run=dry_run,
    )
    mode: Literal["greenfield", "brownfield"] = (
        "greenfield" if greenfield else "brownfield"
    )

    seed_ci, ci_note = _should_seed_ts_ci(root, with_ci)
    repo_seeds: list[tuple[str, str, bool]] = [
        (".gitignore", render_ts_gitignore(), greenfield),
        ("Makefile", render_ts_makefile(project_name), False),
        (
            "AGENTS.md",
            render_ts_agents_md(project_name, profile=profile, framework=framework),
            False,
        ),
        (
            "README.md",
            render_ts_readme_md(project_name, profile=profile, framework=framework),
            False,
        ),
    ]
    if seed_ci:
        repo_seeds.append((".github/workflows/ci.yml", render_ts_ci_workflow(), False))

    for rel_path, content, overwrite in repo_seeds:
        actions.append(
            _write_seed(root, rel_path, content, overwrite=overwrite, dry_run=dry_run)
        )

    config = (
        HypragentConfig(stacks=["typescript"], web_framework=framework)
        if dry_run and greenfield
        else load_config(root)
    )
    hook_sync = sync_hooks(
        root,
        config,
        dry_run=dry_run,
        activate=True,
        skip_if_multi_worktree=True,
    )
    actions.extend(
        (plan.path, _plan_status_to_action(plan.status, dry_run=dry_run))
        for plan in hook_sync.plans
    )
    notes = [
        note for note in (ci_note, hook_sync.activation.message) if note is not None
    ]
    actions.extend(
        (plan.path, _plan_status_to_action(plan.status, dry_run=dry_run))
        for plan in sync_vscode(root, config, dry_run=dry_run)
    )

    verified = False
    verify_steps: list[str] = []
    if verify and not dry_run:
        verify_steps = verify_ts_package(root, standalone=True)
        drift = check_vscode(root, config)
        if drift:
            raise RuntimeError("VS Code parity check failed:\n" + "\n".join(drift))
        verify_steps.append("vscode check")
        hook_drift = check_hooks(root, config)
        if hook_drift:
            raise RuntimeError(
                "Git hooks parity check failed:\n" + "\n".join(hook_drift)
            )
        verify_steps.append("hooks check")
        verified = True

    return mode, project_name, actions, notes, verified, verify_steps
