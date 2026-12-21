"""Meal detection: keywords, data-file windows, decision order, classifiers, labels."""

import asyncio
import math

import pytest

from app.meals import detect
from app.meals.detect import MealDecision, decide, needs_confirmation
from app.meals.keywords import meal_from_text
from app.meals.model import LogRegMeal, MealExample, TimeRule, habits_of, predict
from app.meals.synthetic import generate
from app.meals.windows import MEALS, _windows, meal_by_time, weekend_for, windows_for


@pytest.mark.parametrize(
    ("text", "meal"),
    [
        ("T3ashet kebbe", "dinner"), ("for BREAKFAST: labneh", "breakfast"),
        ("tghaddet mjadra", "lunch"), ("ترويقة: لبنة", "breakfast"), ("تعشيت شاورما", "dinner"),
        ("snack: tfeha", "snack"), ("kebbe", None), ("lunch and dinner", None),
        ("غدا بدي كبة", None),  # "tomorrow", not lunch
    ],
)  # fmt: skip
def test_keywords(text, meal):
    assert meal_from_text(text) == meal


def test_windows_come_from_the_data_file():
    for country, rows in _windows().items():
        assert set(rows) == set(MEALS)
        assert math.isclose(sum(w.share for w in rows.values()), 1.0), country
    assert windows_for("Lebanon")["lunch"].share == 0.40
    assert windows_for("LEBANON") == windows_for("lebanon")
    assert windows_for("Egypt") == windows_for(None) == windows_for("*")  # no row -> "*"
    assert (meal_by_time(11.5, "Lebanon"), meal_by_time(11.5, None)) == ("snack", "lunch")
    assert (meal_by_time(17.5, "Lebanon"), meal_by_time(17.5, "Egypt")) == ("snack", "dinner")
    assert meal_by_time(3, "Lebanon") == "snack"
    assert weekend_for("Lebanon") == {5, 6}


X = MealExample(local_hour=13.0, weekday=1, kcal=600, food_text="mjadra", country="Lebanon")


def test_decision_order():
    assert decide(X, "t3ashet mjadra", user_meal="lunch") == MealDecision("lunch", "user")
    assert decide(X, "t3ashet mjadra", parsed_meal="lunch").source == "keyword"
    assert decide(X, "mjadra", parsed_meal="dinner") == MealDecision("dinner", "parse")
    assert decide(X, "mjadra") == MealDecision("lunch", "time_rule")


def test_model_decision_and_confirmation():
    class Unsure:
        name = "unsure"

        def predict_proba(self, xs, habits=None):
            return [{"breakfast": 0.1, "lunch": 0.45, "dinner": 0.35, "snack": 0.1}] * len(xs)

    d = decide(X, "mjadra", model=Unsure())
    assert d == MealDecision("lunch", "model", 0.45)
    assert needs_confirmation(d.source, d.confidence)
    assert not needs_confirmation("model", 0.9) and not needs_confirmation("time_rule", None)


def test_habits_are_circular():
    xs = [MealExample(h, 0, 0, "", user_id="u") for h in (23.5, 0.5)]
    s, c, n = habits_of(xs, ["snack", "snack"])["u"]["snack"]
    assert n == 2 and abs(math.atan2(s, c)) < 1e-9  # midnight, not noon


@pytest.fixture(scope="module")
def data():
    rows = generate(users=12, days=14, seed=7)
    xs = [MealExample(r["local_hour"], r["weekday"], r["kcal"], r["food_text"], r["country"],
                      r["user_id"]) for r in rows]  # fmt: skip
    return xs, [r["label"] for r in rows], [r["day"] for r in rows]


