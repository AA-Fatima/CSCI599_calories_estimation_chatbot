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


def test_comparison_table_matches_live_vectors(has_data):
    """The embedding comparison's table path ranks like the live path when the table holds
    the live vectors (a temporary copy, gone with the rollback)."""
    from sqlalchemy import text

    from app.matching.link import encode_query, retrieve

    async def go(db):
        try:
            await db.execute(
                text(
                    """CREATE TEMP TABLE emb_cmp_test ON COMMIT DROP AS
                       SELECT 'dish' AS kind, id AS ref_id, embedding FROM dishes
                         WHERE embedding IS NOT NULL
                       UNION ALL SELECT 'dish', dish_id, embedding FROM dish_aliases
                         WHERE status = 'approved' AND embedding IS NOT NULL
                       UNION ALL SELECT 'usda', fdc_id, embedding FROM usda_foods
                         WHERE embedding IS NOT NULL
                       UNION ALL SELECT 'usda', fdc_id, embedding FROM usda_aliases
                         WHERE status = 'approved' AND embedding IS NOT NULL"""
                )
            )
            out = []
            for q in ("tabouli", "grilled chicken", "kebbe"):
                emb = await encode_query(q)
                live = await retrieve(db, q, "Lebanon", 5, embedding=emb)
                table = await retrieve(db, q, "Lebanon", 5, embedding=emb,
                                       vector_table="emb_cmp_test")  # fmt: skip
                out.append(([c.key for c in live][:3], [c.key for c in table][:3]))
            return out
        finally:
            await db.rollback()

    for live, table in _retrieve(go):
        assert live == table


def test_vector_table_name_is_checked():
    from app.matching.link import _vector_from

    with pytest.raises(ValueError):
        _vector_from("dishes; DROP TABLE dishes", "dish")


def test_comparison_table_names():
    from app.evaluation.compare_embeddings import table_name

    assert table_name("intfloat/multilingual-e5-small") == "emb_cmp_multilingual_e5_small"
    assert table_name("paraphrase-multilingual-MiniLM-L12-v2") == (
        "emb_cmp_paraphrase_multilingual_minilm_l12_v2"
    )
