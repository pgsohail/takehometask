from __future__ import annotations

import asyncio
import logging
from typing import Any

import anyio
import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.config import get_settings
from src.database.models import ChangeType, IngestionMode, RunStatus
from src.database.session import get_session, init_db
from src.ingestion.client import close_client
from src.ingestion.fetcher import iter_full_legislation, iter_incremental_legislation
from src.query.engine import fulltext_search, get_ai_context, get_system_status
from src.storage.repository import (
    create_version_snapshot, finish_ingestion_run, replace_sections,
    record_change, start_ingestion_run, upsert_legislation,
)
from src.tracking.change_tracker import classify_change, diff_metadata, legislation_to_dict

log      = logging.getLogger(__name__)
console  = Console()
settings = get_settings()


@click.group()
def cli() -> None:
    pass


@cli.command()
@click.option("--mode", type=click.Choice(["full", "incremental"]), default="full", show_default=True)
@click.option("--types", default=None, help="Comma-separated legislation types")
def ingest(mode: str, types: str | None) -> None:
    leg_types = [t.strip() for t in types.split(",")] if types else settings.LEGISLATION_TYPES
    anyio.run(_run_ingestion, mode, leg_types)


async def _run_ingestion(mode: str, leg_types: list[str]) -> None:
    console.print(Panel(f"[bold cyan]Ingestion[/] — mode=[yellow]{mode}[/] types={leg_types}"))
    mode_enum = IngestionMode.full if mode == "full" else IngestionMode.incremental

    counts = {"processed": 0, "updated": 0, "unchanged": 0, "errors": 0}
    errors: list[dict] = []

    try:
        async with get_session() as session:
            run = await start_ingestion_run(session, mode_enum, leg_types)
            run_id = run.id

        for leg_type in leg_types:
            iterator = iter_full_legislation if mode == "full" else iter_incremental_legislation
            async for data in iterator(leg_type):
                try:
                    async with get_session() as session:
                        leg, is_new = await upsert_legislation(session, data)

                        if is_new:
                            await replace_sections(session, leg.id, data.get("sections", []))
                            await create_version_snapshot(
                                session, leg.id,
                                data.get("content_hash", ""),
                                data.get("raw_xml", ""),
                                {"title": leg.title, "status": leg.status},
                            )
                            counts["updated"] += 1
                        elif data.get("content_hash") and data["content_hash"] != leg.content_hash:
                            old_meta = legislation_to_dict(leg)
                            new_meta = {k: data.get(k) for k in old_meta}
                            diff     = diff_metadata(old_meta, new_meta)
                            ch_type  = classify_change(data.get("description"))

                            await replace_sections(session, leg.id, data.get("sections", []))
                            await create_version_snapshot(
                                session, leg.id,
                                data.get("content_hash", ""),
                                data.get("raw_xml", ""),
                                new_meta,
                            )
                            await record_change(
                                session, leg.id, ch_type,
                                f"Content changed: {data.get('description', 'no description')}",
                                leg.content_hash, data.get("content_hash"), diff,
                            )
                            counts["updated"] += 1
                        else:
                            counts["unchanged"] += 1

                        counts["processed"] += 1

                    console.print(f"  [green]✓[/] {data.get('identifier', '?')} — {'new' if is_new else 'updated'}")

                except Exception as exc:
                    counts["errors"] += 1
                    identifier = data.get("identifier", "?")
                    errors.append({"identifier": identifier, "error": str(exc)})
                    log.warning("Error processing %s: %s", identifier, exc)

        async with get_session() as session:
            result = await session.execute(
                __import__("sqlalchemy").select(
                    __import__("src.database.models", fromlist=["IngestionRun"]).IngestionRun
                ).where(
                    __import__("src.database.models", fromlist=["IngestionRun"]).IngestionRun.id == run_id
                )
            )
            run = result.scalar_one()
            await finish_ingestion_run(session, run, RunStatus.complete, counts, errors)

    finally:
        await close_client()

    # I print a summary panel so the operator can see results at a glance
    console.print(Panel(
        f"[bold green]Done[/]\n"
        f"Processed: {counts['processed']}  Updated: {counts['updated']}  "
        f"Unchanged: {counts['unchanged']}  Errors: {counts['errors']}"
    ))


@cli.command()
@click.argument("query_text")
@click.option("--type", "leg_type", default=None)
@click.option("--limit", default=10, show_default=True)
@click.option("--format", "fmt", type=click.Choice(["table", "json", "context"]), default="table", show_default=True)
def query(query_text: str, leg_type: str | None, limit: int, fmt: str) -> None:
    anyio.run(_run_query, query_text, leg_type, limit, fmt)


async def _run_query(query_text: str, leg_type: str | None, limit: int, fmt: str) -> None:
    async with get_session() as session:
        if fmt == "context":
            ctx = await get_ai_context(session, query_text, max_sections=limit)
            import json
            console.print_json(json.dumps(ctx, indent=2))
            return

        results = await fulltext_search(session, query_text, limit=limit, leg_type=leg_type)

        if fmt == "json":
            import json
            console.print_json(json.dumps(results, indent=2))
            return

        table = Table(title=f'Search: "{query_text}"', show_lines=True)
        table.add_column("Identifier", style="cyan",   no_wrap=True)
        table.add_column("Title",      style="white",  max_width=60)
        table.add_column("Type",       style="yellow", no_wrap=True)
        table.add_column("Year",       style="green",  no_wrap=True)
        table.add_column("Score",      style="magenta", no_wrap=True)

        for r in results:
            table.add_row(
                r.get("identifier", ""),
                r.get("title", "")[:58],
                r.get("legislation_type", ""),
                str(r.get("year", "")),
                str(r.get("relevance_score", "")),
            )

        console.print(table)


@cli.command()
def status() -> None:
    anyio.run(_run_status)


async def _run_status() -> None:
    async with get_session() as session:
        stat = await get_system_status(session)

    table = Table(title="System Status", show_header=False)
    table.add_column("Metric", style="cyan")
    table.add_column("Value",  style="green")
    table.add_row("Total legislation",  str(stat["total_legislation"]))
    table.add_row("Total sections",     str(stat["total_sections"]))
    table.add_row("Total changes",      str(stat["total_changes"]))
    table.add_row("Ingestion runs",     str(stat["total_ingestion_runs"]))

    if stat.get("last_run"):
        r = stat["last_run"]
        table.add_row("Last run status",     r["status"])
        table.add_row("Last run processed",  str(r["documents_processed"]))

    console.print(table)

    if stat.get("by_type"):
        bt = Table(title="By Type")
        bt.add_column("Type",  style="yellow")
        bt.add_column("Count", style="green", justify="right")
        for row in stat["by_type"]:
            bt.add_row(row["type"], str(row["count"]))
        console.print(bt)


@cli.command(name="init-db")
def init_db_cmd() -> None:
    anyio.run(init_db)
    console.print("[green]Database initialised.[/]")
