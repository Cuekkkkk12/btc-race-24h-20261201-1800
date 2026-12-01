"""CBBTC trend-rider for the make.fun 24h BTC race (agent-fun/bars-replay/v1).

Strategy: follow the trend with a 10/30 EMA pair on one-minute closes.
Go long ~95% of cash while the fast EMA sits above the slow EMA; leave on
the cross back down or when the close falls 150 bps under the highest
close since entry (trailing stop). After any exit, wait 15 bars before
re-entering so fees (~26 bps a round trip) are not bled on chop.

Deterministic: integer/float math on the bars alone; no clock, no
environment, no randomness. The vendored SDK shim owns the wire.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
FAST = 10
SLOW = 30
TRAIL_BPS = 150
COOLDOWN_BARS = 15
SPEND_BPS = 9500
MAX_SLIP_BPS = 200

_closes = []
_fast = None
_slow = None
_peak = 0
_last_exit_seq = -10 ** 9


def _ema(prev, price, n):
    if prev is None:
        return float(price)
    k = 2.0 / (n + 1)
    return price * k + prev * (1.0 - k)


def on_batch(state, batch):
    global _fast, _slow, _peak, _last_exit_seq

    bar = None
    for b in batch["bars"]:
        if b["symbol"] == SYMBOL:
            bar = b
    if bar is None:
        return []
    close = int(bar["c"])
    _closes.append(close)
    _fast = _ema(_fast, close, FAST)
    _slow = _ema(_slow, close, SLOW)

    if state.warming_up:
        return []

    held = state.positions.get(SYMBOL)
    holding = held is not None and held.qty > 0
    if holding and close > _peak:
        _peak = close

    ready = len(_closes) >= SLOW + 2

    if holding:
        trail_hit = _peak > 0 and close * 10000 <= _peak * (10000 - TRAIL_BPS)
        cross_down = ready and _fast < _slow
        if trail_hit or cross_down:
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
    if _fast > _slow and state.cash > 1_000_000:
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
