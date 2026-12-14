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
    from hypragent.gate import GateResult, StepOutcome
    from hypragent.gate_plan import GatePlan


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
    """Check Python patches, shim quarantine and removal conditions."""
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
            help="Fail on lock gaps or shims due for review.",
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
    if outcome.skipped:
        console.print(
            f"[yellow]SKIP[/yellow] {counter} {escape(outcome.name)} "
            f"{escape(outcome.summary)}"
        )
        return
    if outcome.ok:
        summary = f" {escape(outcome.summary)}" if outcome.summary else ""
        console.print(
            f"[green]PASS[/green] {counter} {escape(outcome.name)} "
            f"({outcome.duration_ms}ms){summary}"
        )
        layers = outcome.evidence.get("uncovered_layers")
        if isinstance(layers, list):
            for layer in layers:
                console.print(f"  Uncovered: {escape(str(layer))}")
        return
    err_console.print(
        f"[red]FAIL[/red] {counter} {escape(outcome.name)} ({escape(outcome.command)})"
    )
    if outcome.output:
        err_console.print(escape(outcome.output))


def _print_plan(plan: GatePlan, *, as_json: bool, compact: bool) -> None:
    if as_json:
        typer.echo(plan.model_dump_json(indent=None if compact else 2))
        return
    console.print(f"Plan for {escape(plan.project_root)} (no checks run)")
    for step in plan.steps:
        label = "SETUP" if step.setup else "CHECK"
        detail = step.command
        if step.skip_reason is not None:
            label, detail = "SKIP", step.skip_reason
        description = step.name if detail == step.name else f"{step.name}  {detail}"
        console.print(f"S{step.stage} {label} {escape(description)}")
        for target in step.targets:
            required = step.stage == 3 and target.name in plan.required_live
            suffix = ", required" if required else ""
            console.print(f"    {escape(target.name)} ({escape(target.kind)}{suffix})")


def _print_result(result: GateResult, *, as_json: bool, compact: bool) -> None:
    if compact:
        import json

        from hypragent.gate_report import compact_gate_result

        typer.echo(json.dumps(compact_gate_result(result), separators=(",", ":")))
    elif as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        elapsed_s = result.duration_ms / 1000
        passed = sum(s.status == "pass" for s in result.steps)
        skipped = sum(s.skipped for s in result.steps)
        failed = len(result.steps) - passed - skipped
        counts = f"{passed} passed, {failed} failed, {skipped} skipped"
        if result.not_run:
            counts += f", {len(result.not_run)} not run"
        if result.ok:
            console.print(f"[green]OK[/green] {counts} in {elapsed_s:.2f}s.")
        else:
            err_console.print(
                f"[red]FAILED[/red] at `{escape(result.failed_step or 'unknown')}` "
                f"({counts} in {elapsed_s:.2f}s)."
            )
    if not result.ok:
        raise typer.Exit(code=1)


def _gate_range(start: str, end: str, full: bool) -> tuple[int, int]:
    """Validate after parsing output flags so invalid stages also get JSON errors."""
    try:
        first, last = int(start), int(end)
    except ValueError as exc:
        raise ValueError("Gate stages must be integers from 0 to 4.") from exc
    if not (0 <= first <= 4 and 0 <= last <= 4):
        raise ValueError("Gate stages must be between 0 and 4.")
    return (0, 4) if full else (first, last)


def gate_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    from_stage: Annotated[
        str,
        typer.Option(
            "--from-stage",
            metavar="0..4",
            help=(
                "First pipeline stage to run "
                "(0=deps, 1=static/tests, 2=verify, 3=live, 4=perf)."
            ),
        ),
    ] = "1",
    through: Annotated[
        str,
        typer.Option(
            "--through",
            metavar="0..4",
            help="Last pipeline stage to run in strict order (default: 1).",
        ),
    ] = "1",
    full: Annotated[
        bool,
        typer.Option("--full", help="Run all stages from 0 to 4."),
    ] = False,
    sync: Annotated[
        bool,
        typer.Option("--sync", help="Run `uv sync` / `pnpm install` before checks."),
    ] = False,
    frozen: Annotated[
        bool, typer.Option("--frozen", help="Validate locks offline before setup.")
    ] = False,
    fail_fast: Annotated[
        bool,
        typer.Option(
            "--fail-fast/--no-fail-fast",
            help="Stop on the first failing step (default: true).",
        ),
    ] = True,
    plan: Annotated[
        bool,
        typer.Option(
            "--plan", help="Preview steps, targets and skips without running."
        ),
    ] = False,
    require_live: Annotated[
        list[str] | None,
        typer.Option(
            "--require-live",
            metavar="NAME",
            help="Require a named Stage 3 target to run and pass. Repeat for more.",
        ),
    ] = None,
    compact: Annotated[
        bool,
        typer.Option("--compact", help="Emit concise JSON with failure excerpts."),
    ] = False,
    report: Annotated[
        Path | None,
        typer.Option("--report", help="Save the full JSON result to this file."),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Run Stage 1 checks by default. Use --full for all stages (0-4)."""
    from hypragent.config import load_config, resolve_project_root
    from hypragent.fs import atomic_write_text
    from hypragent.gate import run_pipeline_gate

    as_json = as_json or compact
    if plan and report is not None:
        fail(
            "--report requires execution. Use --plan --json to preview.",
            as_json=as_json,
        )
    root = require_existing_dir(path, as_json=as_json)
    try:
        start_stage, end_stage = _gate_range(from_stage, through, full)
        root = resolve_project_root(root)
        config = load_config(root)
        if frozen:
            if start_stage > 1:
                raise ValueError("--frozen requires Stage 0 or 1.")
            config.gate.frozen = True
        if plan:
            from hypragent.gate_plan import plan_gate

            preview = plan_gate(
                root,
                config,
                from_stage=start_stage,
                through_stage=end_stage,
                include_sync=sync,
                required_live=require_live or (),
            )
            _print_plan(preview, as_json=as_json, compact=compact)
            return
        if not as_json:
            console.print(f"Project {escape(str(root))}")
        result = run_pipeline_gate(
            root,
            config,
            from_stage=start_stage,
            through_stage=end_stage,
            include_sync=sync,
            required_live=require_live or (),
            fail_fast=fail_fast,
            on_step_done=None if as_json else _print_gate_step,
        )
        if report is not None:
            atomic_write_text(
                report, result.model_dump_json(indent=2) + "\n", private=True
            )
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)
    _print_result(result, as_json=as_json, compact=compact)


def schema_cmd() -> None:
    """Print the JSON Schema for tool.hypragent or package.json hypragent."""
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
