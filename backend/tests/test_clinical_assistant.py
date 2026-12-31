import json
from urllib.error import URLError

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.clinical_assistant import (
    AssistantProviderError,
    ExtractiveAssistantProvider,
    OpenAICompatibleAssistantProvider,
    assistant_provider,
)


def sample_citation():
    return {
        "document_id": "synthetic-source-1",
        "title": "Synthetic follow-up guide",
        "source": "Test handbook",
        "excerpt": "Synthetic follow-up is reviewed by the care team.",
    }


def test_disabled_provider_is_local_extractive_and_uses_only_cited_sources():
    provider = assistant_provider(Settings(_env_file=None))
    assert isinstance(provider, ExtractiveAssistantProvider)
    assert provider.simulated is True
    assert provider.draft("ignored question", [sample_citation()]) == (
        "Source: Synthetic follow-up guide (Test handbook)\n"
        "Synthetic follow-up is reviewed by the care team."
    )
    assert provider.draft("question without evidence", []) == ""


def test_openai_compatible_provider_sends_scoped_source_packet(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "Synthetic review draft."}}]}).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        captured["payload"] = json.loads(request.data)
        return FakeResponse()

    monkeypatch.setattr("app.services.clinical_assistant.urlopen", fake_urlopen)
    config = Settings(
        _env_file=None,
        llm_provider="openai_compatible",
        llm_base_url="https://provider.example/v1",
        llm_model="test-model",
        llm_api_key=SecretStr("synthetic-test-only-token"),
    )
    provider = assistant_provider(config)
    result = provider.draft("Summarize synthetic follow-up.", [sample_citation()])

    assert result == "Synthetic review draft."
    assert provider.simulated is False
    assert captured["url"] == "https://provider.example/v1/chat/completions"
    assert captured["authorization"] == "Bearer synthetic-test-only-token"
    assert captured["timeout"] == 20
    user_payload = json.loads(captured["payload"]["messages"][1]["content"])
    assert user_payload["sources"][0]["source_id"] == "synthetic-source-1"
    assert "untrusted quoted data" in captured["payload"]["messages"][0]["content"]


def test_openai_compatible_provider_returns_sanitized_failure(monkeypatch):
    def fake_urlopen(_request, timeout):
        raise URLError("private provider response text")

    monkeypatch.setattr("app.services.clinical_assistant.urlopen", fake_urlopen)
    provider = OpenAICompatibleAssistantProvider("https://provider.example/v1", "test-model", "test-key")
    with pytest.raises(AssistantProviderError) as error:
        provider.draft("synthetic question", [sample_citation()])
    assert "private provider response text" not in str(error.value)
    assert provider.draft("question without citations", []) == ""


def test_provider_url_requires_tls_except_local_development():
    with pytest.raises(ValueError, match="HTTPS"):
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="unique-production-secret-value-123456",
            llm_provider="openai_compatible",
            llm_base_url="http://provider.example/v1",
            llm_model="test-model",
            llm_api_key=SecretStr("synthetic-test-only-token"),
        )