def test_classifiers_learn_the_synthetic_patterns(data):
    xs, ys, _ = data
    train = [i for i, x in enumerate(xs) if x.user_id < "synthetic-009"]
    test = [i for i in range(len(xs)) if i not in set(train)]
    for model in (TimeRule(), LogRegMeal(personal=False), LogRegMeal(personal=True)):
        model.fit([xs[i] for i in train], [ys[i] for i in train])
        probs = model.predict_proba([xs[i] for i in test])
        assert all(math.isclose(sum(p.values()), 1.0) for p in probs)
        acc = sum(p == ys[i] for (p, _), i in
                  zip(predict(model, [xs[i] for i in test]), test, strict=True)) / len(test)  # fmt: skip
        assert acc > 0.6, (model.name, acc)


def test_logreg_is_deterministic_and_saves(data, tmp_path, monkeypatch):
    import joblib

    xs, ys, _ = data
    a = LogRegMeal(personal=False).fit(xs, ys).predict_proba(xs[:5])
    b = LogRegMeal(personal=False).fit(xs, ys).predict_proba(xs[:5])
    assert a == b
    path = tmp_path / "m.joblib"
    joblib.dump(LogRegMeal(personal=True).fit(xs, ys), path)
    detect.load_model.cache_clear()
    try:
        monkeypatch.setattr(detect.settings, "meal_model_path", str(path))
        d = decide(MealExample(8.0, 2, 350, "man2oushe zaatar", "Lebanon"), "man2oushe zaatar")
        assert d.source == "model" and d.meal == "breakfast" and 0 < d.confidence <= 1
        monkeypatch.setattr(detect.settings, "meal_model_path", str(tmp_path / "missing"))
        assert decide(X, "mjadra").source == "time_rule"
    finally:
        detect.load_model.cache_clear()


def test_cross_validation_by_user(data):
    from app.meals.evaluate import cross_validate

    xs, ys, days = data
    out = cross_validate(xs, ys, days, folds=3)
    assert set(out) == {"time_rule", "logreg", "logreg_personal"}
    assert all(0 <= r["macro_f1"][0] <= 1 for r in out.values())


# ---- labels through the API (real database, rolled back) ------------------------------


def test_user_choices_and_corrections_become_labels():
    from sqlalchemy import text

    from tests.test_meals_api import USDA
    from tests.test_users_api import _api, _new_user

    async def labels(c, h):
        r = await c.get("/api/users/me", headers=h)
        uid = r.json()["user_id"]
        rows = await c.db.execute(
            text("SELECT entry_id, label, source FROM meal_labels WHERE user_id = :u "
                 "ORDER BY id"), {"u": uid})  # fmt: skip
        return rows.all()

    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut", country="Lebanon")
        a = (await c.post("/api/meals", headers=h, json={"items": [USDA]})).json()
        assert a["meal_source"] == "time_rule" and await labels(c, h) == []
        b = (await c.post("/api/meals", headers=h, json={"items": [USDA], "meal": "snack"})).json()
        assert await labels(c, h) == [(b["id"], "snack", "user")]
        await c.patch(f"/api/meals/{a['id']}", headers=h, json={"meal": "dinner"})
        await c.patch(f"/api/meals/{a['id']}", headers=h, json={"meal": "lunch"})  # updates
        assert await labels(c, h) == [(b["id"], "snack", "user"), (a["id"], "lunch", "user")]
        await c.delete(f"/api/meals/{a['id']}", headers=h)
        assert (await labels(c, h))[1] == (None, "lunch", "user")  # the label survives

    _api(steps)


def test_no_synthetic_rows_in_the_database():
    """Synthetic labels stay in their CSV; the table only accepts real (user) labels."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from app.database import AsyncSessionLocal, engine

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                try:
                    await db.execute(text(
                        "INSERT INTO meal_labels (source, label, local_date, local_hour, weekday,"
                        " kcal, food_text, created_at, updated_at) VALUES ('synthetic', 'lunch',"
                        " '2026-12-21', 13, 0, 500, 'x', now(), now())"))  # fmt: skip
                finally:
                    await db.rollback()
        finally:
            await engine.dispose()

    try:
        with pytest.raises(IntegrityError):
            asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")
