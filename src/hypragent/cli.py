"""Typer + Rich command-line interface for `hypragent`."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from hypragent import __version__
from hypragent.config import PackageIndexConfig, Stack, load_config
from hypragent.fs import format_json
from hypragent.hooks import check_hooks, sync_hooks
from hypragent.vscode import check_vscode, sync_vscode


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
    help=(
        "Keep `.vscode/` workspace config in strict parity with `pyproject.toml` "
        "or `package.json`."
    ),
    add_completion=False,
    no_args_is_help=True,
)
commits_app = typer.Typer(
    help="Validate Conventional Commits 1.0.0 messages, ranges, and revert hooks.",
    add_completion=False,
    no_args_is_help=True,
)
hooks_app = typer.Typer(
    help="Keep `.githooks/` wrappers in strict parity with `hypragent`.",
    add_completion=False,
    no_args_is_help=True,
)
app.add_typer(vscode_app, name="vscode")
app.add_typer(commits_app, name="commits")
app.add_typer(hooks_app, name="hooks")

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
        str | None, typer.Option("--name", help="Explicit project package name.")
    ] = None,
    stack: Annotated[
        PrimaryStackChoice,
        typer.Option(
            "--stack",
            help="Primary stack: auto (detect), python, or typescript.",
        ),
    ] = PrimaryStackChoice.AUTO,
    profile: Annotated[
        ProfileChoice,
        typer.Option("--profile", help="Starter profile: lib, cli, or api."),
    ] = ProfileChoice.LIB,
    with_stack: Annotated[
        list[StackChoice] | None,
        typer.Option(
            "--with",
            help=(
                "Additional companion stack layer (repeatable): "
                "rust-pyo3, typescript, typescript-web."
            ),
        ),
    ] = None,
    web_framework: Annotated[
        WebFrameworkChoice | None,
        typer.Option(
            "--web-framework",
            help="Optional UI framework for TypeScript: react or svelte.",
        ),
    ] = None,
    python: Annotated[
        str | None, typer.Option("--python", help="Python version passed to `uv init`.")
    ] = None,
    index_url: Annotated[
        str | None,
        typer.Option(
            "--index-url",
            help="Custom package index URL written to `[[tool.uv.index]]`.",
        ),
    ] = None,
    index_name: Annotated[
        str,
        typer.Option(
            "--index-name",
            help="Name for the custom `[[tool.uv.index]]` entry.",
        ),
    ] = "custom",
    with_db: Annotated[
        bool,
        typer.Option("--with-db", help="Include SQLModel in project dependencies."),
    ] = False,
    ci: Annotated[
        bool | None,
        typer.Option(
            "--ci/--no-ci",
            help=(
                "Seed `.github/workflows/ci.yml` "
                "(auto: only with a github.com remote and public packages)."
            ),
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without modifying disk.")
    ] = False,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify/--no-verify",
            help="Run dependency sync and Stage 1 checks after init.",
        ),
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Bootstrap a new Python or TypeScript project, or adopt an existing repo."""
    from hypragent.init_project import InitOptions, init_project

    stacks: list[Stack]
    if stack == PrimaryStackChoice.TYPESCRIPT:
        if with_stack is not None and len(with_stack) > 0:
            err_console.print(
                "[red]Error:[/red] `--with` is only supported when Python is the "
                "primary stack."
            )
            raise typer.Exit(code=2)
        stacks = ["typescript"]
    else:
        stacks = ["python"]
        for extra in with_stack or []:
            if extra.value not in stacks:
                stacks.append(extra.value)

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
                python_version=python,
                index=index_cfg,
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

    for note in result.notes:
        console.print(f"[yellow]Note:[/yellow] {escape(note)}")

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
    """Exit non-zero if `.vscode/` drifted from `pyproject.toml` or `package.json`."""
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
            err_console.print(f"[red]DRIFT[/red] {escape(issue)}")
        err_console.print("Run `hypragent vscode sync` to restore editor parity.")
    else:
        console.print("[green]VS Code workspace configuration is in sync.[/green]")

    if issues:
        raise typer.Exit(code=1)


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
            help="Configure `git config --local core.hooksPath .githooks`.",
        ),
    ] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Write thin `.githooks/` wrappers and optionally activate `core.hooksPath`."""
    root = path.resolve()
    try:
        config = load_config(root)
        sync_result = sync_hooks(root, config, dry_run=dry_run, activate=activate)
    except (RuntimeError, ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        payload: dict[str, object] = {
            "project_root": str(root),
            "dry_run": dry_run,
            "files": [
                {"path": p.path, "status": p.status, "drift": p.drift_reasons}
                for p in sync_result.plans
            ],
            "activation": sync_result.activation.model_dump(),
        }
        typer.echo(format_json(payload).rstrip("\n"))
        return

    for plan in sync_result.plans:
        label = (
            f"would_{plan.status}"
            if dry_run and plan.status != "unchanged"
            else plan.status
        )
        console.print(f"[cyan]{plan.path}[/cyan]: {label}")
    if sync_result.activation.message is not None:
        console.print(f"[yellow]Git:[/yellow] {escape(sync_result.activation.message)}")


@hooks_app.command("check")
def hooks_check(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Exit non-zero if `.githooks/` drifted from `hypragent`."""
    root = path.resolve()
    try:
        config = load_config(root)
        issues = check_hooks(root, config)
    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        payload: dict[str, object] = {"ok": not issues, "issues": issues}
        typer.echo(format_json(payload).rstrip("\n"))
    elif issues:
        for issue in issues:
            err_console.print(f"[red]DRIFT[/red] {escape(issue)}")
        err_console.print("Run `hypragent hooks sync` to restore managed git hooks.")
    else:
        console.print("[green]Managed git hooks are in sync.[/green]")

    if issues:
        raise typer.Exit(code=1)


