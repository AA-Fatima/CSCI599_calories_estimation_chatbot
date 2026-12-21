"""End-of-day gap: remaining per macro, meal windows from the data file, excess."""

from datetime import date, datetime, timedelta

import pytest

from app.meals.windows import windows_for
from app.services.gap import compute_gap

DAY = date(2026, 12, 21)
T = {"calories": 2000, "protein_g": 84, "carbs_g": 250, "fat_g": 67}
LB = windows_for("Lebanon")  # breakfast 5-11 25%, lunch 12-17 40%, dinner 18-24 25%


def _e(meal, kcal, protein=10, carbs=30, fat=10):
    return {"meal": meal, "calories": kcal, "protein": protein, "carbs": carbs, "fat": fat}


def _at(h, m=0, day=DAY):
    return datetime(day.year, day.month, day.day, h, m)


def _status(g):
    return {m.meal: m.status for m in g.meals}


def test_in_progress_day():
    g = compute_gap(DAY, _at(13), T, [_e("breakfast", 400)], LB)
    assert g.state == g.status == "in_progress" and g.suggest_food and not g.excess
    assert g.macros["calories"].remaining == 1600 and g.macros["protein"].remaining == 74
    assert _status(g) == {"breakfast": "logged", "lunch": "pending", "dinner": "pending",
                          "snack": "none"}  # fmt: skip
    assert g.meals[1].expected_kcal == 800  # lunch: 40% in Lebanon


def test_missing_only_after_the_window():
    assert _status(compute_gap(DAY, _at(10, 59), T, [], LB))["breakfast"] == "pending"
    g = compute_gap(DAY, _at(11), T, [], LB)
    assert _status(g)["breakfast"] == "missing" and g.notes == ["No breakfast logged."]
    # dinner's window ends at midnight: never missing while the day is going on
    assert _status(compute_gap(DAY, _at(23, 59), T, [], LB))["dinner"] == "pending"


def test_small_meal():
    g = compute_gap(DAY, _at(13), T, [_e("breakfast", 200)], LB)  # < 50% of 500
    assert _status(g)["breakfast"] == "small" and "lighter" in g.notes[0]
    assert _status(compute_gap(DAY, _at(9), T, [_e("breakfast", 200)], LB))["breakfast"] == (
        "logged"  # the window has not ended: maybe more is coming
    )


def test_shares_follow_the_country_row():
    generic = compute_gap(DAY, _at(13), T, [], windows_for(None))
    assert generic.meals[1].expected_kcal == 700  # "*": lunch 35%


@pytest.mark.parametrize(("eaten", "status"), [(1500, "under"), (2100, "on_target"),
                                               (2199, "on_target"), (2300, "over")])  # fmt: skip
def test_final_day_status(eaten, status):
    g = compute_gap(DAY, _at(9, day=DAY + timedelta(days=1)), T, [_e("lunch", eaten)], LB)
    assert g.state == "final" and g.status == status
    assert _status(g)["breakfast"] == "missing" and _status(g)["dinner"] == "missing"


def test_excess_stops_food_suggestions_and_offers_a_walk():
    g = compute_gap(DAY, _at(21), T, [_e("lunch", 2300)], LB, weight_kg=70)
    assert g.excess and not g.suggest_food and g.status == "over"
    assert g.macros["calories"].remaining == -300
    # 300 kcal / (3.5 MET x 70 kg / 60) = 73 min -> capped at 60 min (245 kcal)
    assert (g.activity.minutes, g.activity.kcal) == (60, 245)
    assert any("Tomorrow is a new day" in n for n in g.notes)
    small = compute_gap(DAY, _at(21), T, [_e("lunch", 2250)], LB, weight_kg=70)
    assert small.activity.minutes == 60
    just = compute_gap(DAY, _at(21), T, [_e("lunch", 2250)], {**LB}, weight_kg=None)
    assert just.excess and just.activity is None  # no weight, no activity


def test_walk_minutes_round_to_five():
    t = {**T, "calories": 1000}
    g = compute_gap(DAY, _at(21), t, [_e("lunch", 1150)], LB, weight_kg=70)  # 150 over
    assert g.activity.minutes == 35  # 150 / 4.083 = 36.7 -> 35


def test_future_day():
    with pytest.raises(ValueError):
        compute_gap(DAY + timedelta(days=1), _at(12), T, [], LB)


def test_day_endpoint():
    from tests.test_meals_api import USDA, _item
    from tests.test_users_api import PROFILE, _api, _new_user

    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut", country="Lebanon")
        bare = (await c.get("/api/users/me/day", headers=h)).json()
        assert bare["gap"] is None and bare["targets"] is None and "profile" in bare["notes"][0]
        await c.put("/api/users/me/profile", headers=h, json=PROFILE)
        # yesterday 13:30 Beirut, chosen as lunch
        await c.post("/api/meals", headers=h, json={
            "items": [_item(), USDA], "meal": "lunch",
            "eaten_at": "2026-12-20T11:30:00Z"})  # fmt: skip
        d = (await c.get("/api/users/me/day", headers=h, params={"day": "2026-12-20"})).json()
        assert d["log"]["totals"]["calories"] == 200
        g = d["gap"]
        assert g["state"] == "final" and g["status"] == "under" and g["suggest_food"]
        assert g["macros"]["calories"]["remaining"] == d["targets"]["calories"] - 200
        st = {m["meal"]: m["status"] for m in g["meals"]}
        assert st == {"breakfast": "missing", "lunch": "small", "dinner": "missing",
                      "snack": "none"}  # fmt: skip
        assert g["meals"][1]["expected_kcal"] == round(0.40 * d["targets"]["calories"], 1)
        assert "current profile" in d["notes"][0]
        future = await c.get("/api/users/me/day", headers=h, params={"day": "2099-01-01"})
        assert future.status_code == 422

    _api(steps)
