"""Failure drill: send three broken events to the decisions hub.

The updater should log them and carry on. The silver notebook should put them in
the quarantine table with a reason each. Uses the Event Hubs REST API over HTTPS.

    EH_KEY_NAME=<policy> EH_KEY=<key> python scripts/send_poison.py
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import UTC, datetime
from urllib.parse import quote_plus

import httpx

HUB = "https://evhns-risklens-8fvp4e.servicebus.windows.net/decisions"

def sas_token(uri: str, key_name: str, key: str) -> str:
    expiry = int(time.time()) + 600
    encoded = quote_plus(uri)
    digest = hmac.new(key.encode(), f"{encoded}\n{expiry}".encode(), hashlib.sha256).digest()
    signature = quote_plus(base64.b64encode(digest))
    return f"SharedAccessSignature sr={encoded}&sig={signature}&se={expiry}&skn={key_name}"

def main() -> None:
    marker = f"poison-drill-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    bad = [
        f"{{not json {marker}",
        json.dumps({"transaction": {"amount": 10.0}, "note": marker}),
        json.dumps({"transaction": {"transaction_id": marker, "amount": -5.0}}),
    ]
    token = sas_token(HUB, os.environ["EH_KEY_NAME"], os.environ["EH_KEY"])
    with httpx.Client(timeout=30, headers={"Authorization": token}) as client:
        for body in bad:
            client.post(f"{HUB}/partitions/0/messages", content=body).raise_for_status()
    print(f"sent {len(bad)} broken events, marker {marker}")

if __name__ == "__main__":
    main()
