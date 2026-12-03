from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Link Shortener API"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/link_shortener"
    redis_url: str = "redis://localhost:6379/0"


settings = Settings()
