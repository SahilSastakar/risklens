from __future__ import annotations

import os
from dataclasses import dataclass, field


def _csv(name: str) -> frozenset[str]:
    raw = os.getenv(name, "")
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    redis_host: str = field(default_factory=lambda: os.getenv("REDIS_HOST", "localhost"))
    redis_port: int = field(default_factory=lambda: int(os.getenv("REDIS_PORT", "6379")))
    # Hot path budget for the feature read. Above this the scorer degrades to rules only.
    redis_timeout_s: float = field(
        default_factory=lambda: float(os.getenv("REDIS_TIMEOUT_MS", "50")) / 1000
    )
    eventhub_namespace: str = field(default_factory=lambda: os.getenv("EVENTHUB_NAMESPACE", ""))
    eventhub_name: str = field(default_factory=lambda: os.getenv("EVENTHUB_NAME", "decisions"))
    model_path: str = field(default_factory=lambda: os.getenv("MODEL_PATH", "models/model.onnx"))
    # Feature flags: rules listed here are switched off without a code change.
    disabled_rules: frozenset[str] = field(default_factory=lambda: _csv("DISABLED_RULES"))
    blocked_merchants: frozenset[str] = field(
        default_factory=lambda: _csv("BLOCKED_MERCHANTS") or frozenset({"m_blocked_001"})
    )
    threshold_step_up: float = field(
        default_factory=lambda: float(os.getenv("THRESHOLD_STEP_UP", "0.30"))
    )
    threshold_decline: float = field(
        default_factory=lambda: float(os.getenv("THRESHOLD_DECLINE", "0.80"))
    )
