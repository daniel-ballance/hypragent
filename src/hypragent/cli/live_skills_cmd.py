"""`hypragent live` command and `hypragent skills` command group."""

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

skills_app = typer.Typer(
    help="Keep bundled portable agent skills (`SKILL.md`) in sync with `hypragent`.",
    add_completion=False,
    no_args_is_help=True,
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

    root = resolve_project_root(require_existing_dir(path, as_json=as_json))
    try:
        config = load_config(root)
        report = run_live_validation(root, config, target_filter=target)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        if not report.ok:
            raise typer.Exit(code=1)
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


@skills_app.command("list")
def skills_list(
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """List the agent skills bundled with `hypragent`."""
    from hypragent.templates.skills import BUNDLED_SKILLS

    skills = list(BUNDLED_SKILLS.values())
    if as_json:
        emit_json(
            {
                "skills": [
                    {"slug": s.slug, "name": s.name, "summary": s.summary}
                    for s in skills
                ]
            }
        )
        return
    for skill in skills:
        console.print(
            f"[cyan]{escape(skill.slug)}[/cyan] ({escape(skill.name)}): "
            f"{escape(skill.summary)}"
        )


@skills_app.command("sync")
def skills_sync(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Replace unmanaged `SKILL.md` files."),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Write enabled bundled skills and remove stale managed ones."""
    from hypragent.config import load_config
    from hypragent.skills import sync_skills

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        plans = sync_skills(root, config, dry_run=dry_run, force=force)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    has_conflicts = any(p.status == "conflict" for p in plans)
    if as_json:
        emit_json(
            {
                "ok": not has_conflicts,
                "project_root": str(root),
                "dry_run": dry_run,
                "files": [
                    {
                        "slug": p.slug,
                        "path": p.path,
                        "status": p.status,
                        "drift": p.drift_reasons,
                    }
                    for p in plans
                ],
            }
        )
        if has_conflicts:
            raise typer.Exit(code=1)
        return

    for plan in plans:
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
    if has_conflicts:
        raise typer.Exit(code=1)


@skills_app.command("check")
def skills_check(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Exit non-zero if bundled skills drifted from `hypragent`."""
    from hypragent.config import load_config
    from hypragent.diagnostics import Diagnostic
    from hypragent.skills import check_skills

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        issues = check_skills(root, config)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    if as_json:
        emit_json(
            {
                "check": "skills",
                "ok": not issues,
                "issues": issues,
                "diagnostics": [
                    Diagnostic(rule="skills:drift", message=issue).model_dump()
                    for issue in issues
                ],
            }
        )
    elif issues:
        for issue in issues:
            err_console.print(f"[red]DRIFT[/red] {escape(issue)}")
        err_console.print("Run `hypragent skills sync` to restore bundled skills.")
    else:
        console.print("[green]Bundled agent skills are in sync.[/green]")

    if issues:
        raise typer.Exit(code=1)


def register_live_and_skills_commands(app: typer.Typer) -> None:
    """Attach the `live` command and `skills` group to the root app."""
    app.command("live")(live_cmd)
    app.add_typer(skills_app, name="skills")
