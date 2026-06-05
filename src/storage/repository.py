from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import (
    ChangeHistory, ChangeType, IngestionMode, IngestionRun,
    Legislation, LegislationSection, LegislationVersion, RunStatus,
)

log = logging.getLogger(__name__)


async def upsert_legislation(session: AsyncSession, data: dict[str, Any]) -> tuple[Legislation, bool]:
    identifier = data["identifier"]
    result     = await session.execute(select(Legislation).where(Legislation.identifier == identifier))
    leg        = result.scalar_one_or_none()
    is_new     = leg is None

    if is_new:
        leg = Legislation(identifier=identifier)
        session.add(leg)

    leg.legislation_type  = data.get("legislation_type", "")
    leg.year              = data.get("year")
    leg.number            = data.get("number")
    leg.title             = data.get("title", "Untitled")
    leg.status            = data.get("status")
    leg.description       = data.get("description")
    leg.subject           = data.get("subject")
    leg.enacted_date      = data.get("enacted_date")
    leg.last_updated      = data.get("last_updated")
    leg.in_force_from     = data.get("in_force_from")
    leg.section_count     = data.get("section_count", 0)
    leg.has_schedules     = data.get("has_schedules", False)
    leg.versions_available = data.get("versions_available", 1)
    leg.document_url      = data.get("document_url")
    leg.data_xml_url      = data.get("data_xml_url")
    leg.available_formats = data.get("available_formats", [])
    leg.content_hash      = data.get("content_hash")

    # I flush first so the row exists before I update the search vector
    await session.flush()
    await _update_search_vector(session, leg)
    return leg, is_new


async def _update_search_vector(session: AsyncSession, leg: Legislation) -> None:
    try:
        await session.execute(
            text("""
                UPDATE legislation
                SET search_vector =
                    setweight(to_tsvector('english', coalesce(:title, '')), 'A') ||
                    setweight(to_tsvector('english', coalesce(:desc, '')),  'B') ||
                    setweight(to_tsvector('english', coalesce(:subj, '')),  'C')
                WHERE id = :id
            """),
            {"title": leg.title, "desc": leg.description or "", "subj": leg.subject or "", "id": leg.id},
        )
    except Exception as exc:
        log.warning("search_vector update failed for %s: %s", leg.identifier, exc)


async def replace_sections(session: AsyncSession, legislation_id: int, sections: list[dict[str, Any]]) -> None:
    existing = await session.execute(
        select(LegislationSection).where(LegislationSection.legislation_id == legislation_id)
    )
    for row in existing.scalars():
        await session.delete(row)

    for sec in sections:
        session.add(LegislationSection(
            legislation_id=legislation_id,
            section_ref=    sec.get("section_ref"),
            section_number= sec.get("section_number"),
            section_title=  sec.get("section_title"),
            section_type=   sec.get("section_type"),
            content=        sec.get("content"),
            order_index=    sec.get("order_index", 0),
        ))

    await session.flush()


async def create_version_snapshot(
    session: AsyncSession,
    legislation_id: int,
    content_hash: str,
    raw_xml: str,
    metadata_snapshot: dict[str, Any],
) -> LegislationVersion:
    version = LegislationVersion(
        legislation_id=    legislation_id,
        content_hash=      content_hash,
        raw_xml=           raw_xml,
        metadata_snapshot= metadata_snapshot,
    )
    session.add(version)
    await session.flush()
    return version


async def record_change(
    session: AsyncSession,
    legislation_id: int,
    change_type: ChangeType,
    description: str,
    old_hash: str | None,
    new_hash: str | None,
    diff_data: dict[str, Any] | None = None,
) -> ChangeHistory:
    ch = ChangeHistory(
        legislation_id=legislation_id,
        change_date=   datetime.now(timezone.utc),
        change_type=   change_type.value,
        description=   description,
        old_hash=      old_hash,
        new_hash=      new_hash,
        diff_data=     diff_data or {},
    )
    session.add(ch)
    await session.flush()
    return ch


async def start_ingestion_run(
    session: AsyncSession,
    mode: IngestionMode,
    legislation_types: list[str],
) -> IngestionRun:
    run = IngestionRun(mode=mode.value, legislation_types=legislation_types, status=RunStatus.running.value)
    session.add(run)
    await session.flush()
    return run


async def finish_ingestion_run(
    session: AsyncSession,
    run: IngestionRun,
    status: RunStatus,
    counts: dict[str, int],
    error_details: list | None = None,
) -> None:
    run.completed_at         = datetime.now(timezone.utc)
    run.status               = status.value
    run.documents_processed  = counts.get("processed", 0)
    run.updates_detected     = counts.get("updated", 0)
    run.unchanged            = counts.get("unchanged", 0)
    run.errors               = counts.get("errors", 0)
    run.error_details        = error_details or []
    await session.flush()


async def get_legislation_by_id(session: AsyncSession, leg_id: int) -> Legislation | None:
    result = await session.execute(
        select(Legislation).where(Legislation.id == leg_id)
    )
    return result.scalar_one_or_none()


async def get_legislation_by_identifier(session: AsyncSession, identifier: str) -> Legislation | None:
    result = await session.execute(
        select(Legislation).where(Legislation.identifier == identifier)
    )
    return result.scalar_one_or_none()


async def list_legislation(
    session: AsyncSession,
    leg_type: str | None = None,
    year: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Legislation], int]:
    q = select(Legislation)
    if leg_type:
        q = q.where(Legislation.legislation_type == leg_type)
    if year:
        q = q.where(Legislation.year == year)

    total_result = await session.execute(select(func.count()).select_from(q.subquery()))
    total        = total_result.scalar_one()

    rows = await session.execute(q.order_by(Legislation.last_updated.desc()).limit(limit).offset(offset))
    return list(rows.scalars()), total
