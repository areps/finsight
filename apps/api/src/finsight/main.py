from contextlib import asynccontextmanager
from decimal import Decimal

import fastapi.encoders as _enc
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy import text

from finsight.core.db import session_factory
from finsight.core.errors import AppError, app_error_handler, validation_error_handler
from finsight.security.router import router as auth_router
from finsight.security.service import credential_configured

# ADR-0002: every Decimal leaves the API as a string ("12.50"), never a float.
_enc.ENCODERS_BY_TYPE[Decimal] = lambda d: str(d)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # AT-81: refuse to start without a password credential
    db = session_factory()()
    try:
        if not credential_configured(db):
            raise RuntimeError(
                "No Finsight password is configured. Run `finsight set-password` on the server "
                "or set FINSIGHT_PASSWORD_HASH, then start again."
            )
    finally:
        db.close()
    yield


def create_app(check_credential: bool = True) -> FastAPI:
    from finsight.routes import router as api_router

    app = FastAPI(
        title="Finsight API",
        version="0.1.0",
        lifespan=lifespan if check_credential else None,
        docs_url=None,  # no unauthenticated routes besides health and auth (FR-AUTH-01)
        openapi_url=None,
        redoc_url=None,
    )
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return resp

    @app.get("/api/v1/health")
    def health():
        db = session_factory()()
        try:
            db.execute(text("select 1"))
            from importlib.metadata import PackageNotFoundError, version

            try:
                v = version("finsight-api")
            except PackageNotFoundError:
                v = "dev"
            return {"status": "ok", "db": "ok", "version": v}
        finally:
            db.close()

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
