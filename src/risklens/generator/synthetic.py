"""Synthetic payment generator with injected fraud patterns.

All data is made up. Card numbers never exist: each card is an opaque token.
Fraud arrives as episodes (a burst of related events), at a base rate of
roughly 0.5 percent of events, because class imbalance is the real constraint.

Labels are returned next to each event but are NEVER sent to the scoring API.
They go to a separate labels file, the way chargebacks arrive separately and late.
"""

from __future__ import annotations

import math
import random
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from risklens.common.schemas import Transaction

REGIONS = ["AU-VIC", "AU-NSW", "AU-QLD", "AU-WA", "AU-SA", "AU-TAS", "AU-ACT", "AU-NT"]
REGION_WEIGHTS = [26, 32, 20, 10, 7, 2, 2, 1]
FOREIGN = ["NZ", "SG", "US", "GB", "IN", "ID", "NG", "RO"]
CATEGORIES = {
    "grocery": 30,
    "fuel": 12,
    "dining": 14,
    "retail": 14,
    "travel": 4,
    "utilities": 6,
    "electronics": 5,
    "gift_cards": 2,
    "crypto": 1,
    "money_transfer": 2,
    "health": 6,
    "entertainment": 4,
}
HIGH_RISK = ["gift_cards", "crypto", "electronics", "money_transfer"]


@dataclass
class Account:
    account_id: str
    card_token: str
    region: str
    devices: list[str]
    mean_amount: float


@dataclass
class Labelled:
    txn: Transaction
    is_fraud: bool
    pattern: str


def _token(rng: random.Random, n: int = 16) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    return "".join(rng.choice(alphabet) for _ in range(n))


class SyntheticGenerator:
    def __init__(
        self,
        seed: int = 7,
        n_accounts: int = 5000,
        n_merchants: int = 800,
        fraud_rate: float = 0.005,
        drift: bool = False,
    ) -> None:
        self.rng = random.Random(seed)
        self.fraud_rate = fraud_rate
        self.drift = drift
        rng = self.rng
        self.accounts = [
            Account(
                account_id=f"acc_{i:06d}",
                card_token=f"tok_{_token(rng)}",
                region=rng.choices(REGIONS, REGION_WEIGHTS)[0],
                devices=[f"dev_{_token(rng, 10)}" for _ in range(rng.choice([1, 1, 2]))],
                mean_amount=math.exp(rng.gauss(3.6, 0.6)),  # median about 37 AUD
            )
            for i in range(n_accounts)
        ]
        cats, weights = zip(*CATEGORIES.items(), strict=True)
        self.merchants = [(f"m_{i:05d}", rng.choices(cats, weights)[0]) for i in range(n_merchants)]
        self.seen_merchants: dict[str, set[str]] = {}

    # ---- building blocks -------------------------------------------------
    def _txn(
        self,
        acc: Account,
        *,
        amount: float,
        merchant: tuple[str, str] | None = None,
        device: str | None = None,
        ip_country: str = "AU",
        channel: str | None = None,
        now: datetime | None = None,
    ) -> Transaction:
        rng = self.rng
        merchant_id, category = merchant or rng.choice(self.merchants)
        seen = self.seen_merchants.setdefault(acc.account_id, set())
        first_time = merchant_id not in seen
        seen.add(merchant_id)
        return Transaction(
            transaction_id=uuid.UUID(int=rng.getrandbits(128), version=4),
            event_time=now or datetime.now(UTC),
            account_id=acc.account_id,
            card_token=acc.card_token,
            merchant_id=merchant_id,
            merchant_category=category,
            amount=round(max(amount, 0.5), 2),
            currency="AUD",
            channel=channel or rng.choices(["card_present", "online", "wallet"], [55, 30, 15])[0],
            device_id=device or rng.choice(acc.devices),
            ip_country=ip_country,
            home_country="AU",
            region=acc.region,
            is_first_time_merchant=first_time,
        )

    def _merchant_in(self, categories: list[str]) -> tuple[str, str]:
        options = [m for m in self.merchants if m[1] in categories]
        return self.rng.choice(options or self.merchants)

    # ---- episodes ----------------------------------------------------------
    def normal(self) -> list[Labelled]:
        acc = self.rng.choice(self.accounts)
        amount = acc.mean_amount * math.exp(self.rng.gauss(0, 0.5))
        ip = "AU" if self.rng.random() > 0.02 else self.rng.choice(FOREIGN[:2])  # travellers
        return [Labelled(self._txn(acc, amount=amount, ip_country=ip), False, "normal")]

    def card_testing(self) -> list[Labelled]:
        acc = self.rng.choice(self.accounts)
        n = self.rng.randint(8, 14)
        return [
            Labelled(
                self._txn(
                    acc,
                    amount=self.rng.uniform(0.5, 4.5),
                    channel="online",
                    device=f"dev_{_token(self.rng, 10)}",
                ),
                True,
                "card_testing",
            )
            for _ in range(n)
        ]

    def account_takeover(self) -> list[Labelled]:
        acc = self.rng.choice(self.accounts)
        device = f"dev_{_token(self.rng, 10)}"
        ip = self.rng.choice(FOREIGN) if self.rng.random() < 0.5 else "AU"
        return [
            Labelled(
                self._txn(
                    acc,
                    amount=acc.mean_amount * self.rng.uniform(6, 20),
                    device=device,
                    ip_country=ip,
                    channel="online",
                    merchant=self._merchant_in(HIGH_RISK),
                ),
                True,
                "account_takeover",
            )
            for _ in range(self.rng.randint(1, 3))
        ]

    def impossible_travel(self) -> list[Labelled]:
        acc = self.rng.choice(self.accounts)
        first = Labelled(self._txn(acc, amount=acc.mean_amount), False, "normal")
        second = Labelled(
            self._txn(
                acc,
                amount=acc.mean_amount * self.rng.uniform(2, 8),
                ip_country=self.rng.choice(FOREIGN[2:]),
                channel="card_present",
            ),
            True,
            "impossible_travel",
        )
        return [first, second]

    def high_risk_merchant(self) -> list[Labelled]:
        acc = self.rng.choice(self.accounts)
        return [
            Labelled(
                self._txn(
                    acc,
                    amount=self.rng.uniform(300, 2500),
                    channel="online",
                    merchant=self._merchant_in(["gift_cards", "crypto"]),
                ),
                True,
                "high_risk_merchant",
            )
        ]

    def wallet_mule(self) -> list[Labelled]:
        """Drift scenario: a new pattern that the model has never seen.

        One device, wallet channel, many different merchants, mid-size amounts.
        """
        acc = self.rng.choice(self.accounts)
        device = f"dev_{_token(self.rng, 10)}"
        return [
            Labelled(
                self._txn(acc, amount=self.rng.uniform(80, 400), device=device, channel="wallet"),
                True,
                "wallet_mule",
            )
            for _ in range(self.rng.randint(4, 8))
        ]

    # ---- stream ------------------------------------------------------------
    def episodes(self) -> Iterator[list[Labelled]]:
        fraud_kinds = [
            self.card_testing,
            self.account_takeover,
            self.impossible_travel,
            self.high_risk_merchant,
        ]
        weights = [2, 3, 2, 3]
        if self.drift:
            fraud_kinds.append(self.wallet_mule)
            weights.append(6)
        # Episodes carry several events each, so scale the episode probability down.
        episode_p = self.fraud_rate / 3.5
        while True:
            if self.rng.random() < episode_p:
                yield self.rng.choices(fraud_kinds, weights)[0]()
            else:
                yield self.normal()

    def events(self) -> Iterator[Labelled]:
        for episode in self.episodes():
            yield from episode
