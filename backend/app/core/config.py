from functools import lru_cache

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "CareOS AI"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    secret_key: str = "development-only-change-this-secret-key"
    access_token_expire_minutes: int = 30
    database_url: str = "postgresql+psycopg://careos:careos_dev_only@localhost:5432/careos"
    frontend_origins: str = "http://localhost:5173"

    @field_validator("secret_key")
    @classmethod
    def require_long_secret_outside_tests(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 characters")
        return value

    @model_validator(mode="after")
    def reject_example_secrets_outside_development(self):
        environment = self.app_env.strip().lower()
        secret = self.secret_key.strip().lower()
        if environment not in {"development", "test"} and (
            secret == "development-only-change-this-secret-key" or secret.startswith("replace-with-")
        ):
            raise ValueError("Set SECRET_KEY to a unique secret before using a non-development environment")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
