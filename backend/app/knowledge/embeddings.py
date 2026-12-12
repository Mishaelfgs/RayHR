"""Embeddings for meaning-based policy search.

Used only when ``RAYHR_AI_EMBEDDING_MODEL`` and the AI provider key are set, through the
same provider as the assistant (OpenAI, or an OpenAI-compatible API such as Gemini's).
Without them the policy library searches by keyword, says so, and sends no document text
anywhere. Tests replace the provider with ``set_embedder``; the application never makes
up vectors.
"""

import math
from collections.abc import Callable

from openai import OpenAI, OpenAIError

from app.core.config import get_settings

BATCH = 50          # inputs per request: within OpenAI's and Gemini's limits
MAX_INPUT = 6000    # characters of one input; passages are far shorter

Embedder = Callable[[list[str]], list[list[float]]]

_embedder: Embedder | None = None
_test_model: str | None = None


class EmbeddingError(Exception):
    """The provider didn't return usable vectors. The message is safe to show HR."""


def set_embedder(embedder: Embedder | None, model: str = "test-embedding") -> None:
    """For tests only: compute vectors without a provider."""
    global _embedder, _test_model
    _embedder = embedder
    _test_model = model if embedder is not None else None


def model() -> str | None:
    """The embedding model in use, or None when meaning-based search is off."""
    if _embedder is not None:
        return _test_model
    s = get_settings()
    if s.ai_embedding_model and s.ai_api_key is not None:
        return s.ai_embedding_model
    return None


def _provider(texts: list[str], timeout: float) -> list[list[float]]:
    s = get_settings()
    assert s.ai_api_key is not None and s.ai_embedding_model
    client = OpenAI(api_key=s.ai_api_key.get_secret_value(), base_url=s.ai_base_url or None,
                    timeout=timeout, max_retries=1)
    try:
        response = client.embeddings.create(model=s.ai_embedding_model, input=texts)
    except OpenAIError as exc:
        status = getattr(exc, "status_code", None)
        raise EmbeddingError(f"The embedding request failed ({type(exc).__name__}"
                             f"{f', HTTP {status}' if status else ''}).") from None
    ordered = sorted(response.data, key=lambda d: d.index)
    return [list(d.embedding) for d in ordered]


def embed(texts: list[str], *, timeout: float | None = None) -> list[list[float]]:
    """One vector per text, in order, all of one length. Raises EmbeddingError.
    ``timeout`` (seconds per request) defaults to the AI timeout setting."""
    if model() is None:
        raise EmbeddingError("No embedding model is configured.")
    limit = timeout or get_settings().ai_timeout_seconds
    out: list[list[float]] = []
    for start in range(0, len(texts), BATCH):
        batch = [t[:MAX_INPUT] for t in texts[start:start + BATCH]]
        vectors = _embedder(batch) if _embedder is not None else _provider(batch, limit)
        if len(vectors) != len(batch):
            raise EmbeddingError("The provider returned the wrong number of embeddings.")
        out += vectors
    dims = {len(v) for v in out}
    if len(dims) > 1 or 0 in dims:
        raise EmbeddingError("The provider returned embeddings of different sizes.")
    if any(not all(math.isfinite(x) for x in v) or not any(v) for v in out):
        raise EmbeddingError("The provider returned an unusable embedding.")
    return out
