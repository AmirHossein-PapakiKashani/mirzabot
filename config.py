"""Environment-driven settings for the Python application."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Mirza VPN Bot"
    environment: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = "INFO"
    app_timezone: str = "Asia/Tehran"

    database_url: str = "mysql+asyncmy://mirza:change-me@127.0.0.1/mirza?charset=utf8mb4"
    database_pool_size: int = 10
    database_max_overflow: int = 20
    database_pool_recycle_seconds: int = 1800
    database_echo: bool = False

    telegram_bot_token: SecretStr = SecretStr("")
    telegram_webhook_secret: SecretStr = SecretStr("")
    telegram_webhook_path: str = "/webhooks/telegram"
    set_webhook_on_startup: bool = False
    public_base_url: str = "http://localhost:8000"
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8000

    redis_url: SecretStr | None = None
    redis_fsm_key_prefix: str = "mirzabot:fsm"
    fsm_state_ttl_seconds: int = 60 * 60 * 24

    panel_connect_timeout_seconds: float = 5.0
    panel_read_timeout_seconds: float = 20.0
    panel_write_timeout_seconds: float = 20.0
    panel_pool_timeout_seconds: float = 5.0
    panel_auth_refresh_skew_seconds: int = 30
    scheduler_enabled: bool = True
    scheduler_max_instances: int = 1

    @field_validator("telegram_webhook_path")
    @classmethod
    def normalize_webhook_path(cls, value: str) -> str:
        value = "/" + value.strip("/")
        if value == "/":
            raise ValueError("telegram_webhook_path must not be the root path")
        return value

    @property
    def telegram_token(self) -> str:
        return self.telegram_bot_token.get_secret_value()

    @property
    def webhook_secret(self) -> str:
        return self.telegram_webhook_secret.get_secret_value()

    @property
    def redis_dsn(self) -> str | None:
        return self.redis_url.get_secret_value() if self.redis_url else None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
