"""Hardened FastAPI application factory for VERIDICT."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()  # Load .env before importing modules that may read environment vars.

from packages.core.auth import AuthService  # noqa: E402
from packages.core.config import Settings, get_settings, validate_required_secrets  # noqa: E402
from packages.core.local_mfa import LocalMfaManager  # noqa: E402
from packages.core.profiles import validate_profile_requirements  # noqa: E402
from packages.core.service import InvestigationService  # noqa: E402
from services.api.middleware import (  # noqa: E402
    ActorRateLimitMiddleware,
    PrometheusMetricsMiddleware,
)
from services.api.routes import router  # noqa: E402
from services.api.security import (  # noqa: E402
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)


def create_app(
    *,
    settings: Settings | None = None,
    auth_service: AuthService | None = None,
    investigation_service: InvestigationService | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    validate_required_secrets(cfg)
    validate_profile_requirements()
    is_prod = cfg.env == "production"
    from packages.core.structured_logging import configure_logging
    from packages.core import otel as _otel

    configure_logging(cfg.env)
    _otel.setup_tracing(cfg.env)
    use_postgres = cfg.env != "test" and bool(os.getenv("DATABASE_URL"))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            # BE-04: Graceful shutdown for executor and bounded DB pool.
            try:
                resolved_service.jobs.shutdown()
            finally:
                if use_postgres:
                    from packages.db.connection import close_pool

                    close_pool()

    app = FastAPI(
        title="VERIDICT API",
        description="Evidence-first Financial Risk Control Plane (decision-support demo)",
        version="0.2.0",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=lifespan,
    )

    if investigation_service is not None:
        resolved_service = investigation_service
    elif use_postgres:
        resolved_service = InvestigationService.from_postgres()
    else:
        resolved_service = InvestigationService()

    if auth_service is not None:
        resolved_auth = auth_service
    elif use_postgres:
        from packages.db.control_plane import PostgresControlPlaneStore

        pg_store = PostgresControlPlaneStore()
        resolved_auth = AuthService(
            session_ttl_seconds=cfg.session_ttl_seconds,
            idle_timeout_seconds=cfg.session_idle_timeout_seconds,
            absolute_ttl_seconds=cfg.session_absolute_ttl_seconds,
            max_concurrent_sessions=cfg.max_concurrent_sessions,
            user_store=pg_store,
            session_store=pg_store,
            require_argon2=is_prod,
        )
    else:
        resolved_auth = AuthService(
            session_ttl_seconds=cfg.session_ttl_seconds,
            idle_timeout_seconds=cfg.session_idle_timeout_seconds,
            absolute_ttl_seconds=cfg.session_absolute_ttl_seconds,
            max_concurrent_sessions=cfg.max_concurrent_sessions,
            require_argon2=is_prod,
        )

    app.state.settings = cfg
    app.state.auth_service = resolved_auth
    app.state.investigation_service = resolved_service
    app.state.mfa_manager = LocalMfaManager(use_postgres=use_postgres)

    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=is_prod)
    app.add_middleware(
        ActorRateLimitMiddleware,
        rpm=cfg.rate_limit_rpm,
        window_seconds=float(cfg.rate_limit_window_seconds),
    )
    app.add_middleware(
        RateLimitMiddleware,
        max_per_minute=cfg.rate_limit_per_min,
        login_max_per_minute=cfg.login_rate_limit_per_min,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=cfg.max_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Correlation-ID",
            "X-Client-Type",
            "Idempotency-Key",
            "Last-Event-ID",
        ],
    )
    app.add_middleware(PrometheusMetricsMiddleware)

    @app.exception_handler(Exception)
    async def safe_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        from packages.core.logging_utils import get_logger, log_event

        corr_id = getattr(request.state, "correlation_id", None)
        log_event(
            get_logger("veridict.api"),
            "api.unhandled_exception",
            path=request.url.path,
            method=request.method,
            error_type=type(exc).__name__,
            correlation_id=corr_id,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error",
                "correlation_id": corr_id,
            },
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "veridict"}

    @app.get("/ready")
    def ready() -> JSONResponse:
        if resolved_service.store is None:
            return JSONResponse(
                status_code=200,
                content={"status": "ready", "storage": "memory"},
            )
        try:
            import psycopg

            from packages.db.connection import pooled_connection
            from packages.db.migrate import verify_schema_compatible

            with pooled_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            schema_ok, schema_detail = verify_schema_compatible()
            if not schema_ok:
                return JSONResponse(
                    status_code=503,
                    content={
                        "status": "not_ready",
                        "storage": "postgres",
                        "schema": schema_detail,
                    },
                )
            return JSONResponse(
                status_code=200,
                content={
                    "status": "ready",
                    "storage": "postgres",
                    "schema": schema_detail,
                },
            )
        except (psycopg.Error, OSError, RuntimeError):
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "storage": "postgres"},
            )

    # Mount both unversioned (compatibility) and /v1 versioned routes.
    app.include_router(router)
    app.include_router(router, prefix="/v1")

    from packages.core import prom_metrics
    from packages.core import otel as _otel_mod

    _otel_mod.instrument_app(app)

    if prom_metrics.metrics_enabled():
        import hmac

        from fastapi import HTTPException
        from fastapi.responses import Response

        from packages.core.auth import require_role
        from packages.core.contracts import Role
        from services.api.routes import get_current_actor

        @app.get("/metrics", include_in_schema=False)
        def metrics_endpoint(request: Request) -> Response:
            expected_token = os.getenv("VERIDICT_METRICS_TOKEN", "").strip()
            if expected_token:
                auth_header = request.headers.get("authorization", "")
                supplied = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
                if not supplied or not hmac.compare_digest(supplied, expected_token):
                    raise HTTPException(status_code=401, detail="Invalid metrics token")
            else:
                actor = get_current_actor(request)
                try:
                    require_role(actor, Role.ADMIN)
                except PermissionError as exc:
                    raise HTTPException(status_code=403, detail=str(exc)) from exc
            return Response(
                content=prom_metrics.generate_latest(),
                media_type=prom_metrics.CONTENT_TYPE_LATEST,
            )

    return app


app = create_app()
