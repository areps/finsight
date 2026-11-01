import ipaddress

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.db import get_db
from finsight.core.errors import AppError
from finsight.security import service
from finsight.security.models import UserSession

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def require_session(request: Request, db: Session = Depends(get_db, scope="function")) -> UserSession:
    sess = service.validate_session(db, request.cookies.get(service.SESSION_COOKIE))
    if sess is None:
        raise AppError("unauthenticated", "Please log in.", status=401)
    return sess


def require_csrf(request: Request) -> None:
    if request.method in SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None or origin.rstrip("/") != get_settings().public_origin:
        raise AppError("csrf_failed", "Request origin not allowed.", status=403)
    if not service.csrf_valid(
        request.cookies.get(service.CSRF_COOKIE),
        request.headers.get(service.CSRF_HEADER),
        request.cookies.get(service.SESSION_COOKIE),
    ):
        raise AppError("csrf_failed", "Security token missing or invalid. Refresh and try again.", status=403)


# Applied to every protected router.
protected = [Depends(require_session), Depends(require_csrf)]
