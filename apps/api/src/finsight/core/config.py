from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (NFR-DEP-02)."""

    model_config = SettingsConfigDict(env_prefix="FINSIGHT_", env_file=None, extra="ignore")

    database_url: str
    migration_database_url: str | None = None
    session_secret: str = Field(min_length=32)
    public_base_url: str = "http://localhost:3000"
    cookie_secure: bool = True
    password_hash: str | None = None
    session_idle_min: int = 60
    session_absolute_hours: int = 24
    login_max_failures: int = 5
    login_lockout_min: int = 15
    tz: str = "Asia/Kuala_Lumpur"
    ai_enabled: bool = False  # server-level AI switch; the owner's setting can only narrow it, never widen it
    anthropic_api_key: str | None = None
    # CR-010: an Anthropic-compatible endpoint other than api.anthropic.com (e.g. a relay). https only (or localhost).
    ai_base_url: str | None = None
    ai_extraction_model: str = "claude-sonnet-5-5"
    ai_chat_model: str = "claude-sonnet-5-5"  # CR-009 assistant (owner decision: Sonnet default, configurable)
    # UAT/dev only: the assistant uses a scripted, offline provider (never the network). Refused with secure cookies.
    ai_fake_provider: bool = False
    # optional, USD per million tokens, from the provider's published price list; without them cost isn't shown
    ai_price_input_per_mtok: str | None = None
    ai_price_output_per_mtok: str | None = None
    upload_dir: str = "./data/uploads"
    document_key: str | None = None  # enables "remember PDF password for this bank" (AES-GCM)

    @model_validator(mode="after")
    def _cookie_secure_only_relaxed_on_localhost(self) -> Settings:
        host = urlparse(self.public_base_url).hostname or ""
        if not self.cookie_secure and host not in {"localhost", "127.0.0.1"}:
            raise ValueError("FINSIGHT_COOKIE_SECURE=false is only allowed with a localhost base URL")
        if self.ai_base_url:
            u = urlparse(self.ai_base_url)
            if u.scheme != "https" and not (u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1"}):
                raise ValueError("FINSIGHT_AI_BASE_URL must be https (http only for localhost)")
        if self.ai_fake_provider and (self.cookie_secure or host not in {"localhost", "127.0.0.1"}):
            raise ValueError("FINSIGHT_AI_FAKE_PROVIDER is for the local UAT stack only (localhost, insecure cookies)")
        return self

    @property
    def public_origin(self) -> str:
        u = urlparse(self.public_base_url)
        return f"{u.scheme}://{u.netloc}"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
