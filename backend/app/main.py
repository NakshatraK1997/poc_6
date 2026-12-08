"""FastAPI application factory.

    uvicorn app.main:app           (reads DATABASE_URL, API_KEY, DEFAULT_CURRENCY, ... from the environment / backend/.env)
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine

from app import errors
from app.config import Settings, get_settings
from app.db import make_engine, make_session_factory, verify_schema
from app.routers import agents, analysis, approvals, business_cases, documents, imports, items, proposals, reference, reports
from app.security import require_api_key
from app.services import agent_service, report_service
from app.services.idempotency import IdempotencyCache
from app.services.llm import LLMClient
from app.adapters.poc4 import Poc4Client

log = logging.getLogger("poc6")


def create_app(engine: Engine | None = None, settings: Settings | None = None, llm: LLMClient | None = None,
               poc4: Poc4Client | None = None) -> FastAPI:
    settings = settings or get_settings()
    owns_engine = engine is None
    engine = engine or make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        info = verify_schema(engine)  # fail fast: wrong database, missing schema poc6, missing tables, RLS off
        log.info("database verified: schema=%s tables=%s", info["schema"], info["tables"])
        swept = agent_service.sweep_interrupted(app.state.session_factory)  # runs left active by a previous process (single worker assumed)
        if swept:
            log.warning("marked %s interrupted agent/pipeline run(s) as failed", swept)
        swept_reports = report_service.sweep_interrupted(app.state.session_factory)
        if swept_reports:
            log.warning("marked %s interrupted report(s) as failed", swept_reports)
        yield
        if owns_engine:
            engine.dispose()

    app = FastAPI(title="POC 6 Business Case Builder API", version="0.4.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.llm = llm  # None = built from settings on first use (503 llm_not_configured when not configured)
    app.state.poc4 = poc4  # None = built from POC4_* settings on first use (503 source_unavailable when not configured)
    app.state.idempotency = IdempotencyCache()
    app.state.session_factory = make_session_factory(engine)
    errors.install(app)

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                           allow_headers=["X-API-Key", "X-Actor", "If-Match", "Idempotency-Key", "Content-Type"], expose_headers=["X-Case-Revision", "Location"])

    public = APIRouter(prefix="/api")

    @public.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    protected = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])
    protected.include_router(business_cases.router)
    for router in items.routers:
        protected.include_router(router)
    for module in (agents, analysis, proposals, imports, documents, reports, reference, approvals):
        protected.include_router(module.router)

    app.include_router(public)
    app.include_router(protected)
    return app


def __getattr__(name: str):  # `uvicorn app.main:app` builds the app lazily so importing this module needs no environment
    if name == "app":
        return create_app()
    raise AttributeError(name)
