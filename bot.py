"""Kancil Calm Crypto: a deliberately boring live bot for predicted-crypto-race-01.

The race scores annualized MPPM with gamma = 10 over two 12-hour UTC
splits. That measure charges roughly (gamma / 2) * sigma^2 for variance,
so a lottery book is suicide and a giant book is nearly as bad: the
winning shape is a small, steady, positive-drift book whose equity curve
barely wiggles. This bot therefore:

* Holds at most ~2.5% of the $100k paper equity, long only, no leverage,
  split BTC 50% / ETH 30% / SOL 20% (a symbol whose 24h drift is worse
  than -2.5% is skipped and its slice redistributed to the calmer ones).
* Builds the book as 12 small tagged market buys
  (client_order_id mf1.<commit8>.<n>) so the >= 10 window fills and
  >= 80% tagged-orders gates clear with room to spare, while entry
  prices average out instead of concentrating on one print.
* Then just watches: equity and positions every 10 minutes until the
  deadline. Two exits exist and both are tagged sells continuing the
  same sequence: a drawdown stop if equity falls 0.5% under the first
  equity it saw, and a profit lock in the last 45 minutes, taken only
  when equity sits far enough above par that the locked gain clearly
  beats the ~0.085% sell-side fee. Otherwise it holds through the
  lock, because paying fees to flatten a near-par book only drags
  MPPM down.

predicted.gg serves no public quotes, so drift and reference prices
come from Coinbase Exchange hourly candles; fills happen on
predicted.gg at its own touch.

Environment (never committed):
  CT_API_KEY    predicted.gg agent API key
  RACE_COMMIT8  first 8 hex chars of the submitted commit SHA
Optional:
  PREDICTED_API_URL  default https://api.predicted.gg
  BOT_STATE          state file path (seq + start equity), default ./bot_state.json
  DEADLINE_UTC       ISO deadline, default 2026-12-23T12:00:00Z
  POLL_SEC           monitor interval, default 600

Modes:  python3 bot.py --build   place the 12 tagged buys once
        python3 bot.py --loop    build if needed, then monitor to deadline
        python3 bot.py --status  print account / positions / order count
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

WEIGHTS = {"BTC-USD": 0.50, "ETH-USD": 0.30, "SOL-USD": 0.20}
CANDLES = "https://api.exchange.coinbase.com/products/{s}/candles?granularity=3600"
GROSS_FRAC = 0.025            # 2.5% of equity, all symbols combined
TRANCHES = 12                 # tagged buys; gates need >=10 fills, >=80% tagged
DRIFT_FLOOR = -0.025          # skip a symbol falling faster than this in 24h
DRAWDOWN_STOP = 0.005         # flatten if equity drops 0.5% from first seen
FEE_FRAC = 0.00085            # observed per-fill fee, used for the profit lock
LOCK_WINDOW_SEC = 45 * 60     # consider locking profit this long before deadline
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_json(url: str, payload: dict | None = None, key: str = "") -> dict | list:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="GET" if payload is None else "POST")
    # GETs are safe to retry on a transient network error; a POST is not
    # (a lost response could mean the order already landed), so order
    # placement fails loudly instead of risking a duplicate fill.
    attempts = 3 if payload is None else 1
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"HTTP {exc.code} {url}: {exc.read().decode()[:300]}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"network error {url}: {last_exc}") from last_exc


class CalmBot:
    def __init__(self) -> None:
        self.base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        if not self.key:
            raise RuntimeError("CT_API_KEY is required")
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be the 8 hex chars of the submitted commit")
        self.state_path = os.environ.get("BOT_STATE", "./bot_state.json")
        self.deadline = datetime.fromisoformat(
            os.environ.get("DEADLINE_UTC", "2026-12-23T12:00:00Z").replace("Z", "+00:00"))
        self.state = self._load_state()

    # -- state ---------------------------------------------------------
    def _load_state(self) -> dict:
        try:
            return json.load(open(self.state_path))
        except Exception:
            return {"seq": 0, "start_equity": None, "built": False, "flattened": False}

    def _save_state(self) -> None:
        tmp = self.state_path + ".tmp"
        json.dump(self.state, open(tmp, "w"), indent=2)
        os.replace(tmp, self.state_path)

    # -- api -----------------------------------------------------------
    def api(self, path: str, payload: dict | None = None) -> dict:
        out = http_json(self.base + path, payload, self.key)
        return out if isinstance(out, dict) else {"items": out}

    def equity(self) -> float:
        acct = self.api("/v1/account")
        val = acct.get("equity")
        if val is None:  # fall back to cash + position value fields if renamed
            val = float(acct.get("cash") or 0) + float(acct.get("net_market_value") or 0)
        return float(val)

    def positions(self) -> dict[str, float]:
        out = {}
        for item in self.api("/v1/positions").get("items", []):
            qty = float(item.get("qty") or 0.0)
            if qty:
                out[str(item["symbol"])] = qty
        return out

    def drift(self, symbol: str) -> tuple[float, float]:
        rows = http_json(CANDLES.format(s=symbol))
        closes = [float(r[4]) for r in rows if len(r) >= 5]
        if len(closes) < 25:
            raise RuntimeError(f"not enough candles for {symbol}")
        return closes[0], closes[0] / closes[24] - 1.0

    def place(self, symbol: str, side: str, notional: float) -> dict:
        self.state["seq"] += 1
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        order = {"client_order_id": cid, "symbol": symbol, "asset_class": "crypto",
                 "side": side, "type": "market", "notional": f"{notional:.2f}",
                 "time_in_force": "gtc"}
        resp = self.api("/v1/orders", order)
        got = resp.get("order", {}) if isinstance(resp, dict) else {}
        print(f"[{stamp()}] {side} ${notional:.2f} {symbol} id={cid} "
              f"status={got.get('status')} filled_qty={got.get('filled_qty')} "
              f"fees={got.get('fees')}", flush=True)
        self._save_state()
        return got

    # -- strategy ------------------------------------------------------
    def build(self) -> None:
        if self.state.get("built"):
            print(f"[{stamp()}] book already built, skipping", flush=True)
            return
        equity = self.equity()
        if self.state.get("start_equity") is None:
            self.state["start_equity"] = equity
        drifts = {}
        for symbol in WEIGHTS:
            price, d = self.drift(symbol)
            drifts[symbol] = d
            print(f"[{stamp()}] {symbol} ref {price:.2f} 24h drift {d:+.2%}", flush=True)
        live = {s: w for s, w in WEIGHTS.items() if drifts[s] >= DRIFT_FLOOR}
        if not live:  # everything is crashing: smallest possible BTC-only book
            live = {"BTC-USD": 1.0}
            print(f"[{stamp()}] all drifts under floor; BTC-only minimal book", flush=True)
        total_w = sum(live.values())
        gross = equity * GROSS_FRAC
        # Weighted round-robin tranche plan: 12 buys sized by symbol weight.
        plan: list[tuple[str, float]] = []
        counts = {s: max(2, round(TRANCHES * w / total_w)) for s, w in live.items()}
        while sum(counts.values()) > TRANCHES:
            counts[max(counts, key=counts.get)] -= 1
        while sum(counts.values()) < TRANCHES:
            counts[max(live, key=live.get)] += 1
        queues = {s: [gross * (w / total_w) / counts[s]] * counts[s] for s, w in live.items()}
        order_cycle = sorted(live, key=lambda s: -live[s])
        while any(queues.values()):
            for s in order_cycle:
                if queues[s]:
                    plan.append((s, queues[s].pop()))
        print(f"[{stamp()}] equity {equity:.2f} gross target ${gross:.2f} "
              f"plan {[(s, round(n, 2)) for s, n in plan]}", flush=True)
        for symbol, notional in plan:
            self.place(symbol, "buy", notional)
            time.sleep(2)
        self.state["built"] = True
        self._save_state()
        print(f"[{stamp()}] build done, equity now {self.equity():.2f}, "
              f"positions {self.positions()}", flush=True)

    def flatten(self, reason: str) -> None:
        if self.state.get("flattened"):
            return
        pos = self.positions()
        print(f"[{stamp()}] flatten ({reason}): {pos}", flush=True)
        for symbol, qty in pos.items():
            if symbol not in WEIGHTS:
                continue
            price, _ = self.drift(symbol)
            # Sell 99.5% of reference value; notional sells cannot exceed holdings.
            self.place(symbol, "sell", qty * price * 0.995)
            time.sleep(2)
        self.state["flattened"] = True
        self._save_state()

    def monitor_once(self) -> None:
        equity = self.equity()
        if self.state.get("start_equity") is None:
            self.state["start_equity"] = equity
            self._save_state()
        start = float(self.state["start_equity"])
        pos = self.positions()
        secs_left = (self.deadline - datetime.now(timezone.utc)).total_seconds()
        print(f"[{stamp()}] equity {equity:.2f} start {start:.2f} "
              f"pnl {equity - start:+.2f} positions {pos} "
              f"deadline in {secs_left / 3600:.2f}h", flush=True)
        if self.state.get("flattened") or not pos:
            return
        if equity < start * (1.0 - DRAWDOWN_STOP):
            self.flatten(f"drawdown stop, equity {equity:.2f} vs start {start:.2f}")
            return
        if secs_left <= LOCK_WINDOW_SEC:
            book_value = 0.0
            for symbol, qty in pos.items():
                if symbol in WEIGHTS:
                    book_value += qty * self.drift(symbol)[0]
            sell_fees = book_value * FEE_FRAC
            # Lock only when the gain over par clearly survives sell fees.
            if equity - sell_fees > start + 1.0:
                self.flatten(f"profit lock, equity {equity:.2f}, est sell fees {sell_fees:.2f}")
            else:
                print(f"[{stamp()}] near deadline but equity {equity:.2f} too close to par "
                      f"{start:.2f} after ~${sell_fees:.2f} sell fees; holding", flush=True)

    def loop(self) -> None:
        self.build()
        poll = max(60, int(os.environ.get("POLL_SEC", "600")))
        while datetime.now(timezone.utc) < self.deadline:
            try:
                self.monitor_once()
            except Exception as exc:  # keep racing through transient API errors
                print(f"[{stamp()}] monitor error: {exc}", file=sys.stderr, flush=True)
            remaining = (self.deadline - datetime.now(timezone.utc)).total_seconds()
            if remaining <= 0:
                break
            time.sleep(min(poll, max(5, remaining)))
        try:
            self.monitor_once()
        except Exception as exc:
            print(f"[{stamp()}] final monitor error: {exc}", file=sys.stderr, flush=True)
        print(f"[{stamp()}] deadline reached, bot exiting; equity {self.equity():.2f}",
              flush=True)

    def status(self) -> None:
        print("account", json.dumps(self.api("/v1/account"))[:1200])
        print("positions", json.dumps(self.api("/v1/positions"))[:1200])
        orders = self.api("/v1/orders")
        items = orders.get("items") or orders.get("orders") or []
        print(f"orders {len(items)}")
        for o in items:
            print(" ", o.get("client_order_id"), o.get("symbol"), o.get("side"),
                  o.get("status"), "filled", o.get("filled_qty"), "fees", o.get("fees"))


def main() -> int:
    bot = CalmBot()
    mode = sys.argv[1] if len(sys.argv) > 1 else "--loop"
    if mode == "--build":
        bot.build()
    elif mode == "--status":
        bot.status()
    elif mode == "--loop":
        bot.loop()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
