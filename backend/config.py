from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: str
    database_url: str = "sqlite+aiosqlite:///./dropship.db"
    demo_mode: bool = False
    frontend_url: str = "http://localhost:3000"

    ebay_app_id: str = ""
    ebay_cert_id: str = ""
    ebay_runame: str = ""
    ebay_sandbox: bool = True
    ebay_verification_token: str = ""

    aliexpress_app_key: str = ""
    aliexpress_app_secret: str = ""

    anthropic_api_key: str = ""
    telegram_bot_token: str = ""

    @field_validator("secret_key")
    @classmethod
    def _strong_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        return value

    @property
    def ebay_ready(self) -> bool:
        return bool(self.ebay_app_id and self.ebay_cert_id and self.ebay_runame)

    @property
    def aliexpress_ready(self) -> bool:
        return bool(self.aliexpress_app_key and self.aliexpress_app_secret)


@lru_cache
def get_config() -> Config:
    return Config()
