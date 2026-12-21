"""Parse step: the LLM splits a message into food items (no database names, no calories).

OpenAI gets a strict JSON schema; DeepSeek only has JSON mode. Either way the answer is
validated with Pydantic, retried once if invalid, and None means "could not parse" (the
pipeline then falls back to the database only).
"""

from __future__ import annotations

from loguru import logger
from pydantic import ValidationError

from app.ai.llm import LLMProvider
from app.matching.prompts import PARSE_PROMPT, PARSE_SCHEMA, PARSE_SYSTEM, country_line
from app.matching.schemas import ParsedMessage


async def parse_message(
    provider: LLMProvider, message: str, country: str | None, attempts: int = 2
) -> ParsedMessage | None:
    prompt = PARSE_PROMPT.format(country_line=country_line(country), message=message)
    for attempt in range(1, attempts + 1):
        data = await provider.complete_json(PARSE_SYSTEM, prompt, 1200, PARSE_SCHEMA)
        if data is None:
            return None  # provider unavailable: retrying will not help
        try:
            return ParsedMessage.model_validate(data)
        except ValidationError as e:
            logger.warning(f"parse answer invalid (attempt {attempt}): {e}")
    return None
