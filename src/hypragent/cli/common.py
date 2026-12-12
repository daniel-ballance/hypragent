"""Shared CLI console, error escaping, and JSON output helpers (no heavy imports)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import typer
from rich.console import Console
from rich.markup import escape

if TYPE_CHECKING:
    from hypragent.diagnostics import CheckReport

console = Console(soft_wrap=True)
err_console = Console(stderr=True, soft_wrap=True)


def emit_json(payload: dict[str, object]) -> None:
    """Print deterministic UTF-8 JSON to stdout."""
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))


def fail(message: str, *, as_json: bool = False, code: int = 2) -> NoReturn:
    """Emit an escaped error message (or JSON error envelope) and exit."""
    if as_json:
        emit_json({"ok": False, "error": message})
    else:
        err_console.print(f"[red]Error:[/red] {escape(message)}")
    raise typer.Exit(code=code)


def require_existing_dir(path: Path, *, as_json: bool) -> Path:
    """Validate that `path` exists and is a directory, failing with exit 2 otherwise."""
    resolved = path.resolve()
    if not resolved.exists():
        fail(f"Target directory does not exist: {path}", as_json=as_json)
    if not resolved.is_dir():
        fail(f"Target path is not a directory: {path}", as_json=as_json)
    return resolved


def emit_check_report(report: CheckReport, *, as_json: bool) -> None:
    """Render a `CheckReport` in human or JSON format and exit non-zero on fail."""
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
    elif report.skipped:
        console.print(f"[yellow]SKIP[/yellow] {escape(report.summary or report.check)}")
    elif report.ok:
        summary = (
            f" ({report.summary})"
            if report.summary is not None and report.summary != ""
            else ""
        )
        console.print(
            f"[green]OK[/green] {escape(report.check)} check passed{escape(summary)}."
        )
    else:
        if report.summary is not None:
            err_console.print(escape(report.summary))
        for diag in report.diagnostics:
            loc = ""
            if diag.path is not None:
                loc = (
                    f"{diag.path}:{diag.line} "
                    if diag.line is not None
                    else f"{diag.path} "
                )
            rule_tag = escape(f"[{diag.rule}]")
            label = "WARN" if diag.severity == "warning" else "FAIL"
            color = "yellow" if diag.severity == "warning" else "red"
            err_console.print(
                f"[{color}]{label}[/{color}] {rule_tag} "
                f"{escape(loc)}{escape(diag.message)}"
            )
            if diag.hint is not None and diag.hint != "":
                err_console.print(f"  hint: {escape(diag.hint)}")
    if not report.ok:
        raise typer.Exit(code=1)
