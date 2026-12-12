"""`hypragent live` command registration."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from hypragent.cli.common import (
    console,
    err_console,
    fail,
    require_existing_dir,
)


def live_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    target: Annotated[
        str | None,
        typer.Option("--target", help="Run only the named live target."),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Run deterministic Stage 3 live smoke targets against the real artifact."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.live import run_live_validation

    root = require_existing_dir(path, as_json=as_json)
    try:
        root = resolve_project_root(root)
        config = load_config(root)
        report = run_live_validation(root, config, target_filter=target)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        if not report.ok:
            raise typer.Exit(code=1)
        return

    if report.skipped:
        console.print(f"[yellow]SKIP[/yellow] {escape(report.summary or '')}")
        return
    for outcome in report.targets:
        meta = f"({outcome.kind}, {outcome.tier}, {outcome.duration_ms}ms)"
        if outcome.ok:
            console.print(f"[green]PASS[/green] {escape(outcome.name)} {meta}")
            continue
        err_console.print(
            f"[red]FAIL[/red] {escape(outcome.name)} {meta}: {escape(outcome.detail)}"
        )
        err_console.print(f"  command: {escape(outcome.command)}")
        if outcome.artifact_path is not None:
            err_console.print(f"  log: {escape(outcome.artifact_path)}")
    for layer in report.uncovered_layers:
        console.print(f"[yellow]Uncovered:[/yellow] {escape(layer)}")
    for artifact in report.artifacts:
        console.print(f"[cyan]Artifact:[/cyan] {escape(artifact)}")
    label = "[green]OK[/green]" if report.ok else "[red]FAILED[/red]"
    (console if report.ok else err_console).print(
        f"{label} {escape(report.summary or '')}"
    )
    if not report.ok:
        raise typer.Exit(code=1)


def register_live_command(app: typer.Typer) -> None:
    """Attach the `live` command to the root app."""
    app.command("live")(live_cmd)
