"""Washout Dip Rider — Exact-Cap Causal Rotation.

bars-replay/v1 strategy: cash by default; buy only causal washout dips
(8-bar drop + EMA dislocation, capitulation flushes) at the exact venue
weight cap, bank the mean reversion quickly, and keep a small trend
sleeve plus an activity floor so a quiet 72-bar window still trades.
Every signal uses closes up to the current bar only. Deterministic,
standard-library only.
"""

import math
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
)
import makefun_bars  # noqa: E402  (vendor shim)

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
MICRO = 1_000_000  # micro-USDC per dollar

HISTORY_CAP = 240
MAX_SEATS = 4              # concentrated dip seats
MAX_BUYS_PER_BAR = 2
MAX_ORDERS_PER_BAR = 16
MIN_BUY = 200 * MICRO

# --- washout entry signals (all causal, closes only) ---
DIP_RET8 = -0.030          # deep dip: -3.0% over 8 bars
DIP_RET12 = -0.025         # confirmed by -2.5% over 12 bars
DIP_DISLOCATION = -0.020   # close at least 2.0% below EMA24
FLUSH_RET4 = -0.025        # capitulation: -2.5% over 4 bars ...
FLUSH_RET24 = -0.050       # ... inside a -5.0% 24-bar slide
MIN_WASHOUT_BREADTH = 3    # at least 3 of 7 symbols ret8 < 0 ...
IDIO_RET8 = -0.050         # ... unless this symbol alone is -5% / 8 bars
MAX_SIGMA = 0.060          # skip chaos tape unless the dip is extreme
REENTRY_RET8 = -0.040      # after an exit, re-entry needs a deeper dip
COOLDOWN_BARS = 6          # per-symbol pause after any exit
STOP_COOLDOWN_BARS = 14    # longer pause after a stop-loss exit
STABILIZE_RET1 = -0.012    # last bar not in freefall, unless extreme
EXTREME_RET8 = -0.060      # extreme washout may skip stabilization
# Regime sizing: in a broad persistent slide, dip seats shrink instead of
# repeatedly catching the knife at exact cap.
REGIME_RET24_SOFT = -0.050   # median ret24 below this: half-size seats
REGIME_RET24_HARD = -0.100   # below this: third-size seats
DD_SOFT = 0.06               # equity DD past this halves new seats
DD_HARD = 0.10               # past this, seats shrink to a third

# --- sizing: exact venue cap, fee/impact aware ---
CAP_FRACTION = 0.99        # 99% of weight room leaves fee room
IMPACT_TARGET_BPS = 60     # shrink size until impact is near this
IMPACT_MAX_BPS = 150       # skip if impact stays above this at min size
MIN_EDGE_RATIO = 8.0       # dislocation must dwarf round-trip cost
ROUND_TRIP_BPS = 30        # fee + slippage proxy, both ways
BUY_SLIPPAGE_BPS = 250     # next-open dip bounces gap through tight caps
SELL_SLIPPAGE_BPS = 250

# --- exits: bank reversion, cut knives ---
TAKE_PROFIT = 0.035
STOP_LOSS = -0.050
RECOVERY_PNL = 0.012       # bank once dislocation has healed ...
RECOVERY_DISLOCATION = -0.005
TRAIL_ARM_PNL = 0.025      # trailing bank arms at +2.5% peak pnl
TRAIL_DROP = 0.018         # exit 1.8% below the peak close
KNIFE_BARS = 8             # held this long, still falling: cut
KNIFE_PNL = -0.020
KNIFE_RET8 = -0.030
TIME_STOP_BARS = 30

# --- trend sleeve: one small seat so uptrends are not sat out ---
TREND_SIZE = 0.10
TREND_MIN_BREADTH = 5      # at least 5 of 7 symbols ret12 > 0
TREND_MIN_RET12 = 0.040
TREND_TAKE_PROFIT = 0.050
TREND_STOP_LOSS = -0.040
TREND_TIME_STOP = 24

# --- activity floor: clear the 8-trade guardrail in quiet tape ---
ACTIVITY_MIN_BARS = 48
ACTIVITY_MAX_ORDERS = 6
ACTIVITY_GAP_BARS = 12
ACTIVITY_SIZE = 0.15

DD_LIMIT = 0.12            # equity drawdown > 12%: flatten + cool down
DD_COOLDOWN_BARS = 12

