from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import ChangeHistory, IngestionRun, Legislation, LegislationSection

log = logging.getLogger(__name__)


async def fulltext_search(
    session: AsyncSession,
    query: str,
    limit: int = 20,
    leg_type: str | None = None,
) -> list[dict[str, Any]]:
    if not query.strip():
        return []

    tsquery = func.plainto_tsquery("english", query)
    rank    = func.ts_rank(Legislation.search_vector, tsquery).label("rank")

    stmt = (
        select(Legislation, rank)
        .where(Legislation.search_vector.op("@@")(tsquery))
        .order_by(rank.desc())
        .limit(limit)
    )
    if leg_type:
        stmt = stmt.where(Legislation.legislation_type == leg_type)

    try:
        result = await session.execute(stmt)
        rows   = result.all()
    except Exception as exc:
        log.warning("FTS query failed, falling back to ILIKE: %s", exc)
        fallback = select(Legislation).where(Legislation.title.ilike(f"%{query}%")).limit(limit)
        fb_rows  = await session.execute(fallback)
        return [_leg_to_dict(r) for r in fb_rows.scalars()]

    results = []
    for row in rows:
        # I unpack Row as (Legislation, rank) since SQLAlchemy returns a tuple
        if hasattr(row, "_mapping"):
            leg  = row[0]
            rank_val = float(row[1])
        else:
            leg, rank_val = row[0], float(row[1])
        d = _leg_to_dict(leg)
        d["relevance_score"] = round(rank_val, 4)
        results.append(d)

    return results


async def get_ai_context(
    session: AsyncSession,
    query: str,
    max_sections: int = 10,
) -> dict[str, Any]:
    search_results = await fulltext_search(session, query, limit=5)
    if not search_results:
        return {"query": query, "context_chunks": [], "total_chunks": 0}

    leg_ids = [r["id"] for r in search_results[:5]]

    tsquery = func.plainto_tsquery("english", query)
    rank    = func.ts_rank(
        func.to_tsvector("english", func.coalesce(LegislationSection.content, "")), tsquery
    ).label("rank")

    stmt = (
        select(LegislationSection, rank)
        .where(LegislationSection.legislation_id.in_(leg_ids))
        .where(LegislationSection.content.isnot(None))
        .order_by(rank.desc())
        .limit(max_sections)
    )

    rows   = await session.execute(stmt)
    chunks = []

    for row in rows.all():
        sec = row[0]
        leg = next((r for r in search_results if r["id"] == sec.legislation_id), {})
        chunks.append({
            "source_identifier":  leg.get("identifier", ""),
            "source_title":       leg.get("title", ""),
            "section_ref":        sec.section_ref,
            "section_number":     sec.section_number,
            "section_title":      sec.section_title,
            "section_type":       sec.section_type,
            "content":            sec.content,
            "relevance_score":    round(float(row[1]), 4),
        })

    return {
        "query":          query,
        "context_chunks": chunks,
        "total_chunks":   len(chunks),
        "source_count":   len(search_results),
    }


async def get_system_status(session: AsyncSession) -> dict[str, Any]:
    total     = (await session.execute(select(func.count()).select_from(Legislation))).scalar_one()
    sections  = (await session.execute(select(func.count()).select_from(LegislationSection))).scalar_one()
    changes   = (await session.execute(select(func.count()).select_from(ChangeHistory))).scalar_one()
    runs      = (await session.execute(select(func.count()).select_from(IngestionRun))).scalar_one()

    by_type_rows = await session.execute(
        select(Legislation.legislation_type, func.count().label("count"))
        .group_by(Legislation.legislation_type)
        .order_by(func.count().desc())
    )
    by_type = [{"type": r[0], "count": r[1]} for r in by_type_rows.all()]

    last_run = (
        await session.execute(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1))
    ).scalar_one_or_none()

    return {
        "total_legislation":  total,
        "total_sections":     sections,
        "total_changes":      changes,
        "total_ingestion_runs": runs,
        "by_type":            by_type,
        "last_run":           _run_to_dict(last_run) if last_run else None,
    }


async def get_ingestion_history(session: AsyncSession, limit: int = 20) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(limit)
    )
    return [_run_to_dict(r) for r in rows.scalars()]


def _leg_to_dict(leg: Legislation) -> dict[str, Any]:
    return {
        "id":                 leg.id,
        "identifier":         leg.identifier,
        "legislation_type":   leg.legislation_type,
        "year":               leg.year,
        "number":             leg.number,
        "title":              leg.title,
        "status":             leg.status,
        "description":        leg.description,
        "subject":            leg.subject,
        "enacted_date":       leg.enacted_date.isoformat() if leg.enacted_date else None,
        "last_updated":       leg.last_updated.isoformat()  if leg.last_updated  else None,
        "in_force_from":      leg.in_force_from.isoformat() if leg.in_force_from else None,
        "section_count":      leg.section_count,
        "has_schedules":      leg.has_schedules,
        "versions_available": leg.versions_available,
        "document_url":       leg.document_url,
        "data_xml_url":       leg.data_xml_url,
        "available_formats":  leg.available_formats,
        "content_hash":       leg.content_hash,
        "created_at":         leg.created_at.isoformat() if leg.created_at else None,
        "updated_at":         leg.updated_at.isoformat() if leg.updated_at else None,
    }


def _run_to_dict(run: IngestionRun) -> dict[str, Any]:
    return {
        "id":                   run.id,
        "mode":                 run.mode,
        "status":               run.status,
        "started_at":           run.started_at.isoformat() if run.started_at else None,
        "completed_at":         run.completed_at.isoformat() if run.completed_at else None,
        "documents_processed":  run.documents_processed,
        "updates_detected":     run.updates_detected,
        "unchanged":            run.unchanged,
        "errors":               run.errors,
        "legislation_types":    run.legislation_types,
    }
