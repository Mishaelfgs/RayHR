"""Running one turn of the assistant with the OpenAI Agents SDK.

The model is reached with the server-side key: OpenAI by default, or any provider with an
OpenAI-compatible API (``RAYHR_AI_BASE_URL``), such as Google Gemini. Tests replace it with
a scripted model through ``set_model_factory``; nothing in the application ever
substitutes a fake model, so without a key the assistant is simply unavailable.
"""

from collections.abc import Callable
from urllib.parse import urlparse

from agents import (
    Agent,
    Model,
    ModelSettings,
    RunConfig,
    RunContextWrapper,
    RunHooks,
    Runner,
    RunResult,
    set_tracing_export_api_key,
)
from agents.models.default_models import get_default_model
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from agents.models.openai_responses import OpenAIResponsesModel
from openai import AsyncOpenAI

from app.agents import registry
from app.agents.context import AgentContext
from app.core.config import get_settings
from app.models.enums import AgentStepKind, AgentStepStatus

_model_factory: Callable[[], Model] | None = None


def set_model_factory(factory: Callable[[], Model] | None) -> None:
    """For tests only: run the real SDK loop against a scripted model."""
    global _model_factory
    _model_factory = factory


def model_name() -> str:
    return get_settings().ai_model or get_default_model()


def provider() -> str:
    """Who runs the model, for display: "OpenAI" or the provider's host name."""
    base = get_settings().ai_base_url
    if not base:
        return "OpenAI"
    host = urlparse(base).hostname or base
    return "Google Gemini" if host == "generativelanguage.googleapis.com" else host


def configured() -> bool:
    """A key, and for a non-OpenAI provider also a model name (there is no default)."""
    if _model_factory is not None:
        return True
    s = get_settings()
    return s.ai_api_key is not None and (not s.ai_base_url or s.ai_model is not None)


def not_configured_reason() -> str:
    s = get_settings()
    if s.ai_api_key is None:
        return ("The AI isn't set up: no AI provider key (RAYHR_AI_API_KEY) is configured on "
                "the server. Nothing is simulated.")
    return ("The AI isn't set up: RAYHR_AI_BASE_URL points to another provider, so "
            "RAYHR_AI_MODEL must name its model. Nothing is simulated.")


def _chat_completions() -> bool:
    s = get_settings()
    return s.ai_api == "chat_completions" or (s.ai_api == "auto" and bool(s.ai_base_url))


def _model() -> Model:
    if _model_factory is not None:
        return _model_factory()
    s = get_settings()
    assert s.ai_api_key is not None
    key = s.ai_api_key.get_secret_value()
    if s.ai_trace_export and not s.ai_base_url:
        set_tracing_export_api_key(key)
    # A client per run: run_sync uses a fresh event loop each time.
    client = AsyncOpenAI(api_key=key, base_url=s.ai_base_url or None,
                         timeout=s.ai_timeout_seconds, max_retries=1)
    if _chat_completions():
        return OpenAIChatCompletionsModel(model=model_name(), openai_client=client)
    return OpenAIResponsesModel(model=model_name(), openai_client=client)


class _Hooks(RunHooks[AgentContext]):
    async def on_handoff(self, context: RunContextWrapper[AgentContext], from_agent: Agent,
                         to_agent: Agent) -> None:
        c = context.context
        c.record(AgentStepKind.HANDOFF, f"{from_agent.name} → {to_agent.name}",
                 AgentStepStatus.OK,
                 summary=f"Handed over to {registry.LABELS.get(to_agent.name, to_agent.name)}")
        c.agent = to_agent.name
        c.agents_used.append(to_agent.name)


def _config(workflow: str, guardrails: list, settings: ModelSettings) -> RunConfig:
    s = get_settings()
    return RunConfig(
        model=_model(),
        model_settings=settings,
        output_guardrails=guardrails,
        tracing_disabled=not s.ai_trace_export or bool(s.ai_base_url),
        trace_include_sensitive_data=False,
        workflow_name=workflow,
    )


def run(ctx: AgentContext, start: str, items: list) -> RunResult:
    s = get_settings()
    agents = registry.build(ctx.level)
    ctx.agent = start if start in agents else registry.ASSISTANT
    ctx.agents_used = [ctx.agent]
    config = _config("RayHR assistant", [registry.no_secrets],
                     ModelSettings(parallel_tool_calls=False))
    return Runner.run_sync(agents[ctx.agent], items, context=ctx, max_turns=s.ai_max_turns,
                           hooks=_Hooks(), run_config=config)


def run_once(agent: Agent, prompt: str, *, workflow: str, guardrails: list,
             context: object = None) -> RunResult:
    """One tool-less, structured answer (e.g. a screening summary). No conversation state."""
    config = _config(workflow, guardrails, ModelSettings())
    return Runner.run_sync(agent, prompt, context=context, max_turns=2, run_config=config)
