"""Embedding model comparison, retrieval only (no LLM), on the dev split.

One model per run (one process), so only one model is ever in memory:

    python -m app.evaluation.compare_embeddings --model paraphrase-multilingual-MiniLM-L12-v2
    python -m app.evaluation.compare_embeddings --model intfloat/multilingual-e5-small --e5
    python -m app.evaluation.compare_embeddings --model intfloat/multilingual-e5-base --e5

Each run embeds the same texts the seed embeds (normalized dish names, USDA descriptions
and approved aliases) into its own comparison table ``emb_cmp_<model>``, frees the model,
then scores the dev cases with that table. The live embeddings (dishes, usda_foods,
aliases) are never read for vectors nor written. The table is dropped at the end unless
``--keep``. e5 models get the "query: " / "passage: " prefixes (``--e5``).

Metrics (raw user query, no LLM):
- hybrid top-1: ``case_accuracy_strict`` of the hybrid retrieval's top-1 (exact + trigram
  + this model's vectors, fused with RRF, same config as the live app);
- hybrid Recall@5 over single-item "match" cases;
- vector-only Recall@5: this model's nearest names / aliases alone (dishes and USDA
  interleaved, like the ``vector`` baseline, but aliases included as in the hybrid).

One row per run is appended to data/eval/results/embedding_comparison.csv; per-case top-5
lists go to data/eval/results/<run>.json. The dev split only: the test split is never used.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gc
import json
import re
import time
from dataclasses import asdict
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy import text

from app.evaluation.matching import (
    Prediction,
    PredItem,
    dish_key,
    load_cases,
    load_families,
    load_family_defaults,
    score_case,
    summarize,
    usda_key,
)
from app.evaluation.run_matching import RESULTS_DIR, _git_commit, _match_owner, eval_data_sha
from app.matching.link import _vec, retrieve
from app.matching.normalize import normalize

CSV_PATH = RESULTS_DIR / "embedding_comparison.csv"
FIELDS = [
    "run", "date", "git_commit", "model", "prefixes", "dim", "split", "cases",
    "hybrid_top1_strict", "strict_cases", "hybrid_recall_at_5", "vector_recall_at_5",
    "vector_top1_strict", "recall_cases", "passages", "embed_seconds", "eval_seconds",
    "eval_data_sha",
]  # fmt: skip
TOP_K = 5

# The texts the seed embeds, read from the normalized columns. Same rows as the live
# vector search: only rows that have an embedding there, only approved aliases.
PASSAGES_SQL = """
    SELECT 'dish', id, name_norm FROM dishes WHERE embedding IS NOT NULL AND name_norm <> ''
    UNION ALL
    SELECT 'dish', dish_id, alias_norm FROM dish_aliases
      WHERE status = 'approved' AND embedding IS NOT NULL
    UNION ALL
    SELECT 'usda', fdc_id, description_norm FROM usda_foods
      WHERE embedding IS NOT NULL AND description_norm <> ''
    UNION ALL
    SELECT 'usda', fdc_id, alias_norm FROM usda_aliases
      WHERE status = 'approved' AND embedding IS NOT NULL
"""


def table_name(model: str) -> str:
    return "emb_cmp_" + re.sub(r"[^a-z0-9]+", "_", model.lower().split("/")[-1]).strip("_")


def _encode(model: str, passages: list[str], queries: list[str], e5: bool, batch: int):
    """Load the model, embed everything, free the model. Returns (passages, queries, dim)."""
    from sentence_transformers import SentenceTransformer

    m = SentenceTransformer(model, device="cpu")
    try:
        p_pre, q_pre = ("passage: ", "query: ") if e5 else ("", "")
        kw = dict(convert_to_numpy=True, normalize_embeddings=True, batch_size=batch)
        p = m.encode([p_pre + t for t in passages], show_progress_bar=True, **kw)
        q = m.encode([q_pre + t for t in queries], show_progress_bar=False, **kw)
        return p.tolist(), q.tolist(), int(p.shape[1])
    finally:
        del m
        gc.collect()


async def _vector_only(db, table: str, emb: list[float]) -> tuple[list[str], PredItem]:
    """Nearest dishes and USDA foods by this model's vectors alone."""
    e = _vec(emb)
    dishes = (
        await db.execute(
            text(
                f"""SELECT d.dish_name, d.country, t.dist FROM (
                      SELECT ref_id, min(embedding <=> CAST(:e AS vector)) AS dist FROM {table}
                      WHERE kind = 'dish' GROUP BY ref_id ORDER BY dist, ref_id LIMIT :k
                    ) t JOIN dishes d ON d.id = t.ref_id ORDER BY t.dist, d.id"""
            ),
            {"e": e, "k": TOP_K},
        )
    ).all()
    usda = (
        await db.execute(
            text(
                f"""SELECT ref_id, min(embedding <=> CAST(:e AS vector)) AS dist FROM {table}
                    WHERE kind = 'usda' GROUP BY ref_id ORDER BY dist, ref_id LIMIT :k"""
            ),
            {"e": e, "k": TOP_K},
        )
    ).all()
    dkeys = [dish_key(n, c) for n, c, _ in dishes]
    ukeys = [usda_key(i) for i, _ in usda]
    cands = [c for pair in zip(dkeys, ukeys, strict=False) for c in pair][:TOP_K]
    if usda and (not dishes or usda[0][1] < dishes[0][2]):
        top = PredItem(kind="usda", key=ukeys[0])
    else:
        top = PredItem(kind="dish", key=dkeys[0]) if dkeys else PredItem("none")
    return cands, top


