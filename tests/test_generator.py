from itertools import islice

from risklens.generator.synthetic import SyntheticGenerator


def test_generator_is_deterministic_and_valid():
    a = [e.txn.amount for e in islice(SyntheticGenerator(seed=1).events(), 200)]
    b = [e.txn.amount for e in islice(SyntheticGenerator(seed=1).events(), 200)]
    assert a == b


def test_fraud_rate_is_rare_but_present():
    events = list(islice(SyntheticGenerator(seed=3, fraud_rate=0.01).events(), 20_000))
    rate = sum(e.is_fraud for e in events) / len(events)
    assert 0.003 < rate < 0.03


def test_drift_adds_a_new_pattern():
    events = islice(SyntheticGenerator(seed=5, fraud_rate=0.05, drift=True).events(), 20_000)
    assert any(e.pattern == "wallet_mule" for e in events)


def test_no_card_numbers_anywhere():
    for e in islice(SyntheticGenerator(seed=2).events(), 500):
        assert e.txn.card_token.startswith("tok_")
        # A card number would be 13 to 19 digits. A token is never all digits.
        assert not e.txn.card_token[4:].isdigit()
