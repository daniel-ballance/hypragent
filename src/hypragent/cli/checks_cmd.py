"""`hypragent hygiene`, `shims`, `deps`, and `gate` command registrations."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table

from hypragent.cli.common import console, emit_check_report, err_console, fail


def hygiene_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    update_ratchet: Annotated[
        bool,
        typer.Option(
            "--update-ratchet",
            help="Shrink `.hypragent/ratchet.json` downward to current levels.",
        ),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Check file/function size caps, nesting, private imports, and boundaries."""
    from hypragent.config import load_config
    from hypragent.hygiene import check_hygiene

    root = path.resolve()
    try:
        config = load_config(root)
        report = check_hygiene(root, config, update_ratchet=update_ratchet)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)
    emit_check_report(report, as_json=as_json)


def shims_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Audit `SHIM(<pkg>):` quarantine, `Remove when:` notes, and escape hatches."""
    from hypragent.config import load_config
    from hypragent.shims import check_shims

    root = path.resolve()
    try:
        config = load_config(root)
        report = check_shims(root, config)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)
    emit_check_report(report, as_json=as_json)


def deps_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    offline: Annotated[
        bool,
        typer.Option(
            "--offline",
            help="Inspect local lockfiles and shims without querying registries.",
        ),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Exit non-zero if outdated dependencies have active SHIMs.",
        ),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Audit locked dependencies and join them against active `SHIM()` tags."""
    from hypragent.config import load_config
    from hypragent.deps import audit_dependencies

    root = path.resolve()
    try:
        config = load_config(root)
        report = audit_dependencies(root, config, offline=offline)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    failed = strict and bool(report.warnings)
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        if failed:
            raise typer.Exit(code=1)
        return

    table = Table(title="hypragent deps")
    table.add_column("Ecosystem", style="cyan")
    table.add_column("Package", style="white")
    table.add_column("Locked", style="green")
    table.add_column("Latest", style="yellow")
    table.add_column("Shims", style="magenta")
    for dep in report.dependencies:
        table.add_row(
            escape(dep.ecosystem),
            escape(dep.name),
            escape(dep.locked_version or "-"),
            escape(dep.latest_version or ("offline" if offline else "-")),
            str(len(dep.shims)),
        )
    console.print(table)
    for warning in report.warnings:
        console.print(f"[yellow]Warning:[/yellow] {escape(warning)}")
    if failed:
        raise typer.Exit(code=1)


def gate_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    sync: Annotated[
        bool,
        typer.Option("--sync", help="Run `uv sync` / `pnpm install` before checks."),
    ] = False,
    fail_fast: Annotated[
        bool,
        typer.Option(
            "--fail-fast/--no-fail-fast",
            help="Stop on the first failing step (default: true).",
        ),
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Run the unified Stage 1 verification gate for the configured stacks."""
    from hypragent.config import load_config
    from hypragent.gate import run_stage1_gate

    root = path.resolve()
    try:
        config = load_config(root)
        result = run_stage1_gate(root, config, include_sync=sync, fail_fast=fail_fast)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        if not result.ok:
            raise typer.Exit(code=1)
        return

    for step in result.steps:
        if step.ok:
            console.print(f"[green]PASS[/green] {escape(step.name)}")
        else:
            err_console.print(
                f"[red]FAIL[/red] {escape(step.name)} ({escape(step.command)})"
            )
            if step.output:
                err_console.print(escape(step.output))
    if not result.ok:
        raise typer.Exit(code=1)


def register_slice2_commands(app: typer.Typer) -> None:
    """Attach `hygiene`, `shims`, `deps`, and `gate` commands to the root app."""
    app.command("hygiene")(hygiene_cmd)
    app.command("shims")(shims_cmd)
    app.command("deps")(deps_cmd)
    app.command("gate")(gate_cmd)
