"""`hypragent hooks` command group."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from hypragent.cli.common import (
    console,
    emit_json,
    err_console,
    fail,
    require_existing_dir,
)

hooks_app = typer.Typer(
    help="Keep `.githooks/` wrappers in strict parity with `hypragent`.",
    add_completion=False,
    no_args_is_help=True,
)


@hooks_app.command("sync")
def hooks_sync(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    activate: Annotated[
        bool,
        typer.Option(
            "--activate/--no-activate",
            help="Configure `git config core.hooksPath .githooks`.",
        ),
    ] = True,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help=(
                "Replace unmanaged `.githooks/` scripts and override existing "
                "`.git/hooks/`."
            ),
        ),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Write thin `.githooks/` wrappers and optionally activate `core.hooksPath`."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.hooks import sync_hooks

    root = require_existing_dir(path, as_json=as_json)
    try:
        root = resolve_project_root(root)
        config = load_config(root)
        sync_result = sync_hooks(
            root, config, dry_run=dry_run, activate=activate, force=force
        )
    except (RuntimeError, ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    has_conflicts = any(p.status == "conflict" for p in sync_result.plans)
    if as_json:
        emit_json(
            {
                "ok": not has_conflicts,
                "project_root": str(root),
                "dry_run": dry_run,
                "files": [
                    {"path": p.path, "status": p.status, "drift": p.drift_reasons}
                    for p in sync_result.plans
                ],
                "activation": sync_result.activation.model_dump(),
            }
        )
        if has_conflicts:
            raise typer.Exit(code=1)
        return

    for plan in sync_result.plans:
        label = (
            f"would_{plan.status}"
            if dry_run and plan.status not in {"unchanged", "conflict"}
            else plan.status
        )
        console.print(f"[cyan]{escape(plan.path)}[/cyan]: {escape(label)}")
        if plan.status == "conflict":
            err_console.print(
                f"[yellow]Conflict:[/yellow] {escape(plan.path)} is unmanaged; "
                "pass `--force` to replace."
            )
    if sync_result.activation.message is not None:
        console.print(f"[yellow]Git:[/yellow] {escape(sync_result.activation.message)}")
    if has_conflicts:
        raise typer.Exit(code=1)


@hooks_app.command("check")
def hooks_check(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Exit non-zero if `.githooks/` drifted from `hypragent`."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.diagnostics import Diagnostic
    from hypragent.hooks import check_hooks, hook_activation_warning

    root = require_existing_dir(path, as_json=as_json)
    try:
        root = resolve_project_root(root)
        config = load_config(root)
        issues = check_hooks(root, config)
        warning = hook_activation_warning(root)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        diagnostics = [
            Diagnostic(rule="hooks:drift", message=issue).model_dump()
            for issue in issues
        ]
        if warning is not None:
            diagnostics.append(
                Diagnostic(
                    rule="hooks:inactive", severity="warning", message=warning
                ).model_dump()
            )
        emit_json(
            {
                "check": "hooks",
                "stage": 1,
                "ok": not issues,
                "issues": issues,
                "warning": warning,
                "diagnostics": diagnostics,
            }
        )
    elif issues:
        for issue in issues:
            err_console.print(f"[red]DRIFT[/red] {escape(issue)}")
        err_console.print("Run `hypragent hooks sync` to restore managed git hooks.")
    else:
        console.print("[green]Managed git hooks are in sync.[/green]")
        if warning is not None:
            console.print(f"[yellow]Warning:[/yellow] {escape(warning)}")

    if issues:
        raise typer.Exit(code=1)
