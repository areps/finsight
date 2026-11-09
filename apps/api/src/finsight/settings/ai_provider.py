"""CR-010: which AI endpoint and models Finsight uses, model discovery and a connection test.

- The endpoint and key come from the server environment only (FINSIGHT_AI_BASE_URL, FINSIGHT_ANTHROPIC_API_KEY).
  The key is never stored in the database, returned by the API, logged or shown.
- The owner picks the chat and document models in Settings (discovered from the endpoint); without a choice the
  server defaults (FINSIGHT_AI_CHAT_MODEL / FINSIGHT_AI_EXTRACTION_MODEL) apply.
- Discovery and the connection test send no financial data — only a fixed one-word prompt."""

import time
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.errors import Conflict
from finsight.settings.service import ai_available_on_server, get_setting

ANTHROPIC_HOST = "api.anthropic.com"


def host() -> str:
    s = get_settings()
    return (urlparse(s.ai_base_url).hostname or s.ai_base_url) if s.ai_base_url else ANTHROPIC_HOST


def chat_model(db: Session) -> str:
    return get_setting(db, "ai_chat_model") or get_settings().ai_chat_model


def document_model(db: Session) -> str:
    return get_setting(db, "ai_document_model") or get_settings().ai_extraction_model


def destination(db: Session, kind: str = "chat") -> str:
    """What the owner is told data is sent to, e.g. 'rootsys.cloud · glm-5.3'."""
    return f"{host()} · {chat_model(db) if kind == 'chat' else document_model(db)}"


def client(timeout: float = 60, max_retries: int = 1):
    import anthropic

    s = get_settings()
    return anthropic.Anthropic(
        api_key=s.anthropic_api_key, base_url=s.ai_base_url or None, timeout=timeout, max_retries=max_retries
    )


def info(db: Session) -> dict:
    s = get_settings()
    return {
        "server_allows": bool(s.ai_enabled),
        "key_configured": bool(s.anthropic_api_key),  # yes/no only — the key itself never leaves the server
        "endpoint": host(),
        "custom_endpoint": bool(s.ai_base_url),
        "chat_model": chat_model(db),
        "document_model": document_model(db),
        "chat_model_is_default": not get_setting(db, "ai_chat_model"),
        "document_model_is_default": not get_setting(db, "ai_document_model"),
        "document_reading": get_setting(db, "document_reading"),
    }


def _require_server() -> None:
    if not ai_available_on_server():
        raise Conflict(
            "ai_unavailable", "AI isn't configured on this server (FINSIGHT_AI_ENABLED and an API key in .env)."
        )


def discover(db: Session) -> list[dict]:
    import anthropic

    _require_server()
    try:
        page = client(timeout=20, max_retries=0).models.list(limit=200)
        models = [{"id": m.id, "name": getattr(m, "display_name", None) or m.id} for m in page.data]
    except anthropic.APIError as e:
        raise Conflict("ai_unreachable", f"The AI endpoint didn't return a model list ({type(e).__name__}).") from e
    from finsight.imports.service import audit

    audit(db, "ai_models_discovered", endpoint=host(), count=len(models))
    return sorted(models, key=lambda m: m["id"])


def test_connection(db: Session, model: str | None = None) -> dict:
    """One tiny request with a fixed prompt (no financial data). Reports what really came back."""
    import anthropic

    _require_server()
    m = model or chat_model(db)
    t = time.monotonic()
    try:
        r = client(timeout=30, max_retries=0).messages.create(
            model=m, max_tokens=20, messages=[{"role": "user", "content": "Reply with the single word OK."}]
        )
    except anthropic.APIError as e:
        status = getattr(e, "status_code", None)
        return {
            "ok": False,
            "model": m,
            "endpoint": host(),
            "error": f"{type(e).__name__}" + (f" ({status})" if status else ""),
        }
    text = " ".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
    from finsight.imports.service import audit

    audit(db, "ai_connection_test", endpoint=host(), model=m, ok=True)
    return {
        "ok": True,
        "model": m,
        "endpoint": host(),
        "reply": text[:40],
        "latency_ms": int((time.monotonic() - t) * 1000),
        "tokens": r.usage.input_tokens + r.usage.output_tokens,
    }
