"""Command-line entry point. Commands are filled in during Phase 8."""

from __future__ import annotations

import typer

from openloop import __version__

app = typer.Typer(
    help="An agent that closes your open loops.",
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)
