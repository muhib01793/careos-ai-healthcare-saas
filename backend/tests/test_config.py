import pytest
from pydantic import ValidationError
from pydantic import SecretStr

from app.core.config import Settings


@pytest.mark.parametrize(
    "secret",
    [
        "development-only-change-this-secret-key",
        "replace-with-a-random-secret-at-least-32-characters",
    ],
)
def test_non_development_rejects_example_secrets(secret):
    with pytest.raises(ValidationError, match="unique secret"):
        Settings(_env_file=None, app_env="production", secret_key=secret)


def test_non_development_accepts_custom_secret():
    settings = Settings(_env_file=None, app_env="production", secret_key="a-unique-production-secret-value-123")
    assert settings.app_env == "production"


def test_development_allows_local_default_secret():
    settings = Settings(_env_file=None, app_env="development")
    assert settings.app_env == "development"


def test_enabled_llm_requires_model_and_api_key():
    with pytest.raises(ValidationError, match="LLM_MODEL and LLM_API_KEY"):
        Settings(_env_file=None, llm_provider="openai_compatible")


def test_local_llm_http_is_allowed_only_in_development():
    development = Settings(
        _env_file=None, llm_provider="openai_compatible", llm_base_url="http://localhost:8080/v1",
        llm_model="synthetic-test-model", llm_api_key=SecretStr("synthetic-test-only-token"),
    )
    assert development.llm_provider == "openai_compatible"
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(
            _env_file=None, app_env="production", secret_key="unique-production-secret-value-123456",
            llm_provider="openai_compatible", llm_base_url="http://localhost:8080/v1",
            llm_model="synthetic-test-model", llm_api_key=SecretStr("synthetic-test-only-token"),
        )
