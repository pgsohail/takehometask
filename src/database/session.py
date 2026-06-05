from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy import text

from src.config import get_settings

settings = get_settings()

_async_engine: AsyncEngine | None = None
_async_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_async_engine() -> AsyncEngine:
    global _async_engine
    if _async_engine is None:
        _async_engine = create_async_engine(
            settings.DATABASE_URL,
            echo=False,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
        )
    return _async_engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _async_session_factory
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            bind=get_async_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _async_session_factory


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with get_session() as session:
        yield session


async def init_db() -> None:
    from src.database.models import Base
    import sqlalchemy.exc

    engine = get_async_engine()

    async with engine.begin() as conn:
        try:
            await conn.run_sync(Base.metadata.create_all)
        except sqlalchemy.exc.IntegrityError:
            # I swallow this when two containers race to create the schema
            pass

    async with engine.connect() as conn:
        try:
            await conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_legislation_search_vector "
                "ON legislation USING gin(search_vector)"
            ))
            await conn.commit()
        except Exception:
            await conn.rollback()
