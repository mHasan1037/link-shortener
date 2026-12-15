from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Link Shortener API"
    DATABASE_URL: str
    SECRET_KEY: str = "change-this-development-secret-before-deploying"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIRECT_CACHE_TTL_SECONDS: int = 3600
    RATE_LIMIT_REQUESTS: int = 120
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_CLICK_TOPIC: str = "clicks"
    KAFKA_PRODUCER_TIMEOUT_SECONDS: float = 3.0
    KAFKA_PRODUCER_MAX_RETRIES: int = 3
    KAFKA_EVENT_QUEUE_SIZE: int = 10000
    KAFKA_CONSUMER_GROUP_ID: str = "link-shortener-click-analytics"
    KAFKA_CONSUMER_BATCH_SIZE: int = 500
    KAFKA_CONSUMER_POLL_TIMEOUT_MS: int = 1000
    IP_HASH_SECRET: str = "change-this-ip-hash-secret"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
