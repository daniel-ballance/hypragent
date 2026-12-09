"""Typer + Rich command-line interface for `hypragent`."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from hypragent import __version__
from hypragent.config import Stack, load_config
from hypragent.fs import format_json
from hypragent.vscode import check_vscode, sync_vscode


class ProfileChoice(StrEnum):
    """CLI choices for `--profile`."""

    LIB = "lib"
    CLI = "cli"
    API = "api"


class StackChoice(StrEnum):
    """CLI choices for repeatable `--with` stack options."""

    RUST_PYO3 = "rust-pyo3"
    TYPESCRIPT_WEB = "typescript-web"


class WebFrameworkChoice(StrEnum):
    """CLI choices for `--web-framework`."""

    REACT = "react"
    SVELTE = "svelte"


app = typer.Typer(
    name="hypragent",
    help=(
        "Cozy, strict, deterministic guardrails and bootstrapping for agentic"
        " development."
    ),
    add_completion=False,
    no_args_is_help=True,
)
vscode_app = typer.Typer(
    help="Keep `.vscode/` workspace config in strict parity with `pyproject.toml`.",
    add_completion=False,
    no_args_is_help=True,
)
app.add_typer(vscode_app, name="vscode")

console = Console()
err_console = Console(stderr=True)


@app.command()
def version() -> None:
    """Print the installed `hypragent` version."""
    console.print(f"hypragent {__version__}")


@app.command()
def init(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    name: Annotated[
        str | None, typer.Option("--name", help="Explicit project distribution name.")
    ] = None,
    profile: Annotated[
        ProfileChoice,
        typer.Option("--profile", help="Starter profile: lib, cli, or api."),
    ] = ProfileChoice.LIB,
    with_stack: Annotated[
        list[StackChoice] | None,
        typer.Option(
            "--with",
            help="Additional stack layer (repeatable): rust-pyo3, typescript-web.",
        ),
    ] = None,
    web_framework: Annotated[
        WebFrameworkChoice | None,
        typer.Option(
            "--web-framework",
            help="Web framework when using typescript-web: react or svelte.",
        ),
    ] = None,
    python: Annotated[
        str | None, typer.Option("--python", help="Python version passed to `uv init`.")
    ] = None,
    with_db: Annotated[
        bool,
        typer.Option("--with-db", help="Include SQLModel in project dependencies."),
    ] = False,
    ci: Annotated[
        bool,
        typer.Option(
            "--ci/--no-ci", help="Seed `.github/workflows/ci.yml` when absent."
        ),
    ] = True,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify/--no-verify", help="Run `uv sync` and Stage 1 checks after init."
        ),
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Bootstrap a new project via `uv init` or adopt an existing repo."""
    from hypragent.init_project import InitOptions, init_project

    stacks: list[Stack] = ["python"]
    for extra in with_stack or []:
        if extra.value not in stacks:
            stacks.append(extra.value)

    try:
        result = init_project(
            InitOptions(
                target_dir=path,
                name=name,
                profile=profile.value,
                stacks=stacks,
                web_framework=web_framework.value
                if web_framework is not None
                else None,
                python_version=python,
                with_ci=ci,
                with_db=with_db,
                dry_run=dry_run,
                verify=verify,
            )
        )
    except (RuntimeError, ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        return

    table = Table(title=f"hypragent init ({result.mode}): {result.project_name}")
    table.add_column("File", style="cyan")
    table.add_column("Status", style="green")
    for action in result.actions:
        table.add_row(action.path, action.kind)
    console.print(table)

    if result.verified:
        console.print(f"[green]Verified:[/green] {' -> '.join(result.verify_steps)}")
    elif dry_run:
        console.print("[yellow]Dry run:[/yellow] no files were modified.")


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
    root = path.resolve()
    try:
        config = load_config(root)
        plans = sync_vscode(root, config, dry_run=dry_run)
    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        payload: dict[str, object] = {
            "project_root": str(root),
            "dry_run": dry_run,
            "files": [
                {"path": p.path, "status": p.status, "drift": p.drift_reasons}
                for p in plans
            ],
        }
        typer.echo(format_json(payload).rstrip("\n"))
        return

    for plan in plans:
        label = (
            f"would_{plan.status}"
            if dry_run and plan.status != "unchanged"
            else plan.status
        )
        console.print(f"[cyan]{plan.path}[/cyan]: {label}")


@vscode_app.command("check")
def vscode_check(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Exit non-zero if `.vscode/` configuration drifted from `pyproject.toml`."""
    root = path.resolve()
    try:
        config = load_config(root)
        issues = check_vscode(root, config)
    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        payload: dict[str, object] = {"ok": not issues, "issues": issues}
        typer.echo(format_json(payload).rstrip("\n"))
    elif issues:
        for issue in issues:
            err_console.print(f"[red]DRIFT[/red] {issue}")
        err_console.print("Run `hypragent vscode sync` to restore editor parity.")
    else:
        console.print("[green]VS Code workspace configuration is in sync.[/green]")

    if issues:
        raise typer.Exit(code=1)
