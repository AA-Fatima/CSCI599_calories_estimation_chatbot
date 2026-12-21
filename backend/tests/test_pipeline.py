"""v2 pipeline with a fake LLM provider on the real database (every test rolls back),
plus the /api/chat route with CHAT_PIPELINE=v2."""

import asyncio
import re

import pytest

from app.matching.compute import scale_dish, totals
from app.matching.portion import _unit
from app.matching.prompts import PARSE_SYSTEM, RECIPE_SYSTEM, SELECT_SYSTEM


class FakeProvider:
    """Scripted answers. ``select`` maps item text -> candidate NAME to choose (looked up in
    the prompt, so the test does not hardcode ids), or "not_found" / "ambiguous"."""

    name = "fake"
    model = "fake-1"
    supports_json_schema = True

    def __init__(self, parse, select=None, recipe=None):
        self.parse = parse
        self.select = select or {}
        self.recipe = recipe or {"ingredients": [{"name": "white rice, cooked", "grams": 150}]}
        self.calls = []

    async def complete_json(self, system, prompt, max_tokens, json_schema=None):
        self.calls.append(system)
        if system == PARSE_SYSTEM:
            return self.parse
        if system == RECIPE_SYSTEM:
            return self.recipe
        assert system == SELECT_SYSTEM
        out = []
        parts = re.split(r'(?m)^Item (\d+): the user wrote "([^"]*)"', prompt)
        for n, text, block in zip(parts[1::3], parts[2::3], parts[3::3], strict=True):
            choice = self.select.get(text, "not_found")
            if choice not in ("not_found", "ambiguous"):
                hit = re.search(rf"  ([DU]\d+): {re.escape(choice)}[ ,]", block)
                choice = hit.group(1) if hit else "not_found"
            out.append({"item": int(n), "choice": choice, "alternatives": [], "reason": "test"})
        return {"selections": out}


def _item(text, name=None, kind="dish", quantity=None, unit=None, mods=()):
    return {
        "text": text,
        "name": name or text,
        "kind": kind,
        "quantity": quantity,
        "unit": unit,
        "preparation": None,
        "modifications": list(mods),
    }


def _parse(*items, meal=None):
    return {"is_food": True, "items": list(items), "meal": meal}


def _run(provider, message, country="Lebanon"):
    from app.database import AsyncSessionLocal, engine
    from app.matching.pipeline import Pipeline

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                try:
                    return await Pipeline(provider).analyze(db, message, country)
                finally:
                    await db.rollback()
        finally:
            await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


# ---- pure helpers -------------------------------------------------------------------


def test_unit_synonyms():
    assert _unit("tbsp") == "tablespoon"
    assert _unit("Cups") == "cup"
    assert _unit(None) is None


def test_scale_dish_and_totals():
    ings = [{"name": "a", "weight_g": 100, "calories": 200, "carbs": 10, "protein": 5, "fat": 8}]
    scaled = scale_dish(ings, 2)
    assert scaled[0].weight_g == 200 and scaled[0].calories == 400
    assert totals(scaled).fat == 16


# ---- pipeline on the database ----------------------------------------------------


def test_generic_family_uses_country_default_without_select():
    p = FakeProvider(_parse(_item("shawarma", "chicken shawarma")))  # LLM adds a detail
    a = _run(p, "shawarma")
    (item,) = a.items
    assert item.method == "family_default"
    assert item.matched_name == "chicken shawarma wrap" and item.status == "matched"
    assert item.options  # "did you mean"
    assert SELECT_SYSTEM not in p.calls


def test_family_without_country_asks():
    p = FakeProvider(_parse(_item("shawarma")))
    a = _run(p, "shawarma", country=None)
    assert a.status == "ask" and a.items[0].family == "shawarma"


def test_extra_words_go_to_select_by_id():
    # not an exact name or alias, so the LLM select chooses (by id)
    p = FakeProvider(
        _parse(_item("lahme shawarma", "shawarma")),
        select={"lahme shawarma": "beef shawarma wrap"},
    )
    a = _run(p, "lahme shawarma")
    (item,) = a.items
    assert item.method == "llm_select" and item.matched_name == "beef shawarma wrap"
    assert SELECT_SYSTEM in p.calls


def test_alias_is_an_exact_hit():
    p = FakeProvider(_parse(_item("shawarma lahme", "shawarma")))
    item = _run(p, "shawarma lahme").items[0]
    assert item.method == "exact" and item.matched_name == "beef shawarma wrap"
    assert SELECT_SYSTEM not in p.calls


def test_quantity_scales_servings():
    p = FakeProvider(
        _parse(_item("shawarma lahme", "beef shawarma", quantity=2)),
        select={"shawarma lahme": "beef shawarma wrap"},
    )
    one = _run(
        FakeProvider(
            _parse(_item("shawarma lahme", "beef shawarma")),
            select={"shawarma lahme": "beef shawarma wrap"},
        ),
        "shawarma lahme",
    ).items[0]
    two = _run(p, "2 shawarma lahme").items[0]
    assert two.servings == 2
    assert two.totals.calories == pytest.approx(2 * one.totals.calories, abs=0.5)


