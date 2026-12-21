"""/api/meals: explicit logging of v2 chat items, day log, corrections, ownership."""

from tests.test_users_api import _api, _new_user

ING = {"name": "Bulgur, cooked", "weight_g": 100, "usda_fdc_id": 1, "calories": 83,
       "carbs": 18.6, "protein": 3.1, "fat": 0.2}  # fmt: skip


def _item(text="kebbe", status="matched", ingredients=(ING, ING), totals=None, **kw):
    return {"text": text, "name": text, "status": status, "source": "dish",
            "match_id": "D1", "matched_name": text, "servings": 1,
            "ingredients": list(ingredients), "totals": totals, **kw}  # fmt: skip


USDA = _item("2 laymoun", source="usda", ingredients=(),
             totals={"calories": 34, "carbs": 11, "protein": 1.3, "fat": 0.4})  # fmt: skip


def test_log_and_read_a_day():
    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut")
        wrong = {"calories": 9999, "carbs": 0, "protein": 0, "fat": 0}
        r = await c.post("/api/meals", headers=h, json={
            "items": [_item(totals=wrong), USDA], "message": "kebbe w 2 laymoun",
            "eaten_at": "2026-12-20T23:30:00Z", "parsed_meal": "dinner"})  # fmt: skip
        assert r.status_code == 201, r.text
        e = r.json()
        assert e["items"][0]["totals"]["calories"] == 166  # from the ingredients, not 9999
        assert e["totals"]["calories"] == 200 and e["totals"]["carbs"] == 48.2
        assert e["local_date"] == "2026-12-21"  # 01:30 in Beirut
        assert (e["meal"], e["meal_source"]) == ("dinner", "parse")
        day = (await c.get("/api/meals", headers=h, params={"day": "2026-12-21"})).json()
        assert [x["id"] for x in day["entries"]] == [e["id"]] and day["totals"]["calories"] == 200
        before = (await c.get("/api/meals", headers=h, params={"day": "2026-12-20"})).json()
        assert before["entries"] == []

    _api(steps)


def test_meal_choice_by_user_wins():
    async def steps(c):
        h = await _new_user(c)
        r = await c.post("/api/meals", headers=h,
                         json={"items": [USDA], "meal": "snack", "parsed_meal": "lunch"})  # fmt: skip
        assert (r.json()["meal"], r.json()["meal_source"]) == ("snack", "user")
        r = await c.post("/api/meals", headers=h,
                         json={"items": [USDA], "eaten_at": "2026-12-20T13:00:00Z"})  # fmt: skip
        assert (r.json()["meal"], r.json()["meal_source"]) == ("lunch", "time_rule")
        r = await c.post("/api/meals", headers=h, json={"items": [USDA],
                         "message": "t3ashet 2 laymoun", "parsed_meal": "lunch"})  # fmt: skip
        assert (r.json()["meal"], r.json()["meal_source"]) == ("dinner", "keyword")

    _api(steps)


def test_only_foods_with_nutrition_can_be_logged():
    async def steps(c):
        h = await _new_user(c)
        for item in (_item(status="ask", ingredients=()), _item(status="error", ingredients=()),
                     _item(ingredients=(), totals=None)):  # fmt: skip
            r = await c.post("/api/meals", headers=h, json={"items": [item]})
            assert r.status_code == 422, item
        assert (await c.post("/api/meals", headers=h, json={"items": []})).status_code == 422
        future = await c.post("/api/meals", headers=h,
                              json={"items": [USDA], "eaten_at": "2099-01-01T00:00:00Z"})  # fmt: skip
        assert future.status_code == 422
        naive = await c.post("/api/meals", headers=h,
                             json={"items": [USDA], "eaten_at": "2026-12-20T12:00:00"})  # fmt: skip
        assert naive.status_code == 422  # a time without a zone is ambiguous

    _api(steps)


def test_correct_move_and_delete():
    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut")
        e = (await c.post("/api/meals", headers=h, json={
            "items": [USDA], "eaten_at": "2026-12-20T10:00:00Z"})).json()  # fmt: skip
        r = await c.patch(f"/api/meals/{e['id']}", headers=h, json={"meal": "breakfast"})
        assert (r.json()["meal"], r.json()["meal_source"]) == ("breakfast", "user")
        r = await c.patch(f"/api/meals/{e['id']}", headers=h,
                          json={"eaten_at": "2026-12-19T12:00:00+02:00"})  # fmt: skip
        assert r.json()["local_date"] == "2026-12-19" and r.json()["meal"] == "breakfast"
        assert (await c.delete(f"/api/meals/{e['id']}", headers=h)).status_code == 204
        assert (await c.delete(f"/api/meals/{e['id']}", headers=h)).status_code == 404

    _api(steps)


def test_entries_belong_to_their_user():
    async def steps(c):
        a, b = await _new_user(c), await _new_user(c)
        e = (await c.post("/api/meals", headers=a, json={"items": [USDA]})).json()
        assert (await c.patch(f"/api/meals/{e['id']}", headers=b,
                              json={"meal": "lunch"})).status_code == 404  # fmt: skip
        assert (await c.delete(f"/api/meals/{e['id']}", headers=b)).status_code == 404
        assert (await c.get("/api/meals", headers=b)).json()["entries"] == []
        assert (await c.post("/api/meals", json={"items": [USDA]})).status_code == 401

    _api(steps)


def test_detect_preview_saves_nothing():
    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut")
        at = "2026-12-21T06:00:00Z"  # 08:00 in Beirut
        r = await c.post("/api/meals/detect", headers=h,
                         json={"items": [_item()], "eaten_at": at})  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json() == {"meal": "breakfast", "source": "time_rule", "confidence": None,
                            "needs_confirmation": False}  # fmt: skip
        r = await c.post("/api/meals/detect", headers=h, json={
            "items": [_item()], "eaten_at": at, "message": "kebbe for dinner"})  # fmt: skip
        assert (r.json()["meal"], r.json()["source"]) == ("dinner", "keyword")
        bad = await c.post("/api/meals/detect", headers=h,
                           json={"items": [_item(status="ask")], "eaten_at": at})  # fmt: skip
        assert bad.status_code == 422
        day = (await c.get("/api/meals", headers=h, params={"day": "2026-12-21"})).json()
        assert day["entries"] == []

    _api(steps)
