"""Command-line interface entrypoint."""

import typer
from rich.console import Console

from relay import __version__

app = typer.Typer(
    name="relay",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()


@app.callback()
def main() -> None:
    """Root CLI callback."""


@app.command()
def version() -> None:
    """Print the installed package version."""
    console.print(f"relay {__version__}")
