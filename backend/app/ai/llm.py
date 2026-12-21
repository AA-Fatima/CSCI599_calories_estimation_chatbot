"""LLM access behind one provider interface.

OpenAI and DeepSeek both expose the OpenAI chat completions API, so a single
async implementation serves both; they differ only in API key, model and base URL.
All calls use the shared settings: temperature, timeout, retries and JSON output.

Failures are typed (``ProviderError.kind``). The SDK's own retries are off: we retry only
what can succeed on a second try (timeouts, connection errors, 5xx, rate-limit 429) and
fail at once on the rest (429 insufficient_quota, 401/403, 400). Quota and auth failures
also mark the provider down for ``llm_down_seconds``, so later messages skip it without a
network call.

The live chat uses a ``ProviderChain`` per message: primary -> fallback (if its key is
set) -> None (the pipeline then answers from the database only), within one time budget.
Evaluation runs use a single provider and never fall back.
"""

import asyncio
import json
import time
from functools import lru_cache
from typing import Any, Literal, Protocol

from loguru import logger
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    OpenAIError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import ValidationError

from app.config import settings
from app.models.schemas import GPTAnalysisResponse, NutritionTotals

ProviderName = Literal["openai", "deepseek"]

FOOD_ANALYSIS_SYSTEM = "You are a food analysis assistant. Return only valid JSON."
CALORIE_ESTIMATE_SYSTEM = "You are a nutritionist. Return only valid JSON."

# Worth another try on the same provider.
RETRYABLE = frozenset({"timeout", "connection", "server", "rate_limit"})
# The account cannot work until someone acts (credits, key): skip the provider for a while.
ACCOUNT_DOWN = frozenset({"quota", "auth"})


class ProviderError(Exception):
    """A provider call that failed; ``kind`` says why (see ``classify``)."""

    def __init__(self, provider: str, kind: str, detail: str = ""):
        super().__init__(f"{provider}: {kind}" + (f" ({detail})" if detail else ""))
        self.provider = provider
        self.kind = kind


def classify(e: Exception) -> str:
    """timeout | connection | rate_limit | quota | auth | server | bad_request | client | other"""
    if isinstance(e, APITimeoutError):  # subclass of APIConnectionError: check first
        return "timeout"
    if isinstance(e, APIConnectionError):
        return "connection"
    if isinstance(e, RateLimitError):
        return "quota" if "insufficient_quota" in (e.code, e.type) else "rate_limit"
    if isinstance(e, AuthenticationError | PermissionDeniedError):
        return "auth"
    if isinstance(e, BadRequestError):
        return "bad_request"
    if isinstance(e, APIStatusError):
        return "server" if e.status_code >= 500 else "client"
    return "other"


