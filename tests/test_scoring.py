from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from httpx import ASGITransport, AsyncClient

from risklens.common.schemas import DecisionEvent, Features, Transaction
from risklens.feature_updater.updater import FeatureUpdater
from risklens.scoring_api import rules
from risklens.scoring_api.features import CircuitBreaker
from risklens.scoring_api.main import build_state, create_app
from risklens.scoring_api.model import Model, feature_vector
from risklens.scoring_api.publisher import NullPublisher
from risklens.scoring_api.settings import Settings


def make_txn(**overrides) -> Transaction:
    base = dict(
        transaction_id=uuid.uuid4(),
        event_time=datetime.now(UTC),
        account_id="acc_000001",
        card_token="tok_abcdefgh1234",
        merchant_id="m_00001",
        merchant_category="grocery",
        amount=42.5,
        currency="AUD",
        channel="card_present",
        device_id="dev_aaaa",
        ip_country="AU",
        home_country="AU",
        region="AU-VIC",
        is_first_time_merchant=False,
    )
    base.update(overrides)
    return Transaction(**base)


class BrokenRedis:
    """Every call fails, like a Redis that was killed."""

    def pipeline(self, transaction=False):
        raise ConnectionError("redis down")

    async def set(self, *a, **k):
        raise ConnectionError("redis down")

    async def aclose(self):
        return None


@pytest.fixture
def redis():
    return fakeredis.FakeAsyncRedis()


async def make_client(redis_client, **settings_overrides):
    settings = Settings(model_path="does-not-exist.onnx", **settings_overrides)
    publisher = NullPublisher()
    state = build_state(settings, redis_client=redis_client, publisher=publisher)
    app = create_app(state)
    app.state.rl = state  # lifespan is not run by ASGITransport
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return client, publisher


# ---- schema -------------------------------------------------------------------
def test_schema_rejects_naive_time_and_card_numbers():
    with pytest.raises(ValueError):
        make_txn(event_time=datetime.now())
    with pytest.raises(ValueError):
        make_txn(card_token="4111111111111111")
    with pytest.raises(ValueError):
        make_txn(amount=0)


# ---- rules --------------------------------------------------------------------
def test_rules_pick_the_strictest_action():
    txn = make_txn(amount=2.0, ip_country="US")
    f = Features(attempts_5m=9, country_mismatch=True)
    action, fired = rules.evaluate(txn, f, frozenset())
    assert action == "decline"
    assert "R_CARD_TESTING" in fired


def test_disabled_rule_does_not_fire():
    txn = make_txn(merchant_id="m_blocked_001")
    action, fired = rules.evaluate(
        txn, Features(), frozenset({"m_blocked_001"}), disabled=frozenset({"R_BLOCKED_MERCHANT"})
    )
    assert action == "approve" and fired == []


# ---- API ----------------------------------------------------------------------
async def test_score_approves_a_normal_payment(redis):
    client, publisher = await make_client(redis)
    txn = make_txn()
    resp = await client.post("/v1/score", json=txn.model_dump(mode="json"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "approve"
    assert body["degraded"] is False
    assert len(publisher.events) == 1


async def test_repeated_request_returns_same_decision(redis):
    client, publisher = await make_client(redis)
    txn = make_txn(merchant_id="m_blocked_001")
    first = (await client.post("/v1/score", json=txn.model_dump(mode="json"))).json()
    second = (await client.post("/v1/score", json=txn.model_dump(mode="json"))).json()
    assert first["decision"] == second["decision"] == "decline"
    assert second["idempotent_replay"] is True
    assert len(publisher.events) == 1  # the replay is not published twice


async def test_redis_down_degrades_to_rules_only():
    client, publisher = await make_client(BrokenRedis())
    txn = make_txn(merchant_id="m_blocked_001")
    body = (await client.post("/v1/score", json=txn.model_dump(mode="json"))).json()
    assert body["degraded"] is True
    assert body["decision"] == "decline"  # rules still work without features
    assert body["model_version"].endswith("+rules_only")


async def test_invalid_payload_is_rejected(redis):
    client, _ = await make_client(redis)
    resp = await client.post("/v1/score", json={"amount": -1})
    assert resp.status_code == 422


# ---- breaker ------------------------------------------------------------------
def test_breaker_opens_after_threshold():
    b = CircuitBreaker(threshold=3, cooldown_s=60)
    for _ in range(3):
        b.record_failure()
    assert b.state == "open" and not b.allow()
    b.record_success()
    assert b.state == "closed"


# ---- updater + features end to end -------------------------------------------
async def test_velocity_window_feeds_back_into_scoring(redis):
    client, publisher = await make_client(redis)
    updater = FeatureUpdater(redis)
    now = datetime.now(UTC)
    for i in range(6):
        txn = make_txn(event_time=now + timedelta(seconds=i))
        await client.post("/v1/score", json=txn.model_dump(mode="json"))
        await updater.apply([publisher.events[-1]])
    last = make_txn(event_time=now + timedelta(seconds=7))
    body = (await client.post("/v1/score", json=last.model_dump(mode="json"))).json()
    assert "R_VELOCITY_1M" in body["rules_fired"]
    assert body["decision"] == "decline"


async def test_updater_is_idempotent(redis):
    updater = FeatureUpdater(redis)
    txn = make_txn()
    from risklens.common.schemas import Decision

    ev = DecisionEvent(
        transaction=txn,
        features=Features(),
        decision=Decision(
            transaction_id=txn.transaction_id,
            decision="approve",
            score=None,
            reason_codes=[],
            rules_fired=[],
            model_version="none",
            degraded=False,
            latency_ms=1.0,
        ),
        decided_at=datetime.now(UTC),
    )
    assert await updater.apply([ev]) == 1
    assert await updater.apply([ev, ev]) == 0  # replays change nothing
    assert await redis.zcard(f"vel:{txn.card_token}") == 1
    assert float(await redis.hget(f"amt:{txn.card_token}", "count")) == 1


# ---- model --------------------------------------------------------------------
def test_shipped_model_ranks_card_testing_above_a_normal_payment():
    model = Model("models/model.onnx")
    assert model.loaded and model.version.startswith("logreg-")
    normal = model.score(feature_vector(make_txn(), Features()))
    burst = make_txn(amount=1.2, channel="online")
    risky = model.score(
        feature_vector(burst, Features(attempts_1m=9, attempts_5m=12, first_seen_device=True))
    )
    assert 0 <= normal < risky <= 1


def test_top_factors_explain_what_raised_the_score():
    model = Model("models/model.onnx")
    txn = make_txn(amount=900, channel="online", merchant_category="gift_cards")
    factors = model.top_factors(feature_vector(txn, Features(first_seen_device=True)))
    assert 0 < len(factors) <= 3
    assert "is_online" in factors
