import asyncio
import logging
from pathlib import Path
from typing import Annotated

import typer

from recorder.config import load_config
from recorder.monitor import run
from recorder.recording import instance_lock

app = typer.Typer(add_completion=False)


@app.command()
def main(
    config_path: Annotated[Path, typer.Option("--config", help="Path to the TOML configuration")],
    check: Annotated[bool, typer.Option("--check", help="Validate configuration without recording")] = False,
) -> None:
    """Small Twitch video/chat monitor."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load_config(config_path)
        if check:
            typer.echo(f"Configuration valid: {len(config.channels)} channel(s)")
            typer.echo(f"Data directory: {config.root}")
            return
        with instance_lock(config.root):
            asyncio.run(run(config))
    except (OSError, ValueError, RuntimeError) as error:
        typer.echo(f"recorder: {error}", err=True)
        raise typer.Exit(1) from None
