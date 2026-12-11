"""`hypragent hygiene`, `shims`, `deps`, `gate`, and `schema` commands."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.markup import escape
from rich.table import Table

from hypragent.cli.common import (
    console,
    emit_check_report,
    err_console,
    fail,
    require_existing_dir,
)

if TYPE_CHECKING:
    from hypragent.gate import StepOutcome


def hygiene_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    baseline: Annotated[
        bool,
        typer.Option(
            "--baseline",
            help="Create initial `.hypragent/ratchet.json` from current legacy debt.",
        ),
    ] = False,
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

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        report = check_hygiene(
            root, config, update_ratchet=update_ratchet, baseline=baseline
        )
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

    root = require_existing_dir(path, as_json=as_json)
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

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        report = audit_dependencies(root, config, offline=offline, strict=strict)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        if not report.ok:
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
    if not report.ok:
        raise typer.Exit(code=1)


def _print_gate_step(outcome: StepOutcome, idx: int, total: int) -> None:
    counter = escape(f"[S{outcome.stage} {idx}/{total}]")
    if outcome.ok:
        console.print(
            f"[green]PASS[/green] {counter} {escape(outcome.name)} "
            f"({outcome.duration_ms}ms)"
        )
        return
    err_console.print(
        f"[red]FAIL[/red] {counter} {escape(outcome.name)} ({escape(outcome.command)})"
    )
    if outcome.output:
        err_console.print(escape(outcome.output))


def gate_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    from_stage: Annotated[
        int,
        typer.Option(
            "--from-stage",
            min=0,
            max=4,
            help=(
                "First pipeline stage to run "
                "(0=deps, 1=static/tests, 2=verify, 3=live, 4=perf)."
            ),
        ),
    ] = 1,
    through: Annotated[
        int,
        typer.Option(
            "--through",
            min=0,
            max=4,
            help="Last pipeline stage to run in strict order (default: 1).",
        ),
    ] = 1,
    full: Annotated[
        bool,
        typer.Option(
            "--full",
            help="Run the full Stage 0 -> 4 verification pipeline.",
        ),
    ] = False,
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
    """Run the unified Stage 0-4 verification gate for the configured stacks."""
    from hypragent.config import load_config
    from hypragent.gate import run_pipeline_gate

    start_stage = 0 if full else from_stage
    end_stage = 4 if full else through
    if start_stage > end_stage:
        fail(
            f"`--from-stage` ({start_stage}) cannot exceed `--through` ({end_stage}).",
            as_json=as_json,
        )

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        result = run_pipeline_gate(
            root,
            config,
            from_stage=start_stage,
            through_stage=end_stage,
            include_sync=sync,
            fail_fast=fail_fast,
            on_step_done=None if as_json else _print_gate_step,
        )
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        if not result.ok:
            raise typer.Exit(code=1)
        return

    elapsed_s = result.duration_ms / 1000
    passed = sum(1 for s in result.steps if s.ok)
    if result.ok:
        console.print(
            f"[green]OK[/green] {passed}/{len(result.steps)} steps passed "
            f"in {elapsed_s:.2f}s."
        )
        return
    err_console.print(
        f"[red]FAILED[/red] at `{escape(result.failed_step or 'unknown')}` "
        f"({passed}/{len(result.steps)} ran & passed in {elapsed_s:.2f}s)."
    )
    raise typer.Exit(code=1)


def schema_cmd() -> None:
    """Print the JSON Schema for `[tool.hypragent]` / `package.json["hypragent"]`."""
    import json

    from hypragent.config import HypragentConfig

    typer.echo(json.dumps(HypragentConfig.model_json_schema(), indent=2))


def register_slice2_commands(app: typer.Typer) -> None:
    """Attach `hygiene`, `shims`, `deps`, `gate`, and `schema` commands."""
    app.command("hygiene")(hygiene_cmd)
    app.command("shims")(shims_cmd)
    app.command("deps")(deps_cmd)
    app.command("gate")(gate_cmd)
    app.command("schema")(schema_cmd)
