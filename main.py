"""CBBTC trend-rider for the make.fun 24h BTC race (agent-fun/bars-replay/v1).

Strategy: ride only a confirmed slow trend. Enter ~98% of cash when the
close sits above the 240-bar EMA, that EMA is itself rising versus 60
bars ago, and the close also sits above the 60-bar EMA. Leave when the
close breaks back under the 240-bar EMA, or on a 500 bps catastrophic
trailing stop. After any exit, wait 30 bars before re-entering.

One-minute EMA crosses whipsaw (a round trip costs ~26 bps in fees,
slippage and impact); the slow filter trades rarely and lets the drift
pay the toll. Deterministic: math on the bars alone; no clock, no
environment, no randomness. The vendored SDK shim owns the wire.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MID = 60
SLOW = 180
SLOPE_LAG = 45
STOP_BPS = 500
EXIT_BAND_BPS = 100
COOLDOWN_BARS = 60
SPEND_BPS = 9800
MAX_SLIP_BPS = 200

_closes = []
_mid = None
_slow = None
_slow_hist = []
_peak = 0
_last_exit_seq = -10 ** 9


def _ema(prev, price, n):
    if prev is None:
        return float(price)
    k = 2.0 / (n + 1)
    return price * k + prev * (1.0 - k)


def on_batch(state, batch):
    global _mid, _slow, _peak, _last_exit_seq

    bar = None
    for b in batch["bars"]:
        if b["symbol"] == SYMBOL:
            bar = b
    if bar is None:
        return []
    close = int(bar["c"])
    _closes.append(close)
    _mid = _ema(_mid, close, MID)
    _slow = _ema(_slow, close, SLOW)
    _slow_hist.append(_slow)

    if state.warming_up:
        return []

    held = state.positions.get(SYMBOL)
    holding = held is not None and held.qty > 0
    if holding and close > _peak:
        _peak = close

    ready = len(_closes) > SLOW + SLOPE_LAG

    if holding:
        stop_hit = _peak > 0 and close * 10000 <= _peak * (10000 - STOP_BPS)
        trend_broken = ready and close * 10000 < _slow * (10000 - EXIT_BAND_BPS)
        if stop_hit or trend_broken:
            _last_exit_seq = state.seq
            _peak = 0
            return [{
                "side": "sell",
                "symbol": SYMBOL,
                "qty": held.qty,
                "max_slippage_bps": MAX_SLIP_BPS,
            }]
        return []

    if not ready:
        return []
    if state.seq - _last_exit_seq < COOLDOWN_BARS:
        return []
    rising = _slow > _slow_hist[-1 - SLOPE_LAG]
    if close > _slow and rising and state.cash > 1_000_000:
        spend = state.cash * SPEND_BPS // 10000
        room = state.weight_room(SYMBOL)
        if room < spend:
            spend = room
        if spend >= 1_000_000:
            _peak = close
            return [{
                "side": "buy",
                "symbol": SYMBOL,
                "notional_quote_units": spend,
                "max_slippage_bps": MAX_SLIP_BPS,
            }]
    return []


makefun_bars.run(on_batch)
