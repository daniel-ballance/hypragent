"""Lazy-loading Typer + Rich command-line interface for `hypragent`."""

from __future__ import annotations

import typer

from hypragent import __version__
from hypragent.cli.checks_cmd import register_slice2_commands
from hypragent.cli.commits_cmd import commits_app
from hypragent.cli.common import console
from hypragent.cli.hooks_cmd import hooks_app
from hypragent.cli.init_cmd import register_init_command
from hypragent.cli.live_skills_cmd import register_live_and_skills_commands
from hypragent.cli.perf_cmd import register_perf_and_tests_commands
from hypragent.cli.verify_cmd import register_verify_command
from hypragent.cli.vscode_cmd import vscode_app

app = typer.Typer(
    name="hypragent",
    help=(
        "Cozy, strict, deterministic guardrails and bootstrapping for agentic"
        " development."
    ),
    add_completion=False,
    no_args_is_help=True,
)
app.add_typer(vscode_app, name="vscode")
app.add_typer(commits_app, name="commits")
app.add_typer(hooks_app, name="hooks")


@app.command()
def version() -> None:
    """Print the installed `hypragent` version."""
    console.print(f"hypragent {__version__}")


register_init_command(app)
register_slice2_commands(app)
register_perf_and_tests_commands(app)
register_verify_command(app)
register_live_and_skills_commands(app)

__all__ = ["app"]
