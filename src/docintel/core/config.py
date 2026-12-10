from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://docintel:docintel@localhost:5432/docintel"
    valkey_url: str = "redis://localhost:6379/0"
    llm_base_url: str = ""
    llm_api_key: str = ""
    max_upload_mb: int = 50
    max_pages: int = 1500


@lru_cache
def get_settings() -> Settings:
    return Settings()
