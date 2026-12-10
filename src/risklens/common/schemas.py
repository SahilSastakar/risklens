"""Event and API contracts shared by every service.

The transaction schema is validated at the API boundary. Card numbers never
appear anywhere: the generator only produces opaque card tokens.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1"

Channel = Literal["card_present", "online", "wallet"]
DecisionLabel = Literal["approve", "step_up", "decline"]


class Transaction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1"] = SCHEMA_VERSION
    transaction_id: UUID
    event_time: datetime
    account_id: str = Field(min_length=1, max_length=64)
    card_token: str = Field(pattern=r"^tok_[A-Za-z0-9]{8,40}$")
    merchant_id: str = Field(min_length=1, max_length=64)
    merchant_category: str = Field(min_length=1, max_length=64)
    amount: float = Field(gt=0, le=1_000_000)
    currency: str = Field(min_length=3, max_length=3)
    channel: Channel
    device_id: str = Field(min_length=1, max_length=64)
    ip_country: str = Field(min_length=2, max_length=2)
    home_country: str = Field(min_length=2, max_length=2)
    region: str = Field(min_length=1, max_length=16)
    is_first_time_merchant: bool

    @field_validator("event_time")
    @classmethod
    def _must_have_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("event_time must include a timezone offset")
        return value


class Features(BaseModel):
    """Online features as they stood at decision time (before this event)."""

    attempts_1m: int = 0
    attempts_5m: int = 0
    attempts_60m: int = 0
    distinct_merchants_device_60m: int = 0
    amount_over_avg: float = 1.0
    first_seen_device: bool = False
    country_mismatch: bool = False
    impossible_travel: bool = False


class Decision(BaseModel):
    transaction_id: UUID
    decision: DecisionLabel
    score: float | None
    reason_codes: list[str]
    rules_fired: list[str]
    model_version: str
    degraded: bool
    idempotent_replay: bool = False
    latency_ms: float


class DecisionEvent(BaseModel):
    """What goes onto the decisions stream and into the ledger."""

    transaction: Transaction
    features: Features
    decision: Decision
    decided_at: datetime
