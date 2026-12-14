"""`hypragent vscode` command group."""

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

vscode_app = typer.Typer(
    help=(
        "Keep `.vscode/` workspace config in strict parity with `pyproject.toml` "
        "or `package.json`."
    ),
    add_completion=False,
    no_args_is_help=True,
)


@vscode_app.command("sync")
def vscode_sync(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Generate or update `.vscode/settings.json` and `.vscode/extensions.json`."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.vscode import sync_vscode

    root = require_existing_dir(path, as_json=as_json)
    try:
        root = resolve_project_root(root)
        config = load_config(root)
        plans = sync_vscode(root, config, dry_run=dry_run)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        emit_json(
            {
                "ok": True,
                "project_root": str(root),
                "dry_run": dry_run,
                "sync_enabled": config.vscode.sync,
                "files": [
                    {"path": p.path, "status": p.status, "drift": p.drift_reasons}
                    for p in plans
                ],
            }
        )
        return

    if not config.vscode.sync:
        console.print("[yellow]Skipped:[/yellow] `vscode.sync` is disabled in config.")
        return

    for plan in plans:
        label = (
            f"would_{plan.status}"
            if dry_run and plan.status != "unchanged"
            else plan.status
        )
        console.print(f"[cyan]{escape(plan.path)}[/cyan]: {escape(label)}")


@vscode_app.command("check")
def vscode_check(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Exit non-zero if `.vscode/` drifted from `pyproject.toml` or `package.json`."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.diagnostics import Diagnostic
    from hypragent.vscode import check_vscode

    root = require_existing_dir(path, as_json=as_json)
    try:
        root = resolve_project_root(root)
        config = load_config(root)
        issues = check_vscode(root, config)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        diagnostics = [
            Diagnostic(rule="vscode:drift", message=issue).model_dump()
            for issue in issues
        ]
        emit_json(
            {
                "check": "vscode",
                "stage": 1,
                "ok": not issues,
                "issues": issues,
                "diagnostics": diagnostics,
            }
        )
    elif not config.vscode.sync:
        console.print("[yellow]Skipped:[/yellow] `vscode.sync` is disabled in config.")
    elif issues:
        for issue in issues:
            err_console.print(f"[red]DRIFT[/red] {escape(issue)}")
        err_console.print("Run `hypragent vscode sync` to restore editor parity.")
    else:
        console.print("[green]VS Code workspace configuration is in sync.[/green]")

    if issues:
        raise typer.Exit(code=1)