def test_not_found_uses_recipe_and_is_estimated():
    p = FakeProvider(_parse(_item("zzz unknown dish")), select={"zzz unknown dish": "not_found"})
    a = _run(p, "zzz unknown dish")
    (item,) = a.items
    assert item.status == "estimated" and item.source == "recipe"
    assert item.totals.calories > 0
    assert any("estimated" in n for n in item.assumptions)


def test_id_not_offered_counts_as_not_found():
    p = FakeProvider(_parse(_item("zzz unknown dish")), select={"zzz unknown dish": "no such dish"})
    assert _run(p, "zzz unknown dish").items[0].status == "estimated"


def test_several_items_and_usda_portion():
    p = FakeProvider(
        _parse(
            _item("shawarma"),
            _item("olive oil", kind="ingredient", quantity=1, unit="tbsp"),
        ),
        select={"olive oil": "Oil, olive, salad or cooking"},
    )
    a = _run(p, "shawarma w ml3a zet")
    assert len(a.items) == 2
    oil = a.items[1]
    assert oil.source == "usda" and oil.grams == pytest.approx(13.5)


def test_modifications_are_applied_to_the_dish():
    mod = {"action": "remove", "target": "fries", "amount": None, "unit": None}
    plain = _run(FakeProvider(_parse(_item("shawarma"))), "shawarma").items[0]
    item = _run(FakeProvider(_parse(_item("shawarma", mods=[mod]))), "shawarma bala batata").items[
        0
    ]
    assert item.modifications[0]["applied"]
    assert item.totals.calories < plain.totals.calories
    assert "removed fries" in item.assumptions


def test_not_food():
    p = FakeProvider({"is_food": False, "items": [], "meal": None})
    assert _run(p, "hello").status == "not_food"


def test_llm_down_falls_back_to_database_only():
    class Down(FakeProvider):
        async def complete_json(self, *a, **k):
            return None

    a = _run(Down(None), "shawarma")  # family default still works
    assert a.parse_failed and a.items[0].matched_name == "chicken shawarma wrap"
    b = _run(Down(None), "zzz unknown dish")
    assert b.status == "error"


# ---- /api/chat --------------------------------------------------------------------


def _db_available() -> bool:
    from sqlalchemy import text

    from app.database import AsyncSessionLocal, engine

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    try:
        asyncio.run(go())
        return True
    except OSError:
        return False


def test_chat_route_v2_never_500(monkeypatch):
    import httpx

    if not _db_available():
        pytest.skip("database not available")

    from app.api.deps import get_database
    from app.config import settings
    from app.database import AsyncSessionLocal, engine
    from app.main import app
    from app.services import chat_v2

    fake = FakeProvider(_parse(_item("shawarma")))
    monkeypatch.setattr(settings, "chat_pipeline", "v2")
    monkeypatch.setattr(chat_v2, "build_chat_chain", lambda: fake)

    async def rolled_back_db():
        async with AsyncSessionLocal() as db:
            try:
                yield db
            finally:
                await db.rollback()

    app.dependency_overrides[get_database] = rolled_back_db

    async def go():
        transport = httpx.ASGITransport(app=app)
        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
                ok = await client.post(
                    "/api/chat", json={"message": "shawarma", "country": "Lebanon"}
                )
                fake.parse = "not a dict"  # broken LLM answer -> still a normal response
                bad = await client.post("/api/chat", json={"message": "shawarma"})
                return ok, bad
        finally:
            await engine.dispose()

    try:
        ok, bad = asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")
    finally:
        app.dependency_overrides.clear()
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "ok" and body["items"][0]["matched_name"] == "chicken shawarma wrap"
    assert body["totals"]["calories"] > 0 and body["dish_name"]
    assert body["provider"] == "fake"  # who answered is in the response
    assert bad.status_code == 200


# ---- "not food" override --------------------------------------------------------


@pytest.mark.parametrize("msg", ["akhtabout", "amhiye", "kebbe nayye", "أخطبوط"])
def test_short_food_like_messages(msg):
    from app.matching.intent import looks_like_food

    assert looks_like_food(msg)


@pytest.mark.parametrize(
    "msg",
    ["hello", "kifak", "shukran", "مرحبا", "how many calories?", "what can you do", "42", ""],
)
def test_small_talk_is_not_food(msg):
    from app.matching.intent import looks_like_food

    assert not looks_like_food(msg)


def test_parse_not_food_but_short_message_continues_to_recipe():
    p = FakeProvider({"is_food": False, "items": [], "meal": None})
    a = _run(p, "akhtabout")
    assert a.status == "ok" and a.trace["not_food_override"]
    (item,) = a.items
    assert item.text == "akhtabout" and item.status == "estimated"
    assert RECIPE_SYSTEM in p.calls
