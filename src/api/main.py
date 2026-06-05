from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.config import get_settings
from src.database.session import get_async_engine
from src.ingestion.client import close_client

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # I close the HTTP client and DB engine on shutdown to release connections
    await close_client()
    engine = get_async_engine()
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Legislation Intelligence Platform",
        description="Ingest, track, and query UK legislation from legislation.gov.uk.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    from src.api.routes import legislation, query
    app.include_router(legislation.router, prefix="/api/v1", tags=["legislation"])
    app.include_router(query.router,       prefix="/api/v1", tags=["query"])

    return app
