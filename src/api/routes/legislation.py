from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import ChangeHistory, Legislation, LegislationSection, LegislationVersion
from src.database.session import get_db
from src.query.engine import _leg_to_dict
from src.storage.repository import list_legislation

router = APIRouter()


@router.get("/legislation")
async def list_all_legislation(
    type: str | None         = Query(None),
    year: int | None         = Query(None),
    limit: int               = Query(50, ge=1, le=500),
    offset: int              = Query(0, ge=0),
    db: AsyncSession         = Depends(get_db),
) -> dict[str, Any]:
    items, total = await list_legislation(db, leg_type=type, year=year, limit=limit, offset=offset)
    return {"total": total, "limit": limit, "offset": offset, "items": [_leg_to_dict(i) for i in items]}


@router.get("/legislation/{identifier:path}")
async def get_legislation(
    identifier: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await db.execute(select(Legislation).where(Legislation.identifier == identifier))
    leg    = result.scalar_one_or_none()
    if not leg:
        raise HTTPException(status_code=404, detail=f"Legislation '{identifier}' not found")
    return _leg_to_dict(leg)


@router.get("/legislation/{identifier:path}/sections")
async def get_legislation_sections(
    identifier: str,
    section_type: str | None = Query(None),
    limit: int               = Query(50, ge=1, le=500),
    offset: int              = Query(0, ge=0),
    db: AsyncSession         = Depends(get_db),
) -> dict[str, Any]:
    result = await db.execute(select(Legislation).where(Legislation.identifier == identifier))
    leg    = result.scalar_one_or_none()
    if not leg:
        raise HTTPException(status_code=404, detail=f"Legislation '{identifier}' not found")

    q = select(LegislationSection).where(LegislationSection.legislation_id == leg.id)
    if section_type:
        q = q.where(LegislationSection.section_type == section_type)
    q = q.order_by(LegislationSection.order_index).limit(limit).offset(offset)

    rows = await db.execute(q)
    secs = rows.scalars().all()

    return {
        "identifier": identifier,
        "total":      len(secs),
        "sections": [
            {
                "id":             s.id,
                "section_ref":    s.section_ref,
                "section_number": s.section_number,
                "section_title":  s.section_title,
                "section_type":   s.section_type,
                "content":        s.content,
                "order_index":    s.order_index,
            }
            for s in secs
        ],
    }


@router.get("/legislation/{identifier:path}/changes")
async def get_legislation_changes(
    identifier: str,
    limit: int       = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await db.execute(select(Legislation).where(Legislation.identifier == identifier))
    leg    = result.scalar_one_or_none()
    if not leg:
        raise HTTPException(status_code=404, detail=f"Legislation '{identifier}' not found")

    rows = await db.execute(
        select(ChangeHistory)
        .where(ChangeHistory.legislation_id == leg.id)
        .order_by(ChangeHistory.change_date.desc())
        .limit(limit)
    )
    changes = rows.scalars().all()
    return {
        "identifier": identifier,
        "total":      len(changes),
        "changes": [
            {
                "id":          c.id,
                "change_type": c.change_type,
                "description": c.description,
                "change_date": c.change_date.isoformat() if c.change_date else None,
                "old_hash":    c.old_hash,
                "new_hash":    c.new_hash,
                "diff_data":   c.diff_data,
                "detected_at": c.detected_at.isoformat() if c.detected_at else None,
            }
            for c in changes
        ],
    }


@router.get("/legislation/{identifier:path}/versions")
async def get_legislation_versions(
    identifier: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await db.execute(select(Legislation).where(Legislation.identifier == identifier))
    leg    = result.scalar_one_or_none()
    if not leg:
        raise HTTPException(status_code=404, detail=f"Legislation '{identifier}' not found")

    rows = await db.execute(
        select(LegislationVersion)
        .where(LegislationVersion.legislation_id == leg.id)
        .order_by(LegislationVersion.captured_at.desc())
    )
    versions = rows.scalars().all()
    return {
        "identifier": identifier,
        "total":      len(versions),
        "versions": [
            {
                "id":                v.id,
                "content_hash":      v.content_hash,
                "metadata_snapshot": v.metadata_snapshot,
                "captured_at":       v.captured_at.isoformat() if v.captured_at else None,
            }
            for v in versions
        ],
    }
