"""`hypragent commits` command group."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.markup import escape

from hypragent.cli.common import (
    console,
    err_console,
    fail,
    require_existing_dir,
)

if TYPE_CHECKING:
    from hypragent.commits import CleanupMode, CommitCheckResult
    from hypragent.git_commits import RangeCheckResult

commits_app = typer.Typer(
    help="Validate Conventional Commits 1.0.0 messages, ranges, and revert hooks.",
    add_completion=False,
    no_args_is_help=True,
)


def _print_single_commit_result(
    result: CommitCheckResult,
    *,
    hook: bool,
    as_json: bool,
) -> None:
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


def _print_range_commit_result(
    range_result: RangeCheckResult,
    *,
    as_json: bool,
) -> None:
    if as_json:
        typer.echo(range_result.model_dump_json(indent=2))
    elif range_result.ok:
        console.print(
            f"[green]OK[/green] {range_result.checked} commit(s) checked in "
            f"{escape(range_result.rev_range)}."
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
) -> CleanupMode:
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
    from hypragent.commits import validate_commit_message
    from hypragent.config import load_config
    from hypragent.git_commits import (
        check_git_range,
        is_git_merge_in_progress,
        resolve_git_comment_prefix,
    )

    root = require_existing_dir(path, as_json=as_json)
    modes = sum(
        [
            file is not None,
            message is not None,
            check_range or rev_range is not None or base is not None,
        ]
    )
    if modes > 1:
        fail(
            "Choose only one of `--file`, `--message`, or `--range`.",
            as_json=as_json,
        )
    if hook and file is None:
        fail("`--hook` requires `--file <path>`.", as_json=as_json)
    if rev_range is not None and base is not None:
        fail("Cannot combine `--rev-range` with `--base`.", as_json=as_json)

    try:
        config = load_config(root)
        if file is not None or message is not None:
            raw = (
                file.read_text(encoding="utf-8")
                if file is not None
                else (message or "")
            )
            cleanup_mode = _resolve_check_cleanup_mode(
                root, hook=hook, strip_comments=strip_comments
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
        fail(str(exc), as_json=as_json)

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
    from hypragent.config import load_config
    from hypragent.git_commits import prepare_commit_msg_file

    _ = sha
    root = require_existing_dir(path, as_json=False)
    try:
        config = load_config(root)
        prepare_commit_msg_file(msg_file, root, config.commits, source=source)
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=False)
