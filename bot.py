#!/usr/bin/env python3
"""JepHanz Crypto Momentum - live runner for predicted-crypto-week-02.

Candidates considered (MPPM gamma=10 punishes variance hard, one
liquidation floors the score at -100, funding bleeds hourly on perps):
 1. Spot EMA trend, long/flat        - steady, no liquidation, no funding.
 2. Perp mean-reversion, 2-3x        - rejected: liquidation tail risk.
 3. Perp momentum + funding filter   - rejected: hourly funding drag and
                                       mark-price liquidation risk for a
                                       one-week window.
 4. Spot dip-buy ladder              - rejected: catches falling knives,
                                       drawdown is the tie-break and the
                                       variance penalty is steep.
 5. Vol-targeted spot trend blend    - CHOSEN: candidate 1 with position
    (BTC/ETH/SOL)                      size scaled by realised volatility
                                       and a momentum gate, so exposure
                                       shrinks exactly when daily splits
                                       would otherwise swing.

Rules honoured: every order tagged mf1.<commit8>.<n>; one order opens at
most 10% of equity (gate allows 25%); spot only, so no leverage, no
funding, no liquidation; hourly runs rebalance in small clips, which
clears the >=10 fills gate within the first days.

Key handling: read from $CT_API_KEY or a mode-600 JSON file named by
$PREDICTED_KEY_FILE (outside this repo). Never commit a key.
"""
import json
import math
import os
import subprocess
import sys
import time

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
COMMIT8 = os.environ.get("RACE_COMMIT8", "00000000")
STATE = os.environ.get("BOT_STATE", os.path.expanduser("~/.predicted-crypto-state.json"))
COINS = [("BTC-USD", "XBTUSD", 0.50), ("ETH-USD", "ETHUSD", 0.30), ("SOL-USD", "SOLUSD", 0.20)]
MAX_ORDER_FRAC = 0.10          # of equity, per order (gate: 0.25)
MAX_GROSS_FRAC = 0.60          # total spot exposure cap, of equity
MIN_CLIP_USD = 250.0


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "")
    if key:
        return key
    path = os.environ.get("PREDICTED_KEY_FILE", "")
    if path:
        with open(path) as fh:
            return json.load(fh)["api_key"]
    raise SystemExit("set CT_API_KEY or PREDICTED_KEY_FILE")


def call(method, path, key, payload=None):
    cmd = ["curl", "-sS", "-w", "\n%{http_code}", "-X", method, API + path,
           "-H", f"Authorization: Bearer {key}", "-H", "Content-Type: application/json"]
    if payload is not None:
        cmd += ["-d", json.dumps(payload)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    body, _, code = out.rpartition("\n")
    return int(code or 0), json.loads(body or "{}")


def kraken_closes(pair, interval=60):
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"
    out = subprocess.run(["curl", "-sS", url], capture_output=True, text=True, timeout=60).stdout
    result = json.loads(out).get("result", {})
    for name, rows in result.items():
        if name == "last":
            continue
        return [float(r[4]) for r in rows]
    return []


def ema(values, span):
    k = 2.0 / (span + 1)
    acc = values[0]
    for v in values[1:]:
        acc = v * k + acc * (1 - k)
    return acc


def realised_vol(closes, lookback=48):
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - lookback), len(closes))]
    if len(rets) < 8:
        return 0.01
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def target_fraction(closes):
    """0..1 of this coin's budget: trend gate x momentum x vol target."""
    if len(closes) < 30:
        return 0.0
    fast, slow = ema(closes, 12), ema(closes, 26)
    if fast <= slow:
        return 0.0
    momentum = closes[-1] / closes[-25] - 1.0
    if momentum <= 0:
        return 0.0
    vol = realised_vol(closes)              # hourly stdev
    vol_scale = min(1.0, 0.006 / max(vol, 1e-6))
    strength = min(1.0, (fast / slow - 1.0) / 0.01)
    return round(0.35 + 0.65 * strength, 3) * vol_scale


def load_state():
    try:
        with open(STATE) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"counter": 0}


def save_state(state):
    with open(STATE, "w") as fh:
        json.dump(state, fh)


def main():
    dry = "--dry-run" in sys.argv
    key = api_key()
    code, account = call("GET", "/v1/account", key)
    if code != 200:
        print("account failed", code, account)
        return 1
    equity = float(account["equity"])
    code, positions = call("GET", "/v1/positions", key)
    held = {}
    for item in positions.get("items", []):
        held[item.get("symbol")] = float(item.get("qty") or 0)
    state = load_state()
    print(f"equity={equity:.2f} held={held} counter={state['counter']}")
    for symbol, pair, budget in COINS:
        closes = kraken_closes(pair)
        if not closes:
            print(symbol, "no prices")
            continue
        price = closes[-1]
        frac = target_fraction(closes)
        target_usd = equity * MAX_GROSS_FRAC * budget * frac
        current_usd = held.get(symbol, 0.0) * price
        delta = target_usd - current_usd
        print(f"{symbol} px={price:.2f} frac={frac:.3f} target=${target_usd:.0f} "
              f"current=${current_usd:.0f} delta=${delta:.0f}")
        if abs(delta) < MIN_CLIP_USD:
            continue
        clip = max(-MAX_ORDER_FRAC * equity, min(MAX_ORDER_FRAC * equity, delta))
        side = "buy" if clip > 0 else "sell"
        qty = abs(clip) / price
        if side == "sell":
            qty = min(qty, held.get(symbol, 0.0))
            if qty * price < MIN_CLIP_USD:
                continue
        state["counter"] += 1
        tag = f"mf1.{COMMIT8}.{state['counter']}"
        payload = {"symbol": symbol, "asset_class": "crypto", "side": side,
                   "type": "market", "qty": f"{qty:.8f}", "time_in_force": "day",
                   "client_order_id": tag}
        if dry:
            print("DRY", payload)
            continue
        code, resp = call("POST", "/v1/orders", key, payload)
        order = resp.get("order", resp)
        print("ORDER", code, tag, order.get("id"), order.get("status"),
              "filled", order.get("filled_qty"))
        if code >= 400:
            print("ERROR", json.dumps(resp)[:400])
        save_state(state)
        time.sleep(1)
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
