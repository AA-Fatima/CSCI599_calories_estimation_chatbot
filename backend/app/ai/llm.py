"""LLM access behind one provider interface.

OpenAI and DeepSeek both expose the OpenAI chat completions API, so a single
async implementation serves both; they differ only in API key, model and base URL.
All calls use the shared settings: temperature, timeout, retries and JSON output.
"""

import json
from functools import lru_cache
from typing import Any, Literal, Protocol

from loguru import logger
from openai import AsyncOpenAI, BadRequestError, OpenAIError
from pydantic import ValidationError

from app.config import settings
from app.models.schemas import GPTAnalysisResponse, NutritionTotals

ProviderName = Literal["openai", "deepseek"]

FOOD_ANALYSIS_SYSTEM = "You are a food analysis assistant. Return only valid JSON."
CALORIE_ESTIMATE_SYSTEM = "You are a nutritionist. Return only valid JSON."


class LLMProvider(Protocol):
    """A chat model that answers with one JSON object."""

    name: str
    model: str
    supports_json_schema: bool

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
    ):
        self.name = name
        self.model = model
        self.supports_json_schema = supports_json_schema
        self._client = (
            AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
            if api_key
            else None
        )

    async def complete_json(
        self,
        system: str,
        prompt: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if self._client is None:
            logger.warning(f"{self.name}: no API key configured")
            return None
        fmt: dict[str, Any] = {"type": "json_object"}
        if json_schema and self.supports_json_schema:
            fmt = {"type": "json_schema", "json_schema": {**json_schema, "strict": True}}
        try:
            return await self._create(system, prompt, max_tokens, fmt)
        except BadRequestError as e:
            if fmt["type"] != "json_schema":
                logger.error(f"{self.name} request failed: {e}")
                return None
            logger.warning(f"{self.name}: schema rejected ({e}); retrying in JSON mode")
        except (OpenAIError, json.JSONDecodeError, TypeError) as e:
            logger.error(f"{self.name} request failed: {e}")
            return None
        try:
            return await self._create(system, prompt, max_tokens, {"type": "json_object"})
        except (OpenAIError, json.JSONDecodeError, TypeError) as e:
            logger.error(f"{self.name} request failed: {e}")
            return None

    async def _create(self, system: str, prompt: str, max_tokens: int, fmt: dict) -> dict:
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=settings.llm_temperature,
            max_tokens=max_tokens,
            response_format=fmt,
        )
        return json.loads(response.choices[0].message.content)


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
    """Shared client per provider; defaults to settings.llm_provider."""
    return _cached_client(name or settings.llm_provider)


@lru_cache
def _cached_client(name: ProviderName) -> LLMClient:
    return LLMClient(build_provider(name))
