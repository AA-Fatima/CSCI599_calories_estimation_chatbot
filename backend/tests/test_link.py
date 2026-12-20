"""Hybrid retrieval: RRF unit tests, and retrieval checks on the real database."""

import asyncio

import pytest

from app.matching.link import fuse


def test_fuse_sums_reciprocal_ranks():
    out = fuse({"a": [1, 2], "b": [2, 3]}, {"a": 1.0, "b": 1.0}, k=60)
    assert out[2][0] == pytest.approx(1 / 62 + 1 / 61)
    assert out[1][0] == pytest.approx(1 / 61)
    assert out[2][1] == {"a": 2, "b": 1}
    assert max(out, key=lambda i: out[i][0]) == 2  # in both lists beats first in one


def test_fuse_weights():
    out = fuse({"exact": [5], "vector": [6]}, {"exact": 3.0, "vector": 1.0}, k=60)
    assert out[5][0] > out[6][0]


def _retrieve(fn, *args):
    from app.database import AsyncSessionLocal, engine

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                return await fn(db, *args)
        finally:
            await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


@pytest.fixture(scope="module")
def has_data():
    from sqlalchemy import text

    async def count(db):
        return (
            await db.execute(text("SELECT count(*) FROM dishes WHERE name_norm IS NOT NULL"))
        ).scalar()

    if not _retrieve(count):
        pytest.skip("no seeded dishes: run python -m app.seed")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Shawarma", "dish:shawarma|Egypt"),  # casing no longer matters (exact hit)
        ("tabouli", "dish:tabbouleh|Lebanon"),  # typo via trigram
        ("koshari", "dish:koshari|Egypt"),  # other countries are not filtered out
    ],
)
def test_top1(has_data, query, expected):
    from app.matching.link import retrieve_dishes

    cands = _retrieve(retrieve_dishes, query, "Lebanon", 5)
    assert cands[0].key == expected, [c.key for c in cands]


def test_partial_name_in_top5(has_data):
    """Root cause found in the probe: 'chicken shawarma wrap' was not in the top 6."""
    from app.matching.link import retrieve_dishes

    keys = [c.key for c in _retrieve(retrieve_dishes, "shawarma", "Lebanon", 5)]
    assert "dish:chicken shawarma wrap|Lebanon" in keys, keys


def test_dev_recall_at_5_floor(has_data):
    """Regression guard: raw-query hybrid Recall@5 on dev single-item cases.
    Measured 0.475 on 21 Dec 2026 (vector-only: 0.254). Raise the floor as it improves."""
    from app.evaluation.matching import load_cases
    from app.matching.link import retrieve

    cases = [
        c for c in load_cases("dev") if len(c["items"]) == 1 and c["items"][0]["outcome"] == "match"
    ]

    async def recall(db):
        hits = 0
        for c in cases:
            keys = {x.key for x in await retrieve(db, c["query"], c["country"], 5)}
            hits += bool(keys & set(c["items"][0]["accept"]))
        return hits / len(cases)

    assert _retrieve(recall) >= 0.45
