"""OpenAI GPT client (async)."""
import json
from typing import Any, Optional

from loguru import logger
from openai import AsyncOpenAI, OpenAIError
from pydantic import ValidationError

from app.config import settings
from app.models.schemas import GPTAnalysisResponse, NutritionTotals


class GPTClient:
    """Async client for the OpenAI chat completions API."""

    def __init__(self):
        self.model = settings.openai_model
        self.client = (
            AsyncOpenAI(
                api_key=settings.openai_api_key,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
            if settings.openai_api_key
            else None
        )

    async def _complete_json(self, system: str, prompt: str, max_tokens: int) -> Optional[dict[str, Any]]:
        """Send one chat request in JSON mode and return the parsed object, or None on failure."""
        if not self.client:
            return None
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                temperature=settings.llm_temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            return json.loads(response.choices[0].message.content)
        except (OpenAIError, json.JSONDecodeError, TypeError) as e:
            logger.error(f"GPT request failed: {e}")
            return None

    async def analyze_food_query(self, prompt: str) -> Optional[GPTAnalysisResponse]:
        """Analyze a food query; returns the parsed analysis or None if the API fails."""
        data = await self._complete_json(
            "You are a food analysis assistant. Return only valid JSON.", prompt, max_tokens=1000
        )
        if data is None:
            return None
        try:
            return GPTAnalysisResponse(**data)
        except ValidationError as e:
            logger.error(f"GPT analysis response did not match schema: {e}")
            return None

    async def estimate_calories(self, prompt: str) -> Optional[NutritionTotals]:
        """Estimate calories directly with GPT (baseline for comparison)."""
        data = await self._complete_json(
            "You are a nutritionist. Return only valid JSON.", prompt, max_tokens=200
        )
        if data is None:
            return None
        try:
            return NutritionTotals(**data)
        except ValidationError as e:
            logger.error(f"GPT calorie estimate did not match schema: {e}")
            return None


# Global instance
gpt_client = GPTClient()
