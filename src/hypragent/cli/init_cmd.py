"""`hypragent init` command handler."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.markup import escape
from rich.table import Table

from hypragent.cli.common import console, err_console, fail

if TYPE_CHECKING:
    from hypragent.config import Stack


class PrimaryStackChoice(StrEnum):
    """CLI choices for `--stack`."""

    AUTO = "auto"
    PYTHON = "python"
    TYPESCRIPT = "typescript"


class ProfileChoice(StrEnum):
    """CLI choices for `--profile`."""

    LIB = "lib"
    CLI = "cli"
    API = "api"


class StackChoice(StrEnum):
    """CLI choices for repeatable `--with` companion stack options."""

    RUST_PYO3 = "rust-pyo3"
    TYPESCRIPT = "typescript"
    TYPESCRIPT_WEB = "typescript-web"


class WebFrameworkChoice(StrEnum):
    """CLI choices for `--web-framework`."""

    REACT = "react"
    SVELTE = "svelte"


def _resolve_cli_stacks(
    stack: PrimaryStackChoice,
    with_stack: list[StackChoice] | None,
    *,
    as_json: bool,
) -> list[Stack]:
    if stack == PrimaryStackChoice.TYPESCRIPT:
        if with_stack is not None and len(with_stack) > 0:
            fail(
                "`--with` is only supported when Python is the primary stack.",
                as_json=as_json,
            )
        return ["typescript"]
    stacks: list[Stack] = ["python"]
    for extra in with_stack or []:
        if extra.value not in stacks:
            stacks.append(extra.value)
    return stacks


def _render_init_output(result: object, *, dry_run: bool, as_json: bool) -> None:
    from hypragent.init import InitResult

    if not isinstance(result, InitResult):
        raise TypeError("Expected InitResult.")

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        if not result.ok:
            raise typer.Exit(code=1)
        return

    table = Table(
        title=f"hypragent init ({result.mode}): {escape(result.project_name)}"
    )
    table.add_column("File", style="cyan")
    table.add_column("Status", style="green")
    for action in result.actions:
        table.add_row(escape(action.path), escape(action.kind))
    console.print(table)

    if dry_run:
        for action in result.actions:
            if action.diff is not None and action.diff != "":
                console.print(f"\n[cyan]Diff preview ({escape(action.path)}):[/cyan]")
                console.print(escape(action.diff))

    for note in result.notes:
        console.print(f"[yellow]Note:[/yellow] {escape(note)}")

    if result.verified:
        steps_display = escape(" -> ".join(result.verify_steps))
        console.print(f"[green]Verified:[/green] {steps_display}")
    elif not result.ok:
        if result.verify_steps:
            console.print(
                f"[green]Passed before failure:[/green] "
                f"{escape(' -> '.join(result.verify_steps))}"
            )
        err_console.print(
            f"[red]Verification failed:[/red] {escape(result.verify_error or '')}"
        )
        raise typer.Exit(code=1)
    elif dry_run:
        console.print("[yellow]Dry run:[/yellow] no files were modified.")


def init_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    name: Annotated[
        str | None, typer.Option("--name", help="Explicit project package name.")
    ] = None,
    stack: Annotated[
        PrimaryStackChoice,
        typer.Option("--stack", help="Primary stack: auto, python, or typescript."),
    ] = PrimaryStackChoice.AUTO,
    profile: Annotated[
        ProfileChoice,
        typer.Option("--profile", help="Starter profile: lib, cli, or api."),
    ] = ProfileChoice.LIB,
    with_stack: Annotated[
        list[StackChoice] | None,
        typer.Option(
            "--with",
            help="Companion stack (repeatable): rust-pyo3, typescript, typescript-web.",
        ),
    ] = None,
    web_framework: Annotated[
        WebFrameworkChoice | None,
        typer.Option("--web-framework", help="Optional TS UI: react or svelte."),
    ] = None,
    web_dir: Annotated[
        str | None,
        typer.Option("--web-dir", help="Companion TS subdirectory (default: web)."),
    ] = None,
    python: Annotated[
        str | None, typer.Option("--python", help="Python version passed to `uv init`.")
    ] = None,
    index_url: Annotated[
        str | None,
        typer.Option(
            "--index-url",
            help="Custom package index URL written to uv's tool.uv.index table.",
        ),
    ] = None,
    index_name: Annotated[
        str,
        typer.Option(
            "--index-name",
            help="Name for the custom uv tool.uv.index entry.",
        ),
    ] = "custom",
    with_db: Annotated[
        bool, typer.Option("--with-db", help="Include SQLModel in dependencies.")
    ] = False,
    ci: Annotated[
        bool | None,
        typer.Option("--ci/--no-ci", help="Seed `.github/workflows/ci.yml`."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify/--no-verify", help="Run sync and Stage 1 checks after init."
        ),
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Bootstrap a new Python or TypeScript project, or adopt an existing repo."""
    from hypragent.config import PackageIndexConfig
    from hypragent.init import InitOptions, init_project

    stacks = _resolve_cli_stacks(stack, with_stack, as_json=as_json)
    index_cfg = (
        PackageIndexConfig(name=index_name, url=index_url)
        if index_url is not None and index_url != ""
        else None
    )
    try:
        result = init_project(
            InitOptions(
                target_dir=path,
                name=name,
                primary_stack=stack.value,
                profile=profile.value,
                stacks=stacks,
                web_framework=(
                    web_framework.value if web_framework is not None else None
                ),
                web_dir=web_dir,
                python_version=python,
                index=index_cfg,
                with_ci=ci,
                with_db=with_db,
                dry_run=dry_run,
                verify=verify,
            )
        )
    except (RuntimeError, ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    _render_init_output(result, dry_run=dry_run, as_json=as_json)


def register_init_command(app: typer.Typer) -> None:
    """Attach the `init` command to the root Typer app."""
    app.command("init")(init_cmd)
