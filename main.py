from __future__ import annotations

import logging
import sys

import click

from src.config import get_settings

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    stream=sys.stdout,
)


@click.group()
def main() -> None:
    pass


@main.command()
@click.option("--host", default=settings.API_HOST, show_default=True)
@click.option("--port", default=settings.API_PORT, show_default=True)
@click.option("--reload", is_flag=True)
def serve(host: str, port: int, reload: bool) -> None:
    import uvicorn
    from src.api.main import create_app

    # I create the app here so uvicorn gets a fresh instance on each call
    app = create_app()
    uvicorn.run(app, host=host, port=port, reload=reload, log_level=settings.LOG_LEVEL.lower())


from src.cli.commands import (  # noqa: E402
    ingest, init_db_cmd, query, status,
)

main.add_command(ingest)
main.add_command(query)
main.add_command(status)
main.add_command(init_db_cmd, name="init-db")
main.add_command(serve)

if __name__ == "__main__":
    main()
