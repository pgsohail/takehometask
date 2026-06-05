from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.session import get_db
from src.query.engine import fulltext_search, get_ai_context, get_ingestion_history, get_system_status

router = APIRouter()


@router.get("/search")
async def search_legislation(
    q: str           = Query(..., min_length=1),
    type: str | None = Query(None),
    limit: int       = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    results = await fulltext_search(db, q, limit=limit, leg_type=type)
    return {"query": q, "total": len(results), "results": results}


@router.get("/context")
async def get_context(
    q: str       = Query(..., min_length=1),
    max: int     = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    # I return ranked section chunks ready to be stuffed into an LLM prompt
    return await get_ai_context(db, q, max_sections=max)


@router.get("/status")
async def system_status(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await get_system_status(db)


@router.get("/runs")
async def ingestion_runs(
    limit: int       = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    history = await get_ingestion_history(db, limit=limit)
    return {"total": len(history), "runs": history}
