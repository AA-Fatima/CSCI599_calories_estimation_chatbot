"""Checks on what the seed loaded (skipped when the database is not available or empty)."""

import asyncio

import asyncpg
import pytest

from app.config import settings
from app.matching.normalize import normalize


def _fetch(sql: str):
    async def go():
        conn = await asyncpg.connect(
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            database=settings.db_name,
            timeout=5,
        )
        try:
            return await conn.fetch(sql)
        finally:
            await conn.close()

    try:
        return asyncio.run(go())
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"database not available: {exc}")


@pytest.fixture(scope="module")
def dishes():
    rows = _fetch("SELECT dish_name, name_norm, country, family_id FROM dishes")
    if not rows:
        pytest.skip("dishes is empty: run python -m app.seed first")
    return rows


def test_dish_names_normalized(dishes):
    bad = [r["dish_name"] for r in dishes if r["name_norm"] != normalize(r["dish_name"])]
    assert not bad, bad[:10]


def test_usda_descriptions_normalized():
    rows = _fetch("SELECT description, description_norm FROM usda_foods")
    bad = [r["description"] for r in rows if r["description_norm"] != normalize(r["description"])]
    assert not bad, bad[:10]


def test_usda_portions_loaded():
    rows = _fetch(
        "SELECT modifier, gram_weight FROM usda_portions WHERE fdc_id = 171413 ORDER BY sequence"
    )
    # Olive oil: 1 tbsp = 13.5 g in SR Legacy.
    assert any(r["modifier"] == "tablespoon" and r["gram_weight"] == 13.5 for r in rows), rows


def test_family_defaults_loaded():
    rows = _fetch(
        """SELECT f.name, fd.country, d.dish_name, fd.ask_first
           FROM family_defaults fd JOIN dish_families f ON f.id = fd.family_id
           JOIN dishes d ON d.id = fd.default_dish_id"""
    )
    got = {(r["name"], r["country"]): r["dish_name"] for r in rows}
    assert got.get(("warak enab", "Lebanon")) == "warak enab"
    assert got.get(("bamieh", "Lebanon")) == "okra stew with meat"


def test_grape_leaves_only_in_warak_enab_family():
    rows = _fetch(
        """SELECT d.dish_name, f.name FROM dishes d JOIN dish_families f ON f.id = d.family_id
           WHERE d.dish_name IN ('warak enab', 'vegetarian stuffed grape leaves')"""
    )
    assert {r["name"] for r in rows} == {"warak enab"}