# --- module state (reset by reimport; fully deterministic) ---
_history = {s: [] for s in SYMBOLS}      # closes, oldest first
_last_t = {}                             # symbol -> last bar timestamp
_entries = {}                            # symbol -> entry tracking dict
_pending = {}                            # symbol -> intended entry
_cooldown_until = {}                     # symbol -> seq when re-entry opens
_bars_seen = 0
_orders_placed = 0
_last_order_seq = -10 ** 9
_peak_equity = 0
_dd_cooldown_until = -10 ** 9


def _record(batch):
    """Append closes from this batch to per-symbol history."""
    bars = batch.get("bars") or []
    for bar in sorted(bars, key=lambda b: str(b.get("symbol", ""))):
        sym = bar.get("symbol")
        if sym not in _history:
            continue
        try:
            close = float(bar.get("c"))
        except (TypeError, ValueError):
            continue
        if close <= 0:
            continue
        t = bar.get("t")
        hist = _history[sym]
        if t is not None and _last_t.get(sym) == t and hist:
            hist[-1] = close  # same bar re-delivered: replace, don't append
        else:
            hist.append(close)
            if len(hist) > HISTORY_CAP:
                del hist[: len(hist) - HISTORY_CAP]
        _last_t[sym] = t


def _ret(sym, n):
    hist = _history[sym]
    if len(hist) < n + 1 or hist[-n - 1] <= 0:
        return None
    return hist[-1] / hist[-n - 1] - 1.0


def _ema(sym, period):
    hist = _history[sym]
    if len(hist) < period:
        return None
    k = 2.0 / (period + 1)
    value = sum(hist[:period]) / period
    for price in hist[period:]:
        value = price * k + value * (1.0 - k)
    return value


def _dislocation(sym):
    """Close versus EMA24 (EMA12 on short history), or None."""
    if not _history[sym]:
        return None
    ema = _ema(sym, 24)
    if ema is None:
        ema = _ema(sym, 12)
    if ema is None or ema <= 0:
        return None
    return _history[sym][-1] / ema - 1.0


