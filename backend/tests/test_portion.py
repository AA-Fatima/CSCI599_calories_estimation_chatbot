"""Portion step on the real database (data/dish_portions.csv loaded by the seed)."""

import asyncio

import pytest
from sqlalchemy import text

from app.matching.portion import _unit, dish_portion, usda_portion


def _with_db(fn):
    from app.database import AsyncSessionLocal, engine

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                return await fn(db)
        finally:
            await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


async def _dish(db, name):
    row = (
        await db.execute(
            text(
                "SELECT id, (SELECT sum((i->>'weight_g')::float) FROM json_array_elements("
                "ingredients) i) FROM dishes WHERE dish_name = :n AND country = 'Lebanon'"
            ),
            {"n": name},
        )
    ).one()
    return row[0], row[1]


def _portion(name, quantity, unit):
    async def fn(db):
        if not (await db.execute(text("SELECT 1 FROM unit_portions LIMIT 1"))).first():
            pytest.skip("dish_portions.csv not seeded")
        dish_id, weight = await _dish(db, name)
        return await dish_portion(db, dish_id, weight, quantity, unit), weight

    return _with_db(fn)


def test_arabizi_units():
    assert _unit("kafkir") == "ladle"
    assert _unit("kese") == "cup"
    assert _unit("sikh") == "skewer"
    assert _unit("rghif") == "loaf"


def test_bare_count_is_pieces_when_the_dish_has_a_piece_size():
    p, weight = _portion("fried kibbeh", 2, None)
    assert p.grams == pytest.approx(100)
    assert p.servings == pytest.approx(100 / weight)
    assert any("piece" in a for a in p.assumptions)


def test_bare_count_is_servings_otherwise():
    p, _ = _portion("manakish zaatar", 2, None)
    assert p.servings == 2 and not p.assumptions


def test_no_quantity_is_one_serving_even_with_a_piece_size():
    p, _ = _portion("fried kibbeh", None, None)
    assert p.servings == 1


def test_dish_specific_unit():
    p, _ = _portion("kafta mishwiye", 2, "sikh")
    assert p.grams == pytest.approx(140)


def test_generic_unit_for_any_dish():
    p, weight = _portion("molokhia with chicken", 1, "kafkir")
    assert p.grams == pytest.approx(150)
    assert p.servings == pytest.approx(150 / weight)
    assert any("estimated" in a for a in p.assumptions)


def test_unknown_unit_is_one_serving_and_said():
    p, _ = _portion("molokhia with chicken", 1, "box")
    assert p.servings == 1 and "no size" in p.assumptions[0]


def test_usda_count_prefers_whole_item():
    async def fn(db):
        return await usda_portion(db, 172455, 3, None)  # Falafel, home-prepared

    p = _with_db(fn)
    assert p.grams == pytest.approx(51)  # 3 patties x 17 g
