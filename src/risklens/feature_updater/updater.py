"""Applies decision events to the online feature windows in Redis.

Idempotent: a Lua script sets a per-transaction marker with SET NX and applies
the update only if the marker was new. Event Hubs gives at-least-once delivery,
so a replayed event after a crash or rebalance changes nothing. That is how
at-least-once delivery gives exactly-once effects.

One pipeline per batch: one Redis round trip for up to a few hundred events.
"""

from __future__ import annotations

from redis.asyncio import Redis

from risklens.common import keys
from risklens.common.schemas import DecisionEvent

APPLY_LUA = """
-- KEYS: 1 marker, 2 velocity zset, 3 device-merchant zset, 4 amount hash,
--       5 account-device set, 6 geo hash
-- ARGV: 1 marker ttl, 2 event ts, 3 txn id, 4 merchant id, 5 amount,
--       6 device id, 7 ip country, 8 velocity window, 9 device window,
--       10 amount ttl, 11 device set ttl, 12 geo ttl
if not redis.call('SET', KEYS[1], '1', 'NX', 'EX', ARGV[1]) then
  return 0
end
local ts = tonumber(ARGV[2])
redis.call('ZADD', KEYS[2], ts, ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', ts - tonumber(ARGV[8]))
redis.call('EXPIRE', KEYS[2], tonumber(ARGV[8]) + 120)
redis.call('ZADD', KEYS[3], ts, ARGV[4])
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', ts - tonumber(ARGV[9]))
redis.call('EXPIRE', KEYS[3], tonumber(ARGV[9]) + 120)
redis.call('HINCRBYFLOAT', KEYS[4], 'sum', ARGV[5])
redis.call('HINCRBY', KEYS[4], 'count', 1)
redis.call('EXPIRE', KEYS[4], ARGV[10])
redis.call('SADD', KEYS[5], ARGV[6])
redis.call('EXPIRE', KEYS[5], ARGV[11])
-- Only move the last-seen location forward in event time (late events do not win).
local prev = redis.call('HGET', KEYS[6], 'ts')
if (not prev) or tonumber(prev) <= ts then
  redis.call('HSET', KEYS[6], 'country', ARGV[7], 'ts', ARGV[2])
  redis.call('EXPIRE', KEYS[6], ARGV[12])
end
return 1
"""


class FeatureUpdater:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self.script = redis.register_script(APPLY_LUA)

    async def apply(self, events: list[DecisionEvent]) -> int:
        """Apply a batch. Returns how many events were new (not duplicates)."""
        if not events:
            return 0
        pipe = self.redis.pipeline(transaction=False)
        for ev in events:
            t = ev.transaction
            await self.script(
                keys=[
                    keys.update_marker(str(t.transaction_id)),
                    keys.velocity(t.card_token),
                    keys.device_merchants(t.device_id),
                    keys.amount_stats(t.card_token),
                    keys.account_devices(t.account_id),
                    keys.last_geo(t.card_token),
                ],
                args=[
                    keys.UPDATE_MARKER_TTL_S,
                    t.event_time.timestamp(),
                    str(t.transaction_id),
                    t.merchant_id,
                    t.amount,
                    t.device_id,
                    t.ip_country,
                    keys.VELOCITY_WINDOW_S,
                    keys.DEVICE_WINDOW_S,
                    keys.AMOUNT_TTL_S,
                    keys.DEVICE_SET_TTL_S,
                    keys.GEO_TTL_S,
                ],
                client=pipe,
            )
        results = await pipe.execute()
        return sum(int(r) for r in results)