def _sigma(sym):
    """Stdev of hourly log returns over the last 24 returns, or None."""
    hist = _history[sym][-25:]
    if len(hist) < 9:
        return None
    rets = [math.log(hist[i] / hist[i - 1]) for i in range(1, len(hist))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return math.sqrt(var)


def _position_value(state, sym):
    holding = state.positions.get(sym)
    if holding is None:
        return 0
    try:
        return int(state.value(sym, holding.qty))
    except Exception:
        return int(getattr(holding, "cost", 0) or 0)


def _buy_amount(state, sym, target, spent_this_bar):
    """Clamp a desired buy by cap, cash and impact; 0 to skip."""
    amount = int(target)
    try:
        room = state.weight_room(sym)
    except Exception:
        room = None
    if room is not None:
        amount = min(amount, int(CAP_FRACTION * int(room)))
    amount = min(amount, int(0.99 * int(state.cash)) - spent_this_bar)
    if amount < MIN_BUY:
        return 0
    # Impact-aware shrink: size down toward the target impact instead of
    # paying whatever the pool charges at exact-cap size.
    try:
        impact = state.impact_bps(sym, amount)
    except Exception:
        impact = None
    if impact is not None and int(impact) > IMPACT_TARGET_BPS:
        shrunk = int(amount * IMPACT_TARGET_BPS / int(impact))
        if shrunk >= MIN_BUY:
            amount = shrunk
            try:
                impact = state.impact_bps(sym, amount)
            except Exception:
                impact = None
        if impact is not None and int(impact) > IMPACT_MAX_BPS:
            return 0
    return amount if amount >= MIN_BUY else 0


def _dip_signal(sym, washout_breadth, seq):
    """Return a dip-depth score if sym is a causal washout buy, else None."""
    ret8 = _ret(sym, 8)
    if ret8 is None:
        return None
    disloc = _dislocation(sym)
    if disloc is None:
        return None
    ret12 = _ret(sym, 12)
    ret4 = _ret(sym, 4)
    ret24 = _ret(sym, 24)
    deep = (
        ret8 <= DIP_RET8
        and ret12 is not None
        and ret12 <= DIP_RET12
        and disloc <= DIP_DISLOCATION
    )
    flush = (
        ret4 is not None
        and ret4 <= FLUSH_RET4
        and ret24 is not None
        and ret24 <= FLUSH_RET24
        and disloc <= DIP_DISLOCATION
    )
    if not (deep or flush):
        return None
    if washout_breadth < MIN_WASHOUT_BREADTH and ret8 > IDIO_RET8:
        return None  # a lone mild dip in calm tape is not a washout
    sigma = _sigma(sym)
    if sigma is not None and sigma > MAX_SIGMA and ret8 > IDIO_RET8:
        return None  # chaos tape: only extreme dips qualify
    if seq < _cooldown_until.get(sym, -10 ** 9) and ret8 > REENTRY_RET8:
        return None  # just exited here; demand a deeper dip to return
    ret1 = _ret(sym, 1)
    if (
        ret1 is not None
        and ret1 < STABILIZE_RET1
        and ret8 > EXTREME_RET8
    ):
        return None  # still in freefall this bar; wait for stabilization
    # Fee awareness: the dislocation we expect to harvest must dwarf the
    # round-trip cost, or the trade is churn.
    if -disloc * 10_000 < MIN_EDGE_RATIO * ROUND_TRIP_BPS:
        return None
    return 0.55 * (-ret8) + 0.45 * (-disloc)


def _on_batch(state, batch):
    global _bars_seen, _orders_placed, _last_order_seq
    global _peak_equity, _dd_cooldown_until

    _record(batch)
    if getattr(state, "warming_up", False):
        return []

    _bars_seen += 1
    seq = int(getattr(state, "seq", _bars_seen))
    equity = int(state.equity)
    if equity > _peak_equity:
        _peak_equity = equity
    drawdown = 1.0 - equity / _peak_equity if _peak_equity > 0 else 0.0
    positions = state.positions or {}

    # Adopt entry tracking for held positions; forget vanished ones.
    for sym in sorted(list(_pending)):
        if seq - _pending[sym]["seq"] > 2 and sym not in positions:
            del _pending[sym]
    for sym in sorted(positions):
        close = _history[sym][-1] if _history[sym] else 0.0
        if sym not in _entries:
            pend = _pending.pop(sym, None)
            _entries[sym] = {
                "seq": pend["seq"] if pend else seq,
                "close": pend["close"] if pend and pend["close"] > 0 else close,
                "peak_close": close,
                "kind": pend["kind"] if pend else "dip",
            }
        elif close > _entries[sym]["peak_close"]:
            _entries[sym]["peak_close"] = close
    for sym in sorted(list(_entries)):
        if sym not in positions:
            del _entries[sym]

    orders = []
    exited = set()

    def sell(sym, pnl=0.0):
        holding = positions[sym]
        orders.append(
            {
                "side": "sell",
                "symbol": sym,
                "qty": int(holding.qty),
                "max_slippage_bps": SELL_SLIPPAGE_BPS,
            }
        )
        exited.add(sym)
        pause = STOP_COOLDOWN_BARS if pnl <= -0.04 else COOLDOWN_BARS
        _cooldown_until[sym] = seq + pause

    def finish():
        global _orders_placed, _last_order_seq
        out = orders[:MAX_ORDERS_PER_BAR]
        if out:
            _orders_placed += len(out)
            _last_order_seq = seq
        return out

    # --- equity drawdown brake: flatten + cool down ---
    if drawdown > DD_LIMIT and seq >= _dd_cooldown_until:
        for sym in sorted(positions):
            sell(sym)
        _dd_cooldown_until = seq + DD_COOLDOWN_BARS
        _peak_equity = equity  # reset baseline; do not block forever
        return finish()
    in_dd_cooldown = seq < _dd_cooldown_until

    # --- exits first: bank reversion, cut knives ---
    for sym in sorted(positions):
        entry = _entries.get(sym)
        holding = positions[sym]
        cost = int(getattr(holding, "cost", 0) or 0)
        value = _position_value(state, sym)
        pnl = value / cost - 1.0 if cost > 0 else 0.0
        close = _history[sym][-1] if _history[sym] else 0.0
        held_bars = seq - entry["seq"] if entry else 0
        kind = entry["kind"] if entry else "dip"
        should_exit = False
        if kind == "trend":
            if pnl >= TREND_TAKE_PROFIT or pnl <= TREND_STOP_LOSS:
                should_exit = True
            elif held_bars >= TREND_TIME_STOP:
                should_exit = True
        else:
            disloc = _dislocation(sym)
            ret8 = _ret(sym, 8)
            if pnl >= TAKE_PROFIT or pnl <= STOP_LOSS:
                should_exit = True
            elif (
                pnl >= RECOVERY_PNL
                and disloc is not None
                and disloc >= RECOVERY_DISLOCATION
            ):
                should_exit = True  # dislocation healed: bank it
            elif (
                entry
                and entry["close"] > 0
                and entry["peak_close"] / entry["close"] - 1.0 >= TRAIL_ARM_PNL
                and close > 0
                and close <= entry["peak_close"] * (1.0 - TRAIL_DROP)
            ):
                should_exit = True  # trailing bank
            elif (
                held_bars >= KNIFE_BARS
                and pnl <= KNIFE_PNL
                and ret8 is not None
                and ret8 <= KNIFE_RET8
            ):
                should_exit = True  # still falling: not a dip, a knife
            elif held_bars >= TIME_STOP_BARS:
                should_exit = True
        if should_exit:
            sell(sym, pnl)

    held = [s for s in sorted(positions) if s not in exited]
    ret8_map = {s: _ret(s, 8) for s in SYMBOLS}
    ret12_map = {s: _ret(s, 12) for s in SYMBOLS}
    washout_breadth = sum(
        1 for s in SYMBOLS if ret8_map[s] is not None and ret8_map[s] < 0
    )
    trend_breadth = sum(
        1 for s in SYMBOLS if ret12_map[s] is not None and ret12_map[s] > 0
    )

    buys = []
    spent = 0

    def try_buy(sym, target, kind):
        nonlocal spent
        amount = _buy_amount(state, sym, target, spent)
        if amount <= 0:
            return False
        buys.append(
            {
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": amount,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            }
        )
        spent += amount
        _pending[sym] = {
            "seq": seq,
            "close": _history[sym][-1] if _history[sym] else 0.0,
            "kind": kind,
        }
        return True

    # Regime scaler: shrink dip seats in a broad slide or after equity
    # damage, so repeated knife-catching cannot compound at exact cap.
    ret24_vals = sorted(
        r for r in (_ret(s, 24) for s in SYMBOLS) if r is not None
    )
    median_ret24 = (
        ret24_vals[len(ret24_vals) // 2] if ret24_vals else 0.0
    )
    seat_scale = 1.0
    if median_ret24 <= REGIME_RET24_HARD or drawdown > DD_HARD:
        seat_scale = 0.35
    elif median_ret24 <= REGIME_RET24_SOFT or drawdown > DD_SOFT:
        seat_scale = 0.5

    # --- washout dip entries: deepest first, exact-cap seats ---
    if not in_dd_cooldown and len(held) < MAX_SEATS:
        scored = []
        for sym in SYMBOLS:
            if sym in positions or sym in exited or sym in _pending:
                continue
            score = _dip_signal(sym, washout_breadth, seq)
            if score is not None:
                scored.append((-score, sym))
        scored.sort()  # deepest dip first, symbol tie-break
        for _neg, sym in scored:
            if len(buys) >= MAX_BUYS_PER_BAR:
                break
            if len(held) + len(buys) >= MAX_SEATS:
                break
            # Exact-cap target: the whole weight room for this symbol.
            try:
                room = int(state.weight_room(sym))
            except Exception:
                room = int(0.25 * equity)
            try_buy(sym, int(room * seat_scale), "dip")

    # --- trend sleeve: one small seat on strong breadth, no dip seat ---
    trend_held = any(
        (_entries.get(s) or {}).get("kind") == "trend" for s in held
    )
    if (
        not buys
        and not trend_held
        and not in_dd_cooldown
        and trend_breadth >= TREND_MIN_BREADTH
        and len(held) < MAX_SEATS
    ):
        leaders = [
            (-ret12_map[s], s)
            for s in SYMBOLS
            if ret12_map[s] is not None
            and ret12_map[s] > TREND_MIN_RET12
            and s not in positions
            and s not in exited
            and s not in _pending
            and (_dislocation(s) or 0.0) > 0
        ]
        leaders.sort()
        if leaders:
            try_buy(leaders[0][1], int(TREND_SIZE * equity), "trend")

    # --- activity floor: quiet tape still has to clear 8 trades ---
    if (
        not buys
        and _bars_seen >= ACTIVITY_MIN_BARS
        and _orders_placed + len(orders) < ACTIVITY_MAX_ORDERS
        and seq - _last_order_seq >= ACTIVITY_GAP_BARS
        and not in_dd_cooldown
        and len(held) < MAX_SEATS - 1
    ):
        candidates = [
            (ret12_map[s], s)
            for s in SYMBOLS
            if ret12_map[s] is not None
            and s not in positions
            and s not in exited
            and s not in _pending
        ]
        candidates.sort()  # deepest 12-bar dip first
        for _r12, sym in candidates[:2]:
            try_buy(sym, int(ACTIVITY_SIZE * equity), "dip")

    orders.extend(buys)
    return finish()


def on_batch(state, batch):
    try:
        return _on_batch(state, batch)
    except Exception:
        return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
