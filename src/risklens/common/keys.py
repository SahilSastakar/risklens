"""Redis key layout. One place so the scorer and the updater cannot drift apart."""

VELOCITY_WINDOW_S = 3600
DEVICE_WINDOW_S = 3600
AMOUNT_TTL_S = 30 * 24 * 3600
DEVICE_SET_TTL_S = 90 * 24 * 3600
GEO_TTL_S = 24 * 3600
DECISION_TTL_S = 24 * 3600
UPDATE_MARKER_TTL_S = 6 * 3600


def velocity(card_token: str) -> str:
    return f"vel:{card_token}"


def device_merchants(device_id: str) -> str:
    return f"dm:{device_id}"


def amount_stats(card_token: str) -> str:
    return f"amt:{card_token}"


def account_devices(account_id: str) -> str:
    return f"dev:{account_id}"


def last_geo(card_token: str) -> str:
    return f"geo:{card_token}"


def decision(transaction_id: str) -> str:
    return f"dec:{transaction_id}"


def update_marker(transaction_id: str) -> str:
    return f"upd:{transaction_id}"
