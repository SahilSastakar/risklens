"""Explainable rules. Each rule has a code, a severity and a plain description."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from risklens.common.schemas import DecisionLabel, Features, Transaction

SEVERITY: dict[DecisionLabel, int] = {"approve": 0, "step_up": 1, "decline": 2}


@dataclass(frozen=True)
class Rule:
    code: str
    action: DecisionLabel
    description: str
    check: Callable[[Transaction, Features, frozenset[str]], bool]


RULES: tuple[Rule, ...] = (
    Rule(
        "R_BLOCKED_MERCHANT",
        "decline",
        "Merchant is on the blocked list",
        lambda t, f, blocked: t.merchant_id in blocked,
    ),
    Rule(
        "R_VELOCITY_1M",
        "decline",
        "5 or more earlier attempts on this card in the last minute",
        lambda t, f, _: f.attempts_1m >= 5,
    ),
    Rule(
        "R_CARD_TESTING",
        "decline",
        "8 or more attempts in 5 minutes with a small amount (card testing)",
        lambda t, f, _: f.attempts_5m >= 8 and t.amount < 5,
    ),
    Rule(
        "R_IMPOSSIBLE_TRAVEL",
        "step_up",
        "Card used from a different country within the last hour",
        lambda t, f, _: f.impossible_travel,
    ),
    Rule(
        "R_GEO_HIGH_AMOUNT",
        "step_up",
        "IP country differs from home country and amount is above 1,000",
        lambda t, f, _: f.country_mismatch and t.amount > 1000,
    ),
    Rule(
        "R_NEW_DEVICE_HIGH_AMOUNT",
        "step_up",
        "First-seen device and amount is more than 5x the card average",
        lambda t, f, _: f.first_seen_device and f.amount_over_avg > 5,
    ),
)


def evaluate(
    txn: Transaction,
    features: Features,
    blocked_merchants: frozenset[str],
    disabled: frozenset[str] = frozenset(),
) -> tuple[DecisionLabel, list[str]]:
    """Return the strictest action among the rules that fired, and their codes."""
    action: DecisionLabel = "approve"
    fired: list[str] = []
    for rule in RULES:
        if rule.code in disabled:
            continue
        if rule.check(txn, features, blocked_merchants):
            fired.append(rule.code)
            if SEVERITY[rule.action] > SEVERITY[action]:
                action = rule.action
    return action, fired


def strictest(a: DecisionLabel, b: DecisionLabel) -> DecisionLabel:
    return a if SEVERITY[a] >= SEVERITY[b] else b
