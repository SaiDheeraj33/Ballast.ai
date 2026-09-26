"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ballast import __version__
from ballast.api.errors import install_error_handlers
from ballast.api.middleware import (
    RateLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from ballast.api.routes import (
    admin,
    agents,
    analytics,
    approvals,
    auth,
    conversations,
    crm,
    demo,
    documents,
    executions,
    integrations,
    sandbox,
    stream,
    system,
    templates,
)
from ballast.config import get_settings
from ballast.logs import configure_logging, get_logger
from ballast.temporal_client import get_temporal_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging("api")
    settings.assert_safe_for_production()
    log = get_logger("api")
    try:
        await get_temporal_client(max_wait_s=30)
    except Exception as exc:  # noqa: BLE001 - API stays up; executions start via the reconciler
        log.warning("api.temporal_unavailable_at_startup", error=str(exc))
    log.info("api.started", version=__version__, env=settings.env)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Ballast AI",
        version=__version__,
        description="Multi-tenant, fault-tolerant platform for AI agents (voice / chat) and durable AI workflows.",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    install_error_handlers(app)
    # Order: outermost first in the request path is the LAST added.
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Idempotent-Replayed", "Retry-After"],
    )
    app.add_middleware(RequestContextMiddleware)

    api_prefix = "/api/v1"
    for module in (auth, executions, approvals, templates, documents, integrations, sandbox, admin, analytics,
                   stream, demo, agents, conversations, crm):
        app.include_router(module.router, prefix=api_prefix)
    app.include_router(system.router, prefix=api_prefix)
    app.add_api_route("/metrics", system.metrics, include_in_schema=False)
    return app


app = create_app()
