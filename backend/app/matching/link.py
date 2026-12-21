"""Hybrid retrieval: find candidate dishes / USDA foods for one food name.

Signals, each giving its own ranking:

- exact: the normalized name, or an approved alias, equals the normalized query
- trigram (pg_trgm): max(similarity, word_similarity) on names and approved aliases, so
  typos ("tabouli") and partial names ("shawarma" in "chicken shawarma wrap") both score;
  ties are broken by full similarity, which favours shorter, plainer names
- vector: cosine distance between embeddings of the query and of names / aliases

The rankings are fused with reciprocal rank fusion (RRF): score = sum w / (K + rank).
The user's country adds a boost to dishes of that country; it never filters, so a
Lebanese user still finds koshari. The country always comes from the caller (the user's
choice), never from code.

This step only *retrieves*. Choosing one candidate (or "not found" / "ambiguous") and
family resolution come later in the pipeline.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.normalize import normalize


@dataclass(frozen=True)
class RetrievalConfig:
    """Tuned on the dev split only (coarse grid, 21 Dec 2026: top-1 was flat; min_trigram 0.2
    and country_boost 1.0 gave the best Recall@5)."""

    rrf_k: int = 60
    pool: int = 20  # candidates taken from each signal
    min_trigram: float = 0.2  # trigram scores below this are not a signal
    w_exact: float = 3.0
    w_trigram: float = 1.0
    w_vector: float = 1.0
    country_boost: float = 1.0  # in units of one first-rank vote, 1 / (K + 1)


DEFAULT_CONFIG = RetrievalConfig()


@dataclass
class Candidate:
    kind: Literal["dish", "usda"]
    id: int  # dishes.id or usda fdc_id
    name: str
    country: str | None = None
    score: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)  # signal -> rank (1 = best)

    @property
    def key(self) -> str:
        if self.kind == "dish":
            return f"dish:{self.name}|{self.country}"
        return f"usda:{self.id}"


def fuse(
    rankings: dict[str, list[int]], weights: dict[str, float], k: int
) -> dict[int, tuple[float, dict[str, int]]]:
    """Reciprocal rank fusion. ``rankings``: signal -> ids, best first (ties: same list
    position order). Returns id -> (score, {signal: rank})."""
    out: dict[int, tuple[float, dict[str, int]]] = {}
    for signal, ids in rankings.items():
        w = weights.get(signal, 1.0)
        for rank, item_id in enumerate(ids, 1):
            score, ranks = out.get(item_id, (0.0, {}))
            ranks[signal] = rank
            out[item_id] = (score + w / (k + rank), ranks)
    return out


async def encode_query(q: str) -> list[float]:
    from app.services.embedding import embedding_service

    return await asyncio.to_thread(embedding_service.encode, q)


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def _vector_from(table: str, kind: str) -> str:
    """Vector ranking from a comparison table (kind, ref_id, embedding): one row per name or
    approved alias, exact search (no index). Used only by the embedding comparison, so the
    live embeddings are never touched."""
    if not re.fullmatch(r"[a-z_][a-z0-9_.]*", table):
        raise ValueError(f"bad table name: {table!r}")
    return f"""SELECT ref_id, min(embedding <=> CAST(:e AS vector)) AS d FROM {table}
               WHERE kind = '{kind}' GROUP BY ref_id ORDER BY d, ref_id LIMIT :n"""


async def retrieve_dishes(
    db: AsyncSession,
    query: str,
    country: str | None,
    k: int = 10,
    cfg: RetrievalConfig = DEFAULT_CONFIG,
    embedding: list[float] | None = None,
    vector_table: str | None = None,
) -> list[Candidate]:
    q = normalize(query)
    if not q:
        return []
    emb = _vec(embedding if embedding is not None else await encode_query(q))
    p = {"q": q, "n": cfg.pool, "t": cfg.min_trigram, "e": emb}

    exact = await db.execute(
        text(
            """SELECT id FROM dishes WHERE name_norm = :q
               UNION SELECT dish_id FROM dish_aliases WHERE status = 'approved' AND alias_norm = :q"""
        ),
        p,
    )
    trigram = await db.execute(
        text(
            """SELECT id, max(s) AS s, max(sim) AS sim FROM (
                 SELECT id, GREATEST(similarity(name_norm, :q), word_similarity(:q, name_norm)) AS s,
                        similarity(name_norm, :q) AS sim
                 FROM dishes WHERE name_norm IS NOT NULL
                 UNION ALL
                 SELECT dish_id, GREATEST(similarity(alias_norm, :q), word_similarity(:q, alias_norm)),
                        similarity(alias_norm, :q)
                 FROM dish_aliases WHERE status = 'approved'
               ) t WHERE s >= :t GROUP BY id ORDER BY s DESC, sim DESC, id LIMIT :n"""
        ),
        p,
    )
    vector = await db.execute(
        text(
            _vector_from(vector_table, "dish")
            if vector_table
            else """SELECT id, min(d) AS d FROM (
                 (SELECT id, embedding <=> CAST(:e AS vector) AS d FROM dishes
                  WHERE embedding IS NOT NULL ORDER BY d LIMIT :n)
                 UNION ALL
                 (SELECT dish_id, embedding <=> CAST(:e AS vector) FROM dish_aliases
                  WHERE status = 'approved' AND embedding IS NOT NULL ORDER BY 2 LIMIT :n)
               ) t GROUP BY id ORDER BY d, id LIMIT :n"""
        ),
        p,
    )
    rankings = {
        "exact": sorted(r[0] for r in exact.all()),
        "trigram": [r[0] for r in trigram.all()],
        "vector": [r[0] for r in vector.all()],
    }
    fused = fuse(
        rankings,
        {"exact": cfg.w_exact, "trigram": cfg.w_trigram, "vector": cfg.w_vector},
        cfg.rrf_k,
    )
    if not fused:
        return []
    rows = await db.execute(
        text("SELECT id, dish_name, country FROM dishes WHERE id = ANY(:ids)"),
        {"ids": list(fused)},
    )
    boost = cfg.country_boost / (cfg.rrf_k + 1)
    cands = []
    for dish_id, name, dish_country in rows.all():
        score, ranks = fused[dish_id]
        if country and dish_country.lower() == country.lower():
            score += boost
        cands.append(Candidate("dish", dish_id, name, dish_country, score, ranks))
    cands.sort(key=lambda c: (-c.score, c.id))
    return cands[:k]


async def retrieve_usda(
    db: AsyncSession,
    query: str,
    k: int = 10,
    cfg: RetrievalConfig = DEFAULT_CONFIG,
    embedding: list[float] | None = None,
    vector_table: str | None = None,
) -> list[Candidate]:
    q = normalize(query)
    if not q:
        return []
    emb = _vec(embedding if embedding is not None else await encode_query(q))
    p = {"q": q, "n": cfg.pool, "t": cfg.min_trigram, "e": emb}

    exact = await db.execute(
        text(
            """SELECT fdc_id FROM usda_foods WHERE description_norm = :q
               UNION SELECT fdc_id FROM usda_aliases WHERE status = 'approved' AND alias_norm = :q"""
        ),
        p,
    )
    # The % and <% operators use the GIN trigram index (8k rows).
    trigram = await db.execute(
        text(
            """SELECT fdc_id, max(s) AS s, max(sim) AS sim FROM (
                 SELECT fdc_id, GREATEST(similarity(description_norm, :q),
                                         word_similarity(:q, description_norm)) AS s,
                        similarity(description_norm, :q) AS sim
                 FROM usda_foods WHERE description_norm % :q OR :q <% description_norm
                 UNION ALL
                 SELECT fdc_id, GREATEST(similarity(alias_norm, :q), word_similarity(:q, alias_norm)),
                        similarity(alias_norm, :q)
                 FROM usda_aliases WHERE status = 'approved'
               ) t WHERE s >= :t GROUP BY fdc_id ORDER BY s DESC, sim DESC, fdc_id LIMIT :n"""
        ),
        p,
    )
    vector = await db.execute(
        text(
            _vector_from(vector_table, "usda")
            if vector_table
            else """SELECT fdc_id, min(d) AS d FROM (
                 (SELECT fdc_id, embedding <=> CAST(:e AS vector) AS d FROM usda_foods
                  WHERE embedding IS NOT NULL ORDER BY d LIMIT :n)
                 UNION ALL
                 (SELECT fdc_id, embedding <=> CAST(:e AS vector) FROM usda_aliases
                  WHERE status = 'approved' AND embedding IS NOT NULL ORDER BY 2 LIMIT :n)
               ) t GROUP BY fdc_id ORDER BY d, fdc_id LIMIT :n"""
        ),
        p,
    )
    rankings = {
        "exact": sorted(r[0] for r in exact.all()),
        "trigram": [r[0] for r in trigram.all()],
        "vector": [r[0] for r in vector.all()],
    }
    fused = fuse(
        rankings,
        {"exact": cfg.w_exact, "trigram": cfg.w_trigram, "vector": cfg.w_vector},
        cfg.rrf_k,
    )
    if not fused:
        return []
    rows = await db.execute(
        text("SELECT fdc_id, description FROM usda_foods WHERE fdc_id = ANY(:ids)"),
        {"ids": list(fused)},
    )
    cands = [Candidate("usda", fdc, desc, None, *fused[fdc]) for fdc, desc in rows.all()]
    cands.sort(key=lambda c: (-c.score, c.id))
    return cands[:k]


async def retrieve(
    db: AsyncSession,
    query: str,
    country: str | None,
    k: int = 10,
    cfg: RetrievalConfig = DEFAULT_CONFIG,
    embedding: list[float] | None = None,
    vector_table: str | None = None,
) -> list[Candidate]:
    """Dishes and USDA foods in one list, by fused score (dishes first on ties).

    ``embedding`` + ``vector_table``: a query embedding and comparison table from another
    model (embedding comparison only); by default the live model and tables."""
    if not normalize(query):
        return []
    emb = embedding if embedding is not None else await encode_query(normalize(query))
    dishes = await retrieve_dishes(db, query, country, k, cfg, emb, vector_table)
    usda = await retrieve_usda(db, query, k, cfg, emb, vector_table)
    both = sorted(dishes + usda, key=lambda c: (-c.score, c.kind != "dish"))
    return both[:k]
