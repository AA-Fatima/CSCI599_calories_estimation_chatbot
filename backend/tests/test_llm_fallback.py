"""Provider errors, retries and the live-chat fallback chain, with fake clients and fake
providers (no network, no credits). The pipeline tests use the real database and roll back."""

import asyncio
import json

import httpx
import openai
import pytest

from app.ai.llm import OpenAICompatibleProvider, ProviderChain, ProviderError, classify
from app.config import settings

_REQ = httpx.Request("POST", "https://llm.test/v1/chat/completions")


def _status(cls, code, body=None):
    return cls("boom", response=httpx.Response(code, request=_REQ), body=body)


QUOTA = lambda: _status(openai.RateLimitError, 429, {"code": "insufficient_quota"})  # noqa: E731
RATE = lambda: _status(openai.RateLimitError, 429, {"code": "rate_limit_exceeded"})  # noqa: E731
AUTH = lambda: _status(openai.AuthenticationError, 401)  # noqa: E731
SERVER = lambda: _status(openai.InternalServerError, 503)  # noqa: E731
BAD = lambda: _status(openai.BadRequestError, 400)  # noqa: E731
TIMEOUT = lambda: openai.APITimeoutError(request=_REQ)  # noqa: E731


class FakeClient:
    """Stands in for AsyncOpenAI: each create() pops the next scripted outcome
    (an exception to raise, or a dict to return as the JSON answer)."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []
        self.chat = self
        self.completions = self

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        content = out if isinstance(out, str) else json.dumps(out)
        msg = type("M", (), {"content": content})
        return type("R", (), {"choices": [type("C", (), {"message": msg})]})


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _provider(*outcomes, name="openai", clock=None, schema=False):
    sleeps = []
    clock = clock or Clock()

    async def sleep(s):
        sleeps.append(s)
        clock.t += s

    p = OpenAICompatibleProvider(
        name, "key", f"{name}-model", supports_json_schema=schema,
        client=FakeClient(*outcomes), sleep=sleep, clock=clock,
    )  # fmt: skip
    return p, p._client, sleeps


def _call(p, deadline=None, schema=None):
    return asyncio.run(p.call_json("sys", "prompt", 100, schema, deadline))


@pytest.fixture(autouse=True)
def _retries(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_retries", 2)
    monkeypatch.setattr(settings, "llm_timeout_seconds", 30.0)
    monkeypatch.setattr(settings, "llm_down_seconds", 300.0)


# ---- classify ------------------------------------------------------------------------


def test_classify():
    assert classify(QUOTA()) == "quota"
    assert classify(RATE()) == "rate_limit"
    assert classify(AUTH()) == "auth"
    assert classify(_status(openai.PermissionDeniedError, 403)) == "auth"
    assert classify(SERVER()) == "server"
    assert classify(TIMEOUT()) == "timeout"
    assert classify(openai.APIConnectionError(request=_REQ)) == "connection"
    assert classify(BAD()) == "bad_request"
    assert classify(_status(openai.NotFoundError, 404)) == "client"


# ---- one provider: fail fast vs retry ---------------------------------------------------


@pytest.mark.parametrize("err,kind", [(QUOTA, "quota"), (AUTH, "auth")])
def test_account_errors_fail_fast_and_mark_down(err, kind):
    clock = Clock()
    p, client, sleeps = _provider(err(), {"never": "used"}, clock=clock)
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == kind
    assert len(client.requests) == 1 and sleeps == []  # no retries
    # Later messages skip it without a network call ...
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == "down" and len(client.requests) == 1
    # ... until the cooldown has passed.
    clock.t += 301
    assert _call(p) == {"never": "used"}


def test_bad_request_is_not_retried():
    p, client, _ = _provider(BAD())
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == "bad_request" and len(client.requests) == 1
    assert p.down_until == 0  # not an account problem


@pytest.mark.parametrize("err", [TIMEOUT, SERVER, RATE])
def test_transient_errors_are_retried(err):
    p, client, sleeps = _provider(err(), err(), {"ok": 1})
    assert _call(p) == {"ok": 1}
    assert len(client.requests) == 3 and sleeps == [0.5, 1.0]


def test_retries_stop_after_the_limit():
    p, client, _ = _provider(SERVER(), SERVER(), SERVER(), {"ok": 1})
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == "server" and len(client.requests) == 3


def test_sdk_retries_are_off():
    p = OpenAICompatibleProvider("openai", "sk-test", "gpt-4o")
    assert p._client.max_retries == 0


def test_deadline_caps_timeout_and_stops_retries():
    clock = Clock()
    p, client, _ = _provider(TIMEOUT(), {"ok": 1}, clock=clock)
    assert _call(p, deadline=clock.t + 5) == {"ok": 1}
    # never more than the time left: 5 s, then 4.5 s after the 0.5 s back-off
    assert [r["timeout"] for r in client.requests] == [5, 4.5]
    # the retry would start with under 1 s left: stop instead
    p2, client2, _ = _provider(TIMEOUT(), {"ok": 1}, clock=clock)
    with pytest.raises(ProviderError) as e:
        _call(p2, deadline=clock.t + 1.2)
    assert e.value.kind == "budget" and len(client2.requests) == 1


def test_schema_rejected_falls_back_to_json_mode():
    p, client, _ = _provider(BAD(), {"ok": 1}, schema=True)
    assert _call(p, schema={"name": "x", "schema": {}}) == {"ok": 1}
    assert [r["response_format"]["type"] for r in client.requests] == ["json_schema", "json_object"]


def test_invalid_json_is_an_error():
    p, _, _ = _provider("not json")
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == "invalid_json"


def test_complete_json_returns_none_instead_of_raising():
    p, _, _ = _provider(QUOTA())
    assert asyncio.run(p.complete_json("sys", "prompt", 100)) is None


def test_no_key():
    p = OpenAICompatibleProvider("deepseek", "", "deepseek-chat")
    assert not p.has_key
    with pytest.raises(ProviderError) as e:
        _call(p)
    assert e.value.kind == "no_key"


# ---- the chain --------------------------------------------------------------------------


def _chain_call(chain):
    return asyncio.run(chain.complete_json("sys", "prompt", 100))


def test_chain_primary_answers():
    a, _, _ = _provider({"ok": "a"}, name="openai")
    b, cb, _ = _provider({"ok": "b"}, name="deepseek")
    chain = ProviderChain([a, b])
    assert _chain_call(chain) == {"ok": "a"}
    assert chain.name == "openai" and chain.model == "openai-model" and cb.requests == []


def test_chain_quota_goes_to_fallback_and_skips_primary_for_the_message():
    a, ca, _ = _provider(QUOTA(), name="openai")
    b, _, _ = _provider({"ok": "b1"}, {"ok": "b2"}, name="deepseek")
    chain = ProviderChain([a, b])
    assert _chain_call(chain) == {"ok": "b1"}
    assert _chain_call(chain) == {"ok": "b2"}  # second call of the same message
    assert len(ca.requests) == 1
    assert chain.name == "deepseek"
    assert [(c["provider"], c["ok"], c["error"]) for c in chain.calls] == [
        ("openai", False, "quota"), ("deepseek", True, None), ("deepseek", True, None),
    ]  # fmt: skip


def test_chain_both_fail_returns_none():
    a, _, _ = _provider(AUTH(), name="openai")
    b, _, _ = _provider(SERVER(), SERVER(), SERVER(), name="deepseek")
    chain = ProviderChain([a, b])
    assert _chain_call(chain) is None
    assert chain.name == "none" and chain.model == "none"


def test_chain_budget_is_shared_by_all_providers():
    clock = Clock()
    a, _, _ = _provider(TIMEOUT(), TIMEOUT(), TIMEOUT(), name="openai", clock=clock)
    b, cb, _ = _provider({"ok": "b"}, name="deepseek", clock=clock)
    chain = ProviderChain([a, b], budget_seconds=1.2, clock=clock)
    assert _chain_call(chain) is None  # a's retry sleeps used the budget up
    assert cb.requests == []


def test_chain_accepts_plain_providers():
    class Plain:
        def __init__(self, name, answer):
            self.name, self.model, self.answer = name, f"{name}-1", answer

        async def complete_json(self, *a, **k):
            return self.answer

    chain = ProviderChain([Plain("p1", None), Plain("p2", {"ok": 1})])
    assert _chain_call(chain) == {"ok": 1} and chain.name == "p2"
    assert chain.calls[0]["error"] == "unavailable"


def test_build_chat_chain(monkeypatch):
    from app.ai import llm

    llm.get_provider.cache_clear()
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_fallback_provider", "deepseek")
    monkeypatch.setattr(settings, "openai_api_key", "sk-a")
    try:
        monkeypatch.setattr(settings, "deepseek_api_key", "")
        assert [p.name for p in llm.build_chat_chain().providers] == ["openai"]  # no key
        llm.get_provider.cache_clear()
        monkeypatch.setattr(settings, "deepseek_api_key", "sk-b")
        chain = llm.build_chat_chain()
        assert [p.name for p in chain.providers] == ["openai", "deepseek"]
        assert chain.deadline is not None
        monkeypatch.setattr(settings, "llm_fallback_provider", "")
        assert [p.name for p in llm.build_chat_chain().providers] == ["openai"]
        # the providers are shared, so "down" survives between messages
        assert llm.build_chat_chain().providers[0] is chain.providers[0]
    finally:
        llm.get_provider.cache_clear()


def test_evaluation_uses_one_provider_without_fallback():
    from app.ai.llm import get_llm_client

    p = get_llm_client("openai").provider
    assert isinstance(p, OpenAICompatibleProvider) and not isinstance(p, ProviderChain)


# ---- the pipeline with a chain (real database, rolled back) ----------------------------


def _pipeline_run(chain, message, country="Lebanon"):
    from sqlalchemy import text

    from app.database import AsyncSessionLocal, engine
    from app.matching.pipeline import Pipeline

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                try:
                    a = await Pipeline(chain).analyze(db, message, country, "fallback-test")
                    rows = await db.execute(
                        text("SELECT provider, model FROM selection_log "
                             "WHERE session_id = 'fallback-test'")
                    )  # fmt: skip
                    return a, rows.all()
                finally:
                    await db.rollback()
        finally:
            await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


def _fakes():
    from tests.test_pipeline import FakeProvider, _item, _parse

    class Down:
        name, model = "openai", "gpt-4o"

        async def complete_json(self, *a, **k):
            return None

    def good(name):
        p = FakeProvider(_parse(_item("kebbe nayye")), select={"kebbe nayye": "kibbeh nayyeh"})
        p.name, p.model = name, f"{name}-model"
        return p

    return Down, good


def test_pipeline_fallback_provider_answers_and_is_logged():
    Down, good = _fakes()
    a, rows = _pipeline_run(ProviderChain([Down(), good("deepseek")]), "kebbe nayye")
    assert not a.parse_failed and a.provider == "deepseek"
    assert rows and all(r == ("deepseek", "deepseek-model") for r in rows)
    calls = a.trace["llm_calls"]
    assert calls[0]["provider"] == "openai" and not calls[0]["ok"]


def test_pipeline_all_providers_down_answers_from_the_database():
    from app.matching.respond import DB_ONLY, build_response

    Down, _ = _fakes()
    a, rows = _pipeline_run(ProviderChain([Down()]), "shawarma")
    assert a.parse_failed and a.provider == "none"
    assert a.items[0].matched_name == "chicken shawarma wrap"  # family default, no LLM
    assert rows == [("none", "none")]
    b, _ = _pipeline_run(ProviderChain([Down()]), "zzz unknown dish")
    resp = build_response(b, "s")
    assert resp.status == "error" and resp.message == DB_ONLY and resp.provider == "none"