def _print_single_commit_result(
    result: object,
    *,
    hook: bool,
    as_json: bool,
) -> None:
    from hypragent.commits import CommitCheckResult

    assert isinstance(result, CommitCheckResult)
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    elif result.ok:
        if not hook:
            console.print(f"[green]OK[/green] {escape(result.subject)}")
    else:
        subject_label = result.subject or "<empty message>"
        err_console.print(f"[red]INVALID[/red] {escape(subject_label)}")
        for violation in result.violations:
            rule_tag = escape(f"[{violation.rule}]")
            err_console.print(f"  {rule_tag} {escape(violation.message)}")
    if not result.ok:
        raise typer.Exit(code=1)


def _print_range_commit_result(range_result: object, *, as_json: bool) -> None:
    from hypragent.git_commits import RangeCheckResult

    assert isinstance(range_result, RangeCheckResult)
    if as_json:
        typer.echo(range_result.model_dump_json(indent=2))
    elif range_result.ok:
        console.print(
            f"[green]OK[/green] {range_result.checked} commit(s) checked in "
            f"{range_result.rev_range}."
        )
    else:
        for item in range_result.commits:
            if item.result.ok:
                continue
            err_console.print(
                f"[red]INVALID[/red] {item.sha[:10]} {escape(item.result.subject)}"
            )
            for violation in item.result.violations:
                rule_tag = escape(f"[{violation.rule}]")
                err_console.print(f"  {rule_tag} {escape(violation.message)}")
    if not range_result.ok:
        raise typer.Exit(code=1)


def _resolve_check_cleanup_mode(
    root: Path,
    *,
    hook: bool,
    strip_comments: bool | None,
) -> str:
    from hypragent.git_commits import resolve_git_cleanup_mode

    if strip_comments is True:
        return "strip"
    if strip_comments is False:
        return "whitespace"
    if hook:
        return resolve_git_cleanup_mode(root)
    return "whitespace"


@commits_app.command("check")
def commits_check(
    path: Annotated[Path, typer.Argument(help="Target repository directory.")] = Path(
        "."
    ),
    file: Annotated[
        Path | None, typer.Option("--file", help="Commit message file to validate.")
    ] = None,
    message: Annotated[
        str | None,
        typer.Option(
            "--message", help="Single commit message or PR title to validate."
        ),
    ] = None,
    check_range: Annotated[
        bool,
        typer.Option(
            "--range",
            help="Validate non-merge commits since merge-base with target branch.",
        ),
    ] = False,
    base: Annotated[
        str | None,
        typer.Option("--base", help="Target branch/ref for `--range` merge-base."),
    ] = None,
    rev_range: Annotated[
        str | None,
        typer.Option("--rev-range", help="Explicit git revision range (e.g. A..B)."),
    ] = None,
    hook: Annotated[
        bool,
        typer.Option(
            "--hook",
            help="Run in git `commit-msg` hook mode (respects MERGE_HEAD & comments).",
        ),
    ] = False,
    strip_comments: Annotated[
        bool | None,
        typer.Option(
            "--strip-comments/--no-strip-comments",
            help="Override comment/scissors stripping for `--file` or `--message`.",
        ),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Validate commit messages, PR titles, or git commit ranges."""
    from typing import cast

    from hypragent.commits import CleanupMode, validate_commit_message
    from hypragent.git_commits import (
        check_git_range,
        is_git_merge_in_progress,
        resolve_git_comment_prefix,
    )

    root = path.resolve()
    modes = sum(
        [
            file is not None,
            message is not None,
            check_range or rev_range is not None or base is not None,
        ]
    )
    if modes > 1:
        err_console.print(
            "[red]Error:[/red] Choose only one of `--file`, `--message`, or `--range`."
        )
        raise typer.Exit(code=2)

    try:
        config = load_config(root)
        if file is not None or message is not None:
            raw = (
                file.read_text(encoding="utf-8")
                if file is not None
                else (message or "")
            )
            cleanup_mode = cast(
                CleanupMode,
                _resolve_check_cleanup_mode(
                    root, hook=hook, strip_comments=strip_comments
                ),
            )
            result = validate_commit_message(
                raw,
                config.commits,
                is_hook=hook,
                is_merge=is_git_merge_in_progress(root) if hook else False,
                comment_prefix=resolve_git_comment_prefix(root) if hook else "#",
                cleanup_mode=cleanup_mode,
            )
            _print_single_commit_result(result, hook=hook, as_json=as_json)
            return

        range_result = check_git_range(
            root, config.commits, base=base, rev_range=rev_range
        )
    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    _print_range_commit_result(range_result, as_json=as_json)


@commits_app.command("prepare")
def commits_prepare(
    msg_file: Annotated[Path, typer.Argument(help="Commit message file path.")],
    source: Annotated[str, typer.Argument(help="Optional git commit source.")] = "",
    sha: Annotated[str, typer.Argument(help="Optional git commit SHA.")] = "",
    path: Annotated[Path, typer.Option("--path", help="Repository directory.")] = Path(
        "."
    ),
) -> None:
    """`prepare-commit-msg` hook handler (rewrites default `git revert` messages)."""
    from hypragent.git_commits import prepare_commit_msg_file

    _ = (source, sha)
    root = path.resolve()
    try:
        config = load_config(root)
        prepare_commit_msg_file(msg_file, root, config.commits)
    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=2) from exc