async def run(args: argparse.Namespace) -> dict:
    from app.database import AsyncSessionLocal, engine

    table = table_name(args.model)
    cases = load_cases("dev")
    families, defaults = load_families(), load_family_defaults()

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(PASSAGES_SQL))).all()
    logger.info(f"{args.model}: {len(rows)} passages, {len(cases)} dev queries")

    t0 = time.monotonic()
    p_emb, q_emb, dim = await asyncio.to_thread(
        _encode, args.model, [r[2] for r in rows], [normalize(c["query"]) for c in cases],
        args.e5, args.batch,
    )  # fmt: skip
    embed_seconds = round(time.monotonic() - t0, 1)

    async with AsyncSessionLocal() as db:
        await db.execute(text(f"DROP TABLE IF EXISTS {table}"))
        await db.execute(
            text(f"CREATE TABLE {table} (kind text NOT NULL, ref_id int NOT NULL, "
                 f"embedding vector({dim}) NOT NULL)")
        )  # fmt: skip
        stmt = text(f"INSERT INTO {table} VALUES (:k, :i, CAST(:e AS vector))")
        for start in range(0, len(rows), 1000):
            chunk = zip(rows[start : start + 1000], p_emb[start : start + 1000], strict=True)
            await db.execute(stmt, [{"k": r[0], "i": r[1], "e": _vec(e)} for r, e in chunk])
        await db.commit()
    del p_emb
    gc.collect()

    t1 = time.monotonic()
    hybrid, vector, per_case = [], [], []
    try:
        for case, emb in zip(cases, q_emb, strict=True):
            async with AsyncSessionLocal() as db:
                try:
                    cands = await retrieve(db, case["query"], case["country"], k=TOP_K,
                                           embedding=emb, vector_table=table)  # fmt: skip
                    vcands, vtop = await _vector_only(db, table, emb)
                finally:
                    await db.rollback()
            top = [PredItem(kind=cands[0].kind, key=cands[0].key)] if cands else [PredItem("none")]
            keys = [c.key for c in cands]
            hybrid.append(score_case(case, Prediction(top, keys), families, defaults=defaults))
            vector.append(score_case(case, Prediction([vtop], vcands), families,
                                     defaults=defaults))  # fmt: skip
            per_case.append({"id": case["id"], "query": case["query"], "hybrid_top5": keys,
                             "vector_top5": vcands, "hybrid_ok": hybrid[-1].case_correct})  # fmt: skip
    finally:
        if not args.keep:
            async with AsyncSessionLocal() as db:
                await db.execute(text(f"DROP TABLE IF EXISTS {table}"))
                await db.commit()
        await engine.dispose()

    h, v = summarize(hybrid)["overall"], summarize(vector)["overall"]
    now = datetime.now(UTC)
    run_id = f"{now:%Y-%m-%d_%H%M%S}_embcmp_{table.removeprefix('emb_cmp_')}_dev"
    row = {
        "run": run_id,
        "date": now.isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "model": args.model,
        "prefixes": "query:/passage:" if args.e5 else "none",
        "dim": dim,
        "split": "dev",
        "cases": len(cases),
        "hybrid_top1_strict": h["case_accuracy_strict"],
        "strict_cases": h["strict_cases"],
        "hybrid_recall_at_5": h["recall_at_5"],
        "vector_recall_at_5": v["recall_at_5"],
        "vector_top1_strict": v["case_accuracy_strict"],
        "recall_cases": h["recall_cases"],
        "passages": len(rows),
        "embed_seconds": embed_seconds,
        "eval_seconds": round(time.monotonic() - t1, 1),
        "eval_data_sha": eval_data_sha(),
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    detail = RESULTS_DIR / f"{run_id}.json"
    detail.write_text(
        json.dumps({**row, "hybrid_cases": [asdict(s) for s in hybrid], "per_case": per_case},
                   ensure_ascii=False, indent=1, default=str) + "\n",
        encoding="utf-8",
    )  # fmt: skip
    _match_owner(detail)
    new = not CSV_PATH.exists()
    with CSV_PATH.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    _match_owner(CSV_PATH)
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True, help="sentence-transformers model name")
    ap.add_argument("--e5", action="store_true", help='add "query: " / "passage: " prefixes')
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--keep", action="store_true", help="keep the comparison table")
    row = asyncio.run(run(ap.parse_args()))
    logger.success(json.dumps(row, indent=1))


if __name__ == "__main__":
    main()
