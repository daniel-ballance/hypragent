"""`hypragent verify` Stage 2 formal verification command handler."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from hypragent.cli.common import (
    console,
    emit_check_report,
    emit_json,
    fail,
    require_existing_dir,
)


def verify_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    target: Annotated[
        str | None,
        typer.Option("--target", help="Run only one named target or spec path."),
    ] = None,
    drift_only: Annotated[
        bool,
        typer.Option(
            "--drift-only",
            help="Check model-to-source sync drift without running checker commands.",
        ),
    ] = False,
    check_bite: Annotated[
        bool,
        typer.Option(
            "--check-bite",
            help="Mutate a covered file in an isolated copy to prove checks bite.",
        ),
    ] = False,
    mark_synced: Annotated[
        bool,
        typer.Option(
            "--mark-synced",
            help="Stamp `Synced-To: <HEAD>` after running configured checkers.",
        ),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON output.")
    ] = False,
) -> None:
    """Check Stage 2 model-to-source sync drift and run configured formal checkers."""
    from hypragent.config import load_config
    from hypragent.verify import check_verify, mark_verify_synced

    root = require_existing_dir(path, as_json=as_json)
    try:
        config = load_config(root)
        if mark_synced and (check_bite or drift_only):
            raise ValueError("Run --mark-synced separately from drift or bite checks.")
        if mark_synced:
            updated = mark_verify_synced(root, config, target_filter=target)
            if as_json:
                emit_json({"ok": True, "synced_specs": updated})
            else:
                for spec in updated:
                    console.print(f"[green]SYNCED[/green] {escape(spec)}")
            return
        report = check_verify(
            root,
            config,
            target_filter=target,
            drift_only=drift_only,
            check_bite=check_bite,
        )
    except (ValueError, OSError) as exc:
        fail(str(exc), as_json=as_json)

    emit_check_report(report, as_json=as_json)


def register_verify_command(app: typer.Typer) -> None:
    """Attach the `verify` command to the root Typer app."""
    app.command("verify")(verify_cmd)
