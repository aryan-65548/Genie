from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    database_url: str = "sqlite:///./twiggy_genie.db"
    jwt_secret: str = "dev-only-change-this-secret-before-deploying"
    jwt_ttl_seconds: int = 7 * 24 * 60 * 60
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 7 * 24 * 60 * 60
    cookie_secure: bool = False
    data_dir: str = "data"
    enforce_open_hours: bool = False
    sim_speed: float = 1.0
    confirmation_ttl_seconds: int = 10 * 60
    public_hostname: str = "localhost:8000"
    # Render sets this to the hostname it assigned, so MCP host checks work without manual setup.
    render_external_hostname: str = ""
    frontend_origin: str = ""
    # Header a trusted proxy uses for the real client address. Leave empty when there is no proxy.
    client_ip_header: str = ""
    groq_api_key: str = ""
    # Tried in order. Groq limits each model separately, so each extra one helps on the free tier.
    groq_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b"
    # Optional backup, used when no Groq model can answer.
    gemini_api_key: str = ""
    gemini_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    # Online payment. Only Razorpay test keys (rzp_test_...) are accepted.
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""

    @property
    def public_url(self) -> str:
        """Where people and assistants reach this server. A hostname set by hand wins over Render's own."""
        local = type(self).model_fields["public_hostname"].default
        host = self.public_hostname if self.public_hostname != local else self.render_external_hostname or local
        scheme = "http" if host.split(":")[0] in {"localhost", "127.0.0.1"} else "https"
        return "{}://{}".format(scheme, host)

    model_config = SettingsConfigDict(
        env_file=(_BACKEND.parent / ".env", _BACKEND / ".env"), env_file_encoding="utf-8", extra="ignore"
    )


_PUBLIC_SECRETS = {
    Settings.model_fields["jwt_secret"].default,
    "replace-with-at-least-32-random-bytes",  # .env.example
}


def require_private_jwt_secret(settings: Settings) -> None:
    """Refuse to serve real users with a secret anyone can read in this repository."""
    local = settings.database_url.startswith("sqlite") and not settings.cookie_secure
    secret = settings.jwt_secret
    if not local and (secret in _PUBLIC_SECRETS or len(secret.encode()) < 32):
        raise RuntimeError("Set JWT_SECRET to a private random value of at least 32 bytes before deploying.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