class LLMProvider(Protocol):
    """A chat model that answers with one JSON object."""

    name: str
    model: str

    async def complete_json(
        self,
        system: str,
        prompt: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Return the model's JSON answer, or None if the provider is unavailable or fails.

        ``json_schema`` = {"name": ..., "schema": {...}}: used as a strict structured-output
        schema by providers that support it; the others get plain JSON mode. Callers must
        validate the answer either way.
        """
        ...


class OpenAICompatibleProvider:
    """Provider for any API that implements OpenAI chat completions."""

    def __init__(
        self,
        name: str,
        api_key: str,
        model: str,
        base_url: str | None = None,
        supports_json_schema: bool = False,
        client: Any = None,
        sleep=asyncio.sleep,
        clock=time.monotonic,
    ):
        self.name = name
        self.model = model
        self.supports_json_schema = supports_json_schema
        self._client = client or (
            AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,  # our own loop decides what to retry
            )
            if api_key
            else None
        )
        self._sleep = sleep
        self._clock = clock
        self.down_until = 0.0
        self.down_reason: str | None = None

    @property
    def has_key(self) -> bool:
        return self._client is not None

    async def complete_json(
        self,
        system: str,
        prompt: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        try:
            return await self.call_json(system, prompt, max_tokens, json_schema)
        except ProviderError as e:
            logger.error(f"LLM request failed: {e}")
            return None

    async def call_json(
        self,
        system: str,
        prompt: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """Like complete_json, but raises ProviderError; stops retrying at ``deadline``
        (a ``clock()`` value)."""
        if self._client is None:
            raise ProviderError(self.name, "no_key")
        if self._clock() < self.down_until:
            raise ProviderError(self.name, "down", f"after {self.down_reason}")
        fmt: dict[str, Any] = {"type": "json_object"}
        if json_schema and self.supports_json_schema:
            fmt = {"type": "json_schema", "json_schema": {**json_schema, "strict": True}}
        try:
            return await self._attempts(system, prompt, max_tokens, fmt, deadline)
        except ProviderError as e:
            if e.kind != "bad_request" or fmt["type"] != "json_schema":
                raise
            logger.warning(f"{self.name}: schema rejected ({e}); retrying in JSON mode")
        return await self._attempts(system, prompt, max_tokens, {"type": "json_object"}, deadline)

    async def _attempts(self, system, prompt, max_tokens, fmt, deadline) -> dict[str, Any]:
        retries = max(0, settings.llm_max_retries)
        for attempt in range(retries + 1):
            timeout = settings.llm_timeout_seconds
            if deadline is not None:
                left = deadline - self._clock()
                if left < 1:
                    raise ProviderError(self.name, "budget", "no time left for this message")
                timeout = min(timeout, left)
            try:
                return await self._create(system, prompt, max_tokens, fmt, timeout)
            except OpenAIError as e:
                kind = classify(e)
                if kind in ACCOUNT_DOWN:
                    self.down_until = self._clock() + settings.llm_down_seconds
                    self.down_reason = kind
                if kind not in RETRYABLE or attempt == retries:
                    raise ProviderError(self.name, kind, str(e)[:300]) from e
                delay = min(0.5 * 2**attempt, 4.0)
                if deadline is not None and self._clock() + delay >= deadline:
                    raise ProviderError(self.name, kind, "no time left to retry") from e
                logger.warning(f"{self.name}: {kind}, retry {attempt + 1}/{retries} in {delay}s")
                await self._sleep(delay)
            except (json.JSONDecodeError, TypeError, IndexError, AttributeError) as e:
                raise ProviderError(self.name, "invalid_json", str(e)[:300]) from e
        raise AssertionError("unreachable")

    async def _create(self, system, prompt, max_tokens, fmt, request_timeout) -> dict[str, Any]:
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=settings.llm_temperature,
            max_tokens=max_tokens,
            response_format=fmt,
            timeout=request_timeout,  # the SDK's per-request timeout, capped by the budget
        )
        return json.loads(response.choices[0].message.content)


class ProviderChain:
    """One live-chat message's LLM access: each provider in order, within one time budget.

    A provider that fails is skipped for the rest of the message, so one message never
    waits on the same broken provider twice. When all have failed (or the budget is spent)
    ``complete_json`` returns None and the pipeline answers from the database only.
    ``calls`` records every attempt; ``name`` / ``model`` say who answered ("none" = nobody).
    """

    def __init__(self, providers: list, budget_seconds: float | None = None, clock=time.monotonic):
        self.providers = list(providers)
        self._clock = clock
        self.deadline = clock() + budget_seconds if budget_seconds else None
        self.calls: list[dict[str, Any]] = []
        self._failed: set[str] = set()

    def _answered(self, attr: str) -> str:
        done = [c[attr] for c in self.calls if c["ok"]]
        return "+".join(dict.fromkeys(done)) or "none"

    @property
    def name(self) -> str:
        return self._answered("provider")

    @property
    def model(self) -> str:
        return self._answered("model")

    async def complete_json(
        self,
        system: str,
        prompt: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        for p in self.providers:
            if p.name in self._failed:
                continue
            start = self._clock()
            try:
                if hasattr(p, "call_json"):
                    data = await p.call_json(system, prompt, max_tokens, json_schema, self.deadline)
                else:  # a plain LLMProvider: None means it failed
                    data = await p.complete_json(system, prompt, max_tokens, json_schema)
                    if data is None:
                        raise ProviderError(p.name, "unavailable")
            except ProviderError as e:
                self._failed.add(p.name)
                self._record(p, False, e.kind, start)
                logger.warning(f"LLM {e}; trying the next provider")
                continue
            self._record(p, True, None, start)
            return data
        return None

    def _record(self, p, ok: bool, error: str | None, start: float) -> None:
        self.calls.append(
            {"provider": p.name, "model": p.model, "ok": ok, "error": error,
             "seconds": round(self._clock() - start, 2)}
        )  # fmt: skip


class LLMClient:
    """Food-specific LLM tasks, independent of the provider behind them."""

    def __init__(self, provider: LLMProvider):
        self.provider = provider

    async def analyze_food_query(self, prompt: str) -> GPTAnalysisResponse | None:
        """Understand a food message: dish name, intent, modifications, ingredients."""
        data = await self.provider.complete_json(FOOD_ANALYSIS_SYSTEM, prompt, max_tokens=1000)
        return _validate(data, GPTAnalysisResponse, self.provider.name)

    async def estimate_calories(self, prompt: str) -> NutritionTotals | None:
        """Ask the model for calories directly (LLM-only baseline for comparison)."""
        data = await self.provider.complete_json(CALORIE_ESTIMATE_SYSTEM, prompt, max_tokens=200)
        return _validate(data, NutritionTotals, self.provider.name)


def _validate(data: dict[str, Any] | None, schema, provider_name: str):
    if data is None:
        return None
    try:
        return schema(**data)
    except ValidationError as e:
        logger.error(f"{provider_name} response did not match {schema.__name__}: {e}")
        return None


def build_provider(name: ProviderName) -> LLMProvider:
    """Create the provider configured in settings for the given name."""
    if name == "openai":
        return OpenAICompatibleProvider(
            "openai", settings.openai_api_key, settings.openai_model, supports_json_schema=True
        )
    if name == "deepseek":
        return OpenAICompatibleProvider(
            "deepseek",
            settings.deepseek_api_key,
            settings.deepseek_model,
            settings.deepseek_base_url,
        )
    raise ValueError(f"Unknown LLM provider: {name}")


def get_llm_client(name: ProviderName | None = None) -> LLMClient:
    """Shared client per provider; defaults to settings.llm_provider. One provider, no
    fallback (evaluation runs and the v1 pipeline)."""
    return _cached_client(name or settings.llm_provider)


@lru_cache
def _cached_client(name: ProviderName) -> LLMClient:
    return LLMClient(get_provider(name))


@lru_cache
def get_provider(name: ProviderName) -> LLMProvider:
    """One shared provider object per name, so a provider marked down stays down."""
    return build_provider(name)


def build_chat_chain() -> ProviderChain:
    """A new chain for one live-chat message: llm_provider, then llm_fallback_provider if
    it is a different provider with an API key set."""
    providers = [get_provider(settings.llm_provider)]
    fallback = (settings.llm_fallback_provider or "").strip().lower()
    if fallback and fallback != settings.llm_provider:
        p = get_provider(fallback)
        if getattr(p, "has_key", False):
            providers.append(p)
    return ProviderChain(providers, settings.llm_message_budget_seconds)
