import pytest
from pydantic import ValidationError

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
