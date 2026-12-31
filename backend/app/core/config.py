from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "CareOS AI"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    secret_key: str = "development-only-change-this-secret-key"
    access_token_expire_minutes: int = 30
    database_url: str = "postgresql+psycopg://careos:careos_dev_only@localhost:5432/careos"
    frontend_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    llm_provider: str = "disabled"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = ""
    llm_api_key: SecretStr | None = None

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

    @field_validator("llm_provider")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        if value not in {"disabled", "openai_compatible"}:
            raise ValueError("LLM_PROVIDER must be disabled or openai_compatible")
        return value

    @model_validator(mode="after")
    def validate_llm_configuration(self):
        if self.llm_provider == "disabled":
            return self
        if not self.llm_model.strip() or not self.llm_api_key or not self.llm_api_key.get_secret_value().strip():
            raise ValueError("LLM_MODEL and LLM_API_KEY are required when LLM_PROVIDER is enabled")
        parsed = urlsplit(self.llm_base_url)
        local_http = self.app_env.strip().lower() in {"development", "test"} and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if not parsed.hostname or (parsed.scheme != "https" and not (parsed.scheme == "http" and local_http)):
            raise ValueError("LLM_BASE_URL must use HTTPS; local HTTP is allowed only in development and tests")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("LLM_BASE_URL must not contain credentials, query parameters, or fragments")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
