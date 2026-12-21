"""Systems that the matching evaluation can run.

Each system turns (query, country) into a Prediction. Every case runs in its own
database transaction that is rolled back, so an evaluation never writes sessions,
history or missing dishes.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import Protocol
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.evaluation.matching import Prediction, PredItem, dish_key, usda_key
from app.models.database import Dish, USDAFood

TOP_K = 5


class System(Protocol):
    name: str

    def describe(self) -> dict:
        """Provider, model and settings recorded with every result."""
        ...

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction: ...


async def _encode(text: str) -> list[float]:
    from app.services.embedding import embedding_service

    return await asyncio.to_thread(embedding_service.encode, text)


async def top_dishes(db: AsyncSession, embedding: list[float], k: int = TOP_K) -> list[str]:
    rows = await db.execute(
        select(Dish.dish_name, Dish.country)
        .where(Dish.embedding.is_not(None))
        .order_by(Dish.embedding.cosine_distance(embedding))
        .limit(k)
    )
    return [dish_key(n, c) for n, c in rows.all()]


async def top_usda(db: AsyncSession, embedding: list[float], k: int = TOP_K) -> list[str]:
    rows = await db.execute(
        select(USDAFood.fdc_id)
        .where(USDAFood.embedding.is_not(None))
        .order_by(USDAFood.embedding.cosine_distance(embedding))
        .limit(k)
    )
    return [usda_key(i) for (i,) in rows.all()]


class VectorBaseline:
    """No LLM: embed the raw query (normalized) and take the nearest dish or USDA food.

    A retrieval-only floor for the new hybrid retrieval. It always returns one item,
    so it cannot handle several foods, families or "not in the database".
    """

    name = "vector"

    def describe(self) -> dict:
        from app.config import settings

        return {"provider": "none", "model": "none", "embedding_model": settings.embedding_model}

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction:
        emb = await _encode(query)  # normalized by the embedding service
        dishes = await top_dishes(db, emb)
        usda = await top_usda(db, emb)
        # Nearest overall: compare the best dish and the best USDA food by distance.
        best_dish = await db.scalar(
            select(Dish.embedding.cosine_distance(emb))
            .where(Dish.embedding.is_not(None))
            .order_by(Dish.embedding.cosine_distance(emb))
            .limit(1)
        )
        best_usda = await db.scalar(
            select(USDAFood.embedding.cosine_distance(emb))
            .where(USDAFood.embedding.is_not(None))
            .order_by(USDAFood.embedding.cosine_distance(emb))
            .limit(1)
        )
        if best_usda is not None and (best_dish is None or best_usda < best_dish):
            top = PredItem(kind="usda", key=usda[0])
        else:
            top = PredItem(kind="dish", key=dishes[0])
        # Candidates: interleave dishes and USDA so Recall@5 sees both kinds.
        cands = [c for pair in zip(dishes, usda, strict=False) for c in pair][:TOP_K]
        return Prediction(
            items=[top],
            candidates=cands,
            trace={
                "dish_top5": dishes,
                "usda_top5": usda,
                "dish_dist": best_dish,
                "usda_dist": best_usda,
            },
        )


class CurrentPipeline:
    """The existing chat pipeline (services/chat_service.py), unchanged.

    It returns one food per message. The dish it used is recorded by wrapping the
    repository search, because the response carries the name but not the country.
    """

    name = "current"

    def __init__(self, provider: str | None = None):
        from app.config import settings

        self.provider = provider or settings.llm_provider

    def describe(self) -> dict:
        from app.ai.llm import get_llm_client
        from app.config import settings

        client = get_llm_client(self.provider)
        return {
            "provider": client.provider.name,
            "model": client.provider.model,
            "temperature": settings.llm_temperature,
            "embedding_model": settings.embedding_model,
        }

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction:
        from app.models.schemas import ChatRequest
        from app.services.chat_service import chat_service

        rec: dict = {"llm": None, "dish": None}
        with _recording(rec, self.provider):
            try:
                resp = await chat_service.process_message(
                    ChatRequest(message=query, country=country), db
                )
            except Exception as e:  # noqa: BLE001 - a crash is a result to record
                return Prediction(
                    items=[PredItem(kind="error", label=repr(e)[:300])], trace={"llm": rec["llm"]}
                )

        llm = rec["llm"]
        trace = {
            "llm": llm.model_dump() if llm else None,
            "response_dish": resp.dish_name,
            "source": resp.source,
        }

        if resp.dish_name == "Error":
            item = PredItem(kind="none", label=resp.message)
        elif resp.source == "ai_estimated":
            item = PredItem(kind="estimated", label=resp.dish_name)
        elif rec["dish"] is not None and rec["dish"].dish_name == resp.dish_name:
            d = rec["dish"]
            item = PredItem(kind="dish", key=dish_key(d.dish_name, d.country), label=d.dish_name)
        elif len(resp.ingredients) == 1 and resp.ingredients[0].usda_fdc_id:
            item = PredItem(
                kind="usda", key=usda_key(resp.ingredients[0].usda_fdc_id), label=resp.dish_name
            )
        else:
            item = PredItem(kind="none", label=f"unrecognized response: {resp.dish_name}")

        # Recall@5 over what the pipeline embeds: the LLM's dish name (or ingredient name).
        candidates: list[str] = []
        if llm is not None:
            if llm.is_single_ingredient and llm.ingredients_breakdown:
                candidates = await top_usda(db, await _encode(llm.ingredients_breakdown[0].name))
            else:
                candidates = await top_dishes(db, await _encode(llm.dish_name))
        trace["candidates_from"] = "llm" if llm else None
        return Prediction(items=[item], candidates=candidates, trace=trace)


@contextmanager
def _recording(rec: dict, provider: str):
    """Record the LLM analysis and the dish found by the repository search."""
    from app.ai.llm import LLMClient, get_llm_client
    from app.repositories.dishes import DishesRepository

    client = get_llm_client(provider)
    orig_analyze = LLMClient.analyze_food_query
    orig_search = DishesRepository.search_with_country_priority

    async def analyze(self, prompt):
        result = await orig_analyze(client, prompt)
        rec["llm"] = result
        return result

    async def search(self, *args, **kwargs):
        result = await orig_search(self, *args, **kwargs)
        rec["dish"] = result.dish if result else None
        return result

    with (
        patch.object(LLMClient, "analyze_food_query", analyze),
        patch.object(DishesRepository, "search_with_country_priority", search),
    ):
        yield


class HybridBaseline:
    """No LLM: hybrid retrieval (app/matching/link.py) on the raw query, top-1 overall.

    Directly comparable with ``vector``: same input, better retrieval. One item only.
    """

    name = "hybrid"

    def describe(self) -> dict:
        from app.config import settings
        from app.matching.link import DEFAULT_CONFIG

        return {
            "provider": "none",
            "model": "none",
            "embedding_model": settings.embedding_model,
            "retrieval": DEFAULT_CONFIG.__dict__,
        }

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction:
        from app.matching.link import retrieve

        cands = await retrieve(db, query, country, k=TOP_K)
        items = [PredItem(kind=cands[0].kind, key=cands[0].key)] if cands else [PredItem("none")]
        return Prediction(
            items=items,
            candidates=[c.key for c in cands],
            trace={"top5": [(c.key, round(c.score, 4), c.ranks) for c in cands]},
        )


class LLMHybrid:
    """The current pipeline's LLM analysis (same prompt), then hybrid retrieval on the
    LLM's dish name (or ingredient name) and its top-1, with no thresholds.

    Isolates what the retrieval adds before the new pipeline (parse + select) exists. Never
    answers "not in the DB", so it is meant for the strict metrics.
    """

    name = "llm_hybrid"

    def __init__(self, provider: str | None = None):
        from app.config import settings

        self.provider = provider or settings.llm_provider

    def describe(self) -> dict:
        info = CurrentPipeline(self.provider).describe()
        info.update(HybridBaseline().describe() | {k: info[k] for k in ("provider", "model")})
        return info

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction:
        from app.ai.llm import get_llm_client
        from app.ai.prompts import build_food_analysis_prompt
        from app.matching.link import retrieve_dishes, retrieve_usda

        prompt = build_food_analysis_prompt(
            user_message=query, selected_country=country, conversation_history=[]
        )
        llm = await get_llm_client(self.provider).analyze_food_query(prompt)
        if llm is None:
            return Prediction(items=[PredItem(kind="error", label="no LLM answer")])
        if llm.is_single_ingredient and llm.ingredients_breakdown:
            name = llm.ingredients_breakdown[0].name
            cands = await retrieve_usda(db, name, k=TOP_K)
        else:
            name = llm.dish_name
            cands = await retrieve_dishes(db, name, country, k=TOP_K)
        items = (
            [PredItem(kind=cands[0].kind, key=cands[0].key, label=name)]
            if cands
            else [PredItem("none", label=name)]
        )
        return Prediction(
            items=items,
            candidates=[c.key for c in cands],
            trace={
                "llm": llm.model_dump(),
                "top5": [(c.key, round(c.score, 4), c.ranks) for c in cands],
            },
        )


class PipelineV2:
    """The new pipeline (app/matching/pipeline.py): parse -> family / exact / select ->
    recipe fallback. Item mapping: matched dish / USDA -> its key, estimated -> estimated,
    ask -> ask (with the family when it asks about one), error -> error."""

    name = "v2"

    def __init__(self, provider: str | None = None):
        from app.config import settings

        self.provider = provider or settings.llm_provider

    def describe(self) -> dict:
        from dataclasses import asdict

        from app.matching.link import DEFAULT_CONFIG

        return CurrentPipeline(self.provider).describe() | {"retrieval": asdict(DEFAULT_CONFIG)}

    async def predict(self, query: str, country: str, db: AsyncSession) -> Prediction:
        from app.ai.llm import get_llm_client
        from app.matching.pipeline import Pipeline

        a = await Pipeline(get_llm_client(self.provider).provider).analyze(db, query, country)
        items = []
        for i in a.items:
            if i.status == "matched" and i.source == "dish":
                items.append(PredItem("dish", dish_key(i.matched_name, i.country), label=i.text))
            elif i.status == "matched":
                items.append(PredItem("usda", usda_key(int(i.match_id[1:])), label=i.text))
            elif i.status == "estimated":
                items.append(PredItem("estimated", label=i.text))
            elif i.status == "ask":
                items.append(PredItem("ask", family=i.family, label=i.text))
            else:
                items.append(PredItem("error", label=i.text))
        if a.status == "not_food":
            items = [PredItem("none", label="not food")]
        trace = a.trace | {
            "items": [
                {k: v for k, v in i.model_dump().items() if k not in ("ingredients", "totals")}
                | {"kcal": i.totals.calories if i.totals else None}
                for i in a.items
            ],
            "parse_failed": a.parse_failed,
        }
        return Prediction(items=items, candidates=a.candidates[:TOP_K], trace=trace)


SYSTEMS = {
    "current": CurrentPipeline,
    "v2": PipelineV2,
    "vector": VectorBaseline,
    "hybrid": HybridBaseline,
    "llm_hybrid": LLMHybrid,
}
