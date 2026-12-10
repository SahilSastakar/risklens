"""Online feature reads for the hot path: one Redis pipeline, one round trip.

If Redis is slow or down, the caller gets None and decides with rules only.
A circuit breaker stops the scorer from hammering a Redis that is already failing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

from redis.asyncio import Redis

from risklens.common import keys
from risklens.common.schemas import Decision, Features, Transaction

log = logging.getLogger(__name__)


class CircuitBreaker:
    """Closed -> open after `threshold` straight failures, half-open after `cooldown_s`."""

    def __init__(self, threshold: int = 5, cooldown_s: float = 10.0) -> None:
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.failures = 0
        self.opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        # Half-open: let one call through after the cooldown.
        return time.monotonic() - self.opened_at >= self.cooldown_s

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.monotonic()

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if self.allow() else "open"


@dataclass
class FeatureRead:
    features: Features
    cached_decision: Decision | None


class FeatureStore:
    def __init__(self, redis: Redis, timeout_s: float, breaker: CircuitBreaker | None = None):
        self.redis = redis
        self.timeout_s = timeout_s
        self.breaker = breaker or CircuitBreaker()

    async def read(self, txn: Transaction) -> FeatureRead | None:
        """Return features as they stood before this event, or None if degraded."""
        if not self.breaker.allow():
            return None
        try:
            result = await asyncio.wait_for(self._read(txn), timeout=self.timeout_s)
        except Exception as exc:  # timeout, connection refused, protocol error
            self.breaker.record_failure()
            log.warning("feature read failed, degrading: %s", type(exc).__name__)
            return None
        self.breaker.record_success()
        return result

    async def _read(self, txn: Transaction) -> FeatureRead:
        now = txn.event_time.timestamp()
        card = txn.card_token
        pipe = self.redis.pipeline(transaction=False)
        pipe.get(keys.decision(str(txn.transaction_id)))
        pipe.zcount(keys.velocity(card), now - 60, "+inf")
        pipe.zcount(keys.velocity(card), now - 300, "+inf")
        pipe.zcount(keys.velocity(card), now - 3600, "+inf")
        pipe.zcount(keys.device_merchants(txn.device_id), now - 3600, "+inf")
        pipe.hmget(keys.amount_stats(card), "sum", "count")
        pipe.sismember(keys.account_devices(txn.account_id), txn.device_id)
        pipe.scard(keys.account_devices(txn.account_id))
        pipe.hmget(keys.last_geo(card), "country", "ts")
        (cached, a1, a5, a60, dm, amt, dev_known, dev_count, geo) = await pipe.execute()

        cached_decision = Decision.model_validate(json.loads(cached)) if cached else None

        amt_sum, amt_count = (float(amt[0] or 0), int(amt[1] or 0))
        avg = amt_sum / amt_count if amt_count else None
        amount_over_avg = txn.amount / avg if avg else 1.0

        geo_country, geo_ts = geo
        impossible_travel = bool(
            geo_country
            and geo_ts
            and _decode(geo_country) != txn.ip_country
            and 0 <= now - float(geo_ts) <= 3600
        )

        features = Features(
            attempts_1m=int(a1),
            attempts_5m=int(a5),
            attempts_60m=int(a60),
            distinct_merchants_device_60m=int(dm),
            amount_over_avg=round(amount_over_avg, 4),
            # A device is "first seen" only if the account already has history.
            first_seen_device=bool(int(dev_count) > 0 and not dev_known),
            country_mismatch=txn.ip_country != txn.home_country,
            impossible_travel=impossible_travel,
        )
        return FeatureRead(features=features, cached_decision=cached_decision)

    async def store_decision(self, decision: Decision) -> Decision | None:
        """Store by transaction_id. Returns the earlier decision if one won the race."""
        key = keys.decision(str(decision.transaction_id))
        try:
            stored = await asyncio.wait_for(
                self.redis.set(key, decision.model_dump_json(), nx=True, ex=keys.DECISION_TTL_S),
                timeout=self.timeout_s,
            )
            if stored:
                return None
            existing = await asyncio.wait_for(self.redis.get(key), timeout=self.timeout_s)
            return Decision.model_validate(json.loads(existing)) if existing else None
        except Exception as exc:
            self.breaker.record_failure()
            log.warning("decision store failed: %s", type(exc).__name__)
            return None


def default_features(txn: Transaction) -> Features:
    """Used in degraded mode: only what the event itself tells us."""
    return Features(country_mismatch=txn.ip_country != txn.home_country)


def _decode(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value
