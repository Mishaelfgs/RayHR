"""Choosing the AI provider: OpenAI by default, or any OpenAI-compatible API (e.g. Gemini).

No request is sent: these check which client and model class RayHR would use.
"""

import pytest
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from agents.models.openai_responses import OpenAIResponsesModel

from app.agents import runtime
from app.core.config import get_settings

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"
VARS = ["RAYHR_AI_API_KEY", "RAYHR_OPENAI_API_KEY", "RAYHR_AI_BASE_URL", "RAYHR_AI_MODEL",
        "RAYHR_AI_API"]


@pytest.fixture
def env(monkeypatch):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    runtime.set_model_factory(None)

    def apply(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield apply
    get_settings.cache_clear()


def test_unset_and_blank_keys_are_not_configured(env):
    env()
    assert not runtime.configured() and "RAYHR_AI_API_KEY" in runtime.not_configured_reason()
    env(RAYHR_AI_API_KEY="  ")  # Docker Compose passes unset variables as ""
    assert not runtime.configured()


def test_openai_by_default_with_either_key_name(env):
    env(RAYHR_OPENAI_API_KEY="test-key")
    assert runtime.configured() and runtime.provider() == "OpenAI"
    model = runtime._model()
    assert isinstance(model, OpenAIResponsesModel)


def test_gemini_needs_a_model_and_uses_chat_completions(env):
    env(RAYHR_AI_API_KEY="test-key", RAYHR_AI_BASE_URL=GEMINI)
    assert not runtime.configured() and "RAYHR_AI_MODEL" in runtime.not_configured_reason()
    env(RAYHR_AI_MODEL="gemini-test")
    assert runtime.configured() and runtime.provider() == "Google Gemini"
    model = runtime._model()
    assert isinstance(model, OpenAIChatCompletionsModel)
    assert str(model._client.base_url) == GEMINI and runtime.model_name() == "gemini-test"


def test_api_style_can_be_forced(env):
    env(RAYHR_AI_API_KEY="k", RAYHR_AI_BASE_URL="http://localhost:11434/v1",
        RAYHR_AI_MODEL="llama3.1", RAYHR_AI_API="responses")
    assert isinstance(runtime._model(), OpenAIResponsesModel)
    assert runtime.provider() == "localhost"
