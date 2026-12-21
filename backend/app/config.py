from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

