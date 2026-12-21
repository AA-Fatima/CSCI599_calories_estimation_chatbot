"""/api/users: create, X-User-Id, profile and targets (real database, rolled back)."""

import asyncio

import pytest

PROFILE = {
    "sex": "male",
    "birth_date": "1990-01-01",
    "height_cm": 175,
    "weight_kg": 70,
    "activity_level": "moderate",
    "goal": "maintain",
}


def _api(steps):
    """Run ``steps(client)`` against the app with every request on one rolled-back session
    (also reachable as ``client.db``)."""
    import httpx

    from app.api.deps import get_database
    from app.database import AsyncSessionLocal, engine
    from app.main import app

    async def go():
        async with AsyncSessionLocal() as db:

            async def same_db():
                yield db

            app.dependency_overrides[get_database] = same_db
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                    c.db = db  # the test session, for checks the API does not expose
                    return await steps(c)
            finally:
                app.dependency_overrides.clear()
                await db.rollback()
                await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


async def _new_user(c, **body):
    r = await c.post("/api/users", json=body)
    assert r.status_code == 201, r.text
    return {"X-User-Id": r.json()["user_id"]}


def test_create_and_read_user():
    async def steps(c):
        h = await _new_user(c, country="Lebanon", timezone="Asia/Beirut")
        me = (await c.get("/api/users/me", headers=h)).json()
        assert me["country"] == "Lebanon" and me["timezone"] == "Asia/Beirut"
        assert me["profile"] is None and me["targets"] is None
        no_profile = await c.get("/api/users/me/targets", headers=h)
        assert no_profile.status_code == 404

    _api(steps)


def test_user_id_header_is_required_and_checked():
    async def steps(c):
        assert (await c.get("/api/users/me")).status_code == 401
        bad = await c.get("/api/users/me", headers={"X-User-Id": "not-a-uuid"})
        assert bad.status_code == 401
        unknown = await c.get(
            "/api/users/me", headers={"X-User-Id": "00000000-0000-4000-8000-000000000000"}
        )
        assert unknown.status_code == 401

    _api(steps)


def test_profile_gives_targets():
    async def steps(c):
        h = await _new_user(c, timezone="Asia/Beirut")
        r = await c.put("/api/users/me/profile", headers=h, json=PROFILE)
        assert r.status_code == 200, r.text
        tg = r.json()["targets"]
        assert tg["bmr"] == 1649 - 5 * (tg["age"] - 30)  # same equation, the age of today
        assert tg["protein_g"] == 84 and "not medical advice" in tg["estimate_note"]
        # update in place
        r = await c.put("/api/users/me/profile", headers=h, json={**PROFILE, "goal": "lose"})
        assert r.json()["targets"]["calories"] == tg["calories"] - 500
        assert (await c.get("/api/users/me/targets", headers=h)).json()["calories"] == (
            tg["calories"] - 500
        )

    _api(steps)


def test_validation():
    async def steps(c):
        bad_tz = await c.post("/api/users", json={"timezone": "Mars/Olympus"})
        assert bad_tz.status_code == 422
        h = await _new_user(c)
        child = await c.put("/api/users/me/profile", headers=h,
                            json={**PROFILE, "birth_date": "2015-01-01"})  # fmt: skip
        assert child.status_code == 422
        tall = await c.put("/api/users/me/profile", headers=h, json={**PROFILE, "height_cm": 400})
        assert tall.status_code == 422
        other = await c.put("/api/users/me/profile", headers=h, json={**PROFILE, "sex": "x"})
        assert other.status_code == 422
        r = await c.patch("/api/users/me", headers=h, json={"country": "Lebanon"})
        assert r.json()["country"] == "Lebanon" and r.json()["timezone"] is None

    _api(steps)
