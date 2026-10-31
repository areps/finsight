"""Single-password gate, server-side sessions, CSRF, throttling (ADR-0006, FR-AUTH)."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.errors import AppError
from finsight.security.models import AuditEvent, AuthCredential, LoginAttempt, UserSession

SESSION_COOKIE = "finsight_session"
CSRF_COOKIE = "finsight_csrf"
CSRF_HEADER = "x-csrf-token"

_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=1)


def now() -> datetime:
    return datetime.now(UTC)


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters.")
    return _hasher.hash(password)


def _credential(db: Session) -> tuple[str | None, str]:
    """Returns (hash, version fingerprint). Env hash overrides the DB credential."""
    env_hash = get_settings().password_hash
    if env_hash:
        return env_hash, "env:" + hashlib.sha256(env_hash.encode()).hexdigest()[:32]
    cred = db.get(AuthCredential, 1)
    if cred is None:
        return None, ""
    return cred.password_hash, f"db:{cred.password_version}"


def credential_configured(db: Session) -> bool:
    return _credential(db)[0] is not None


def set_password(db: Session, password: str) -> int:
    h = hash_password(password)
    cred = db.get(AuthCredential, 1)
    if cred is None:
        cred = AuthCredential(id=1, password_hash=h, password_version=1)
        db.add(cred)
    else:
        cred.password_hash = h
        cred.password_version += 1
        cred.updated_at = now()
    db.execute(update(UserSession).where(UserSession.revoked_at.is_(None)).values(revoked_at=now()))
    db.add(AuditEvent(kind="password_changed", detail={"version": cred.password_version}))
    db.flush()
    return cred.password_version


# ------------------------------------------------------------------ throttling
def lockout_remaining(db: Session, ip: str | None) -> int:
    s = get_settings()
    window_start = now() - timedelta(minutes=s.login_lockout_min)
    q = select(LoginAttempt).where(LoginAttempt.at >= window_start).order_by(LoginAttempt.at.desc())
    failures = []
    for a in db.scalars(q):
        same_ip = ip is None or (a.ip is not None and str(a.ip) == str(ip))  # inet comes back as IPv4Address
        if a.success and same_ip:
            break
        if not a.success and same_ip:
            failures.append(a)
    global_failures = (
        db.scalar(
            select(func.count())
            .select_from(LoginAttempt)
            .where(LoginAttempt.at >= window_start, LoginAttempt.success.is_(False))
        )
        or 0
    )
    if len(failures) >= s.login_max_failures or global_failures >= s.login_max_failures * 4:
        last = failures[0].at if failures else now()
        remaining = (last + timedelta(minutes=s.login_lockout_min)) - now()
        return max(1, int(remaining.total_seconds()))
    return 0


def login(db: Session, password: str, ip: str | None, user_agent: str | None) -> str:
    wait = lockout_remaining(db, ip)
    if wait:
        raise AppError("locked_out", "Too many failed attempts. Try again later.", status=429, retry_after=wait)
    h, version = _credential(db)
    ok = False
    if h:
        try:
            ok = _hasher.verify(h, password)
        except VerificationError, InvalidHashError:
            ok = False
    db.add(LoginAttempt(at=now(), ip=ip, success=ok))
    db.flush()
    if not ok:
        db.add(AuditEvent(kind="login_failed", detail={"ip": ip}))
        db.commit()  # the failed attempt must persist even though the request errors (throttling)
        raise AppError("invalid_password", "That password isn't right.", status=401)
    token = secrets.token_urlsafe(32)
    s = get_settings()
    t = now()
    db.add(
        UserSession(
            id_hash=hashlib.sha256(token.encode()).digest(),
            password_version=version,
            created_at=t,
            last_seen_at=t,
            absolute_expiry=t + timedelta(hours=s.session_absolute_hours),
            user_agent=(user_agent or "")[:300],
            ip=ip,
        )
    )
    db.add(AuditEvent(kind="login_ok", detail={"ip": ip}))
    db.flush()
    return token


def validate_session(db: Session, token: str | None) -> UserSession | None:
    if not token:
        return None
    sess = db.get(UserSession, hashlib.sha256(token.encode()).digest())
    if sess is None or sess.revoked_at is not None:
        return None
    t = now()
    s = get_settings()
    _, version = _credential(db)
    if (
        sess.password_version != version
        or t > sess.absolute_expiry
        or t - sess.last_seen_at > timedelta(minutes=s.session_idle_min)
    ):
        return None
    sess.last_seen_at = t
    return sess


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(
            update(UserSession)
            .where(UserSession.id_hash == hashlib.sha256(token.encode()).digest())
            .values(revoked_at=now())
        )


def purge_old(db: Session) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.at < now() - timedelta(days=30)))


# ------------------------------------------------------------------ CSRF (double submit, HMAC-bound)
def _sig(nonce: str, binding: str) -> str:
    key = get_settings().session_secret.encode()
    return hmac.new(key, f"{nonce}.{binding}".encode(), hashlib.sha256).hexdigest()


def issue_csrf(session_token: str | None) -> str:
    nonce = secrets.token_urlsafe(16)
    binding = hashlib.sha256((session_token or "anon").encode()).hexdigest()[:16]
    return f"{nonce}.{_sig(nonce, binding)}"


def csrf_valid(cookie_value: str | None, header_value: str | None, session_token: str | None) -> bool:
    if not cookie_value or not header_value or not hmac.compare_digest(cookie_value, header_value):
        return False
    try:
        nonce, sig = cookie_value.split(".", 1)
    except ValueError:
        return False
    # With a session, the token must be bound to that session; before login, an anonymous token is used.
    binding = hashlib.sha256((session_token or "anon").encode()).hexdigest()[:16]
    return hmac.compare_digest(sig, _sig(nonce, binding))
