"""Check the generated nutrition data against the raw USDA JSON.

The expected values are read from the raw JSON here, independently of
app/core/usda_nutrients.py, so a bug in the extraction code cannot hide itself.

Reads the usda_foods table in PostgreSQL (after `python -m app.seed`) and the USDA
JSON files in backend/data. The tests are skipped when either is not available
(for example in CI without the data).

The sample is random but reproducible: set USDA_TEST_SEED to try another one.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FILES = {
    "foundation": (DATA_DIR / "USDA_foundation.json", "FoundationFoods"),
    "sr_legacy": (DATA_DIR / "USDA_sr_legacy.json", "SRLegacyFoods"),
}
DISHES = DATA_DIR / "dishes.xlsx"

SAMPLE_PER_SOURCE = 300
SEED = int(os.environ.get("USDA_TEST_SEED", "599"))
# Always checked, on top of the random sample: foods that were wrong before.
KNOWN_IDS = {171413, 171287, 170567, 171314, 2710820, 2727570}

_missing = [p for p, _ in FILES.values() if not p.exists()]
pytestmark = pytest.mark.skipif(bool(_missing), reason="USDA JSON files not available")


def _raw_expected(food: dict) -> dict[str, float] | None:
    """Apply the documented rule (DATA_SOURCES.md) to one raw USDA record."""
    by_id = {n["nutrient"]["id"]: n["amount"] for n in food["foodNutrients"] if "amount" in n}
    energy = next((by_id[i] for i in (1008, 2048, 2047) if i in by_id), None)
    carbs = next((by_id[i] for i in (1005, 1050) if i in by_id), None)
    protein = by_id.get(1003)
    fat = by_id.get(1004)
    if None in (energy, carbs, protein, fat):
        return None
    return {
        "calories": max(float(energy), 0.0),
        "protein": max(float(protein), 0.0),
        "carbs": max(float(carbs), 0.0),
        "fat": max(float(fat), 0.0),
    }


@pytest.fixture(scope="module")
def raw_foods() -> dict[int, tuple[str, dict]]:
    foods: dict[int, tuple[str, dict]] = {}
    for source, (path, key) in FILES.items():
        with open(path, encoding="utf-8") as f:
            for food in json.load(f)[key]:
                if (food.get("description") or "").strip():
                    foods[int(food["fdcId"])] = (source, food)
    return foods


@pytest.fixture(scope="module")
def generated() -> dict[int, dict[str, float]]:
    asyncpg = pytest.importorskip("asyncpg")
    from app.config import settings

    async def fetch():
        conn = await asyncpg.connect(
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            database=settings.db_name,
            timeout=5,
        )
        try:
            return await conn.fetch(
                "SELECT fdc_id, source, calories, protein, carbs, fat FROM usda_foods"
            )
        finally:
            await conn.close()

    try:
        rows = asyncio.run(fetch())
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"database not available: {exc}")
    if not rows:
        pytest.skip("usda_foods is empty: run python -m app.seed first")
    return {
        r[0]: {"source": r[1], "calories": r[2], "protein": r[3], "carbs": r[4], "fat": r[5]}
        for r in rows
    }


def test_random_sample_matches_raw_json(raw_foods, generated):
    rng = random.Random(SEED)
    sample = set(KNOWN_IDS)
    for source in FILES:
        ids = sorted(i for i in generated if generated[i]["source"] == source)
        sample.update(rng.sample(ids, min(SAMPLE_PER_SOURCE, len(ids))))

    mismatches = []
    for fdc_id in sorted(sample):
        source, food = raw_foods[fdc_id]
        expected = _raw_expected(food)
        assert expected is not None, f"{fdc_id} is in the data but lacks a required nutrient"
        got = generated[fdc_id]
        assert got["source"] == source
        for key, value in expected.items():
            if got[key] != value:  # exact: both are the same JSON number
                mismatches.append(f"{fdc_id} {key}: generated {got[key]} != raw {value}")
    assert not mismatches, f"seed {SEED}:\n" + "\n".join(mismatches)


def test_only_incomplete_foods_are_skipped(raw_foods, generated):
    skipped = {i for i in raw_foods if i not in generated}
    complete_but_missing = [i for i in skipped if _raw_expected(raw_foods[i][1]) is not None]
    assert not complete_but_missing
    assert len(skipped) == 41  # documented in DATA_SOURCES.md


def test_dish_ingredients_match_usda(generated):
    openpyxl = pytest.importorskip("openpyxl")
    ws = openpyxl.load_workbook(DISHES)["dishes"]
    header = [c.value for c in ws[1]]
    i_name, i_ingr, i_kcal = (header.index(h) for h in ("dish_name", "ingredients", "calories"))

    errors = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[i_name]:
            continue
        ingredients = json.loads(row[i_ingr])
        for ing in ingredients:
            food = generated.get(ing.get("usda_fdc_id"))
            if food is None:
                errors.append(f"{row[i_name]}: {ing.get('name')!r} has no usable fdc_id")
                continue
            for key in ("calories", "protein", "carbs", "fat"):
                expected = round(food[key] * (ing["weight_g"] / 100), 1)
                if abs(ing[key] - expected) > 1e-9:
                    errors.append(f"{row[i_name]}: {ing['name']!r} {key} {ing[key]} != {expected}")
        total = round(sum(i["calories"] for i in ingredients), 1)
        if abs(row[i_kcal] - total) > 1e-9:
            errors.append(f"{row[i_name]}: total {row[i_kcal]} != sum {total}")
    assert not errors, "\n".join(errors[:50])
