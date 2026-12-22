"""Bind-by-receipt helper for predicted-crypto-race-01.

Computes the deterministic nonce

    mf1: + base32(sha256("makefun predicted bind v1\\n" + slug + "\\n"
                         + makefun_account_id + "\\n" + agent_id))[:40]

(lowercase, unpadded), places one far-below-touch resting BTC-USD
limit buy (qty 0.0001, limit_price 1, gtc) carrying that nonce as its
client_order_id, and writes PREDICTED.json {handle, order, receipt}
at the repository root. The signed receipt in that file is what links
this make.fun entry to the fresh predicted.gg agent, with no OAuth.

Environment (never committed):
  CT_API_KEY              predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID      make.fun account id
  PREDICTED_AGENT_ID      predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE  predicted.gg handle
Optional:
  PREDICTED_API_URL       default https://api.predicted.gg
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-crypto-race-01"
BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
MAX_BIND_BYTES = 16_384


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest())
    return "mf1:" + encoded.decode().rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    nonce = bind_nonce(account_id, agent_id)
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        BASE + "/v1/orders",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": UA,
                 "Authorization": "Bearer " + key},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode()[:400]}", file=sys.stderr)
        return 1
    if not isinstance(accepted.get("order"), dict) or \
            not (accepted.get("receipt") or {}).get("signature"):
        print(f"unexpected bind response: {json.dumps(accepted)[:400]}", file=sys.stderr)
        return 1
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    size = out.stat().st_size
    if size > MAX_BIND_BYTES:
        print(f"PREDICTED.json is {size} bytes, over the {MAX_BIND_BYTES} cap",
              file=sys.stderr)
        return 1
    print(f"wrote {out} ({size} bytes) for @{handle}, nonce {nonce}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
