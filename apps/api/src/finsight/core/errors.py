"""RFC 9457 problem+json errors with stable codes."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    status = 400

    def __init__(self, code: str, detail: str, status: int | None = None, **extra):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        if status:
            self.status = status
        self.extra = extra


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class Unprocessable(AppError):
    status = 422


def problem(status: int, code: str, detail: str, **extra) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": f"https://finsight.local/problems/{code}",
            "title": code.replace("_", " "),
            "status": status,
            "code": code,
            "detail": detail,
            **extra,
        },
        headers={"Cache-Control": "no-store"},
    )


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return problem(exc.status, exc.code, exc.detail, **exc.extra)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"field": ".".join(str(p) for p in e["loc"][1:]), "code": e["type"], "message": e["msg"]} for e in exc.errors()
    ]
    return problem(422, "validation_failed", "Some fields are invalid.", errors=errors)
