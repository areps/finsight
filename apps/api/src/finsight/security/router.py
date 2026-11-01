from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.db import get_db
from finsight.security import service
from finsight.security.deps import client_ip, require_csrf

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_cookie(resp: Response, name: str, value: str, http_only: bool, max_age: int | None = None) -> None:
    s = get_settings()
    resp.set_cookie(name, value, httponly=http_only, secure=s.cookie_secure, samesite="lax", path="/", max_age=max_age)


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@router.get("/csrf")
def csrf(request: Request, response: Response) -> dict:
    token = service.issue_csrf(request.cookies.get(service.SESSION_COOKIE))
    _set_cookie(response, service.CSRF_COOKIE, token, http_only=False)
    return {"csrf_token": token}


@router.post("/login", status_code=204, dependencies=[Depends(require_csrf)])
def login(
    body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db, scope="function")
) -> Response:
    token = service.login(db, body.password, client_ip(request), request.headers.get("user-agent"))
    s = get_settings()
    _set_cookie(response, service.SESSION_COOKIE, token, http_only=True, max_age=s.session_absolute_hours * 3600)
    _set_cookie(response, service.CSRF_COOKIE, service.issue_csrf(token), http_only=False)
    response.status_code = 204
    return response


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf)])
def logout(request: Request, response: Response, db: Session = Depends(get_db, scope="function")) -> Response:
    service.logout(db, request.cookies.get(service.SESSION_COOKIE))
    response.delete_cookie(service.SESSION_COOKIE, path="/")
    _set_cookie(response, service.CSRF_COOKIE, service.issue_csrf(None), http_only=False)  # fresh pre-login token
    response.status_code = 204
    return response


@router.get("/session")
def session(request: Request, db: Session = Depends(get_db, scope="function")) -> dict:
    sess = service.validate_session(db, request.cookies.get(service.SESSION_COOKIE))
    return {"authenticated": sess is not None, "expires_at": sess.absolute_expiry.isoformat() if sess else None}
