"""Momentum Ledger — Top-3 Hourly Rotation, Cash on Weak Breadth.

bars-replay/v1 strategy: rank a fixed Solana-ecosystem universe by
12h/24h momentum, hold at most three names, and stay in cash when
breadth is weak. Deterministic, standard-library only.
"""

import math
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
)
import makefun_bars  # noqa: E402  (vendor shim added by coordinator)

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
MICRO = 1_000_000  # micro-USDC per dollar

HISTORY_CAP = 240
MAX_HELD = 3
MAX_BUYS_PER_BAR = 2
MAX_ORDERS_PER_BAR = 16

MIN_RET12 = 0.015          # entry needs > +1.5% over 12 bars
MAX_RET3_DROP = -0.02      # no fresh rollover: 3-bar return above -2%
MAX_SIGMA = 0.04           # hourly log-return stdev ceiling
MIN_BREADTH = 3            # at least 3 symbols with ret12 > 0

SIZE_TOP = 0.20            # top-ranked entry: 20% of equity
SIZE_OTHER = 0.18          # other entries: 18% of equity
MAX_EXPOSURE = 0.60        # total exposure cap
MAX_PER_SYMBOL = 0.20      # per-symbol cap
MIN_BUY = 150 * MICRO
MAX_IMPACT_BPS = 80
# Tuning: buys already pass an impact check at <=80 bps, so cap buy
# slippage tighter (90) to avoid paying up for momentum entries that
# can simply be skipped; sells get more room (175) because a missed
# stop/take-profit exit in fast tape costs far more than the extra
# slippage on a position that is already being closed.
BUY_SLIPPAGE_BPS = 90
SELL_SLIPPAGE_BPS = 175

TAKE_PROFIT = 0.10
STOP_LOSS = -0.05
TRAIL_ARM_PNL = 0.05       # trailing stop arms once peak pnl >= 5%
TRAIL_DROP = 0.035         # exit 3.5% below peak close
TIME_STOP_BARS = 36
DD_LIMIT = 0.14            # equity drawdown > 14% from peak: flatten
COOLDOWN_BARS = 10

ACTIVITY_MIN_BARS = 14
ACTIVITY_MAX_ORDERS = 10
ACTIVITY_GAP_BARS = 8
ACTIVITY_BUY = 250 * MICRO
ACTIVITY_MIN_RET12 = -0.03
ACTIVITY_MAX_EXPOSURE = 0.30

# --- module state (reset by reimport; fully deterministic) ---
_history = {s: [] for s in SYMBOLS}      # closes, oldest first
_last_t = {}                             # symbol -> last bar timestamp seen
_entries = {}                            # symbol -> {seq, close, peak_close}
_pending = {}                            # symbol -> {seq, close} intended entry
_bars_seen = 0
_orders_placed = 0
_last_order_seq = -10 ** 9
_peak_equity = 0
_cooldown_until = -10 ** 9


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


def _sigma(sym):
    """Stdev of hourly log returns over the last 24 returns, or None."""
    hist = _history[sym][-25:]
    if len(hist) < 9:  # need at least 8 returns to call it computable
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


def _exposure_value(state):
    return sum(_position_value(state, s) for s in sorted(state.positions))


def _buy_amount(state, sym, target, spent_this_bar, exposure_value):
    """Clamp a desired buy by every cap; return micro-USDC or 0 to skip."""
    equity = int(state.equity)
    amount = int(target)
    # Per-symbol cap.
    amount = min(amount, int(MAX_PER_SYMBOL * equity) - _position_value(state, sym))
    # Total exposure cap.
    amount = min(amount, int(MAX_EXPOSURE * equity) - exposure_value - spent_this_bar)
    # Cash: keep a 2% buffer, net of buys already queued this bar.
    amount = min(amount, int(0.98 * int(state.cash)) - spent_this_bar)
    # Venue weight room.
    try:
        room = state.weight_room(sym)
    except Exception:
        room = None
    if room is not None:
        amount = min(amount, int(room))
    if amount < MIN_BUY:
        return 0
    # Market-impact check on the final size.
    try:
        impact = state.impact_bps(sym, amount)
    except Exception:
        impact = None
    if impact is not None and int(impact) > MAX_IMPACT_BPS:
        return 0
    return amount


def _on_batch(state, batch):
    global _bars_seen, _orders_placed, _last_order_seq
    global _peak_equity, _cooldown_until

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

    # Adopt entry tracking for positions we hold; drop tracking for
    # positions that are gone. Pending buys carry the intended entry
    # seq/close across the fill boundary.
    for sym in sorted(list(_pending)):
        if seq - _pending[sym]["seq"] > 2 and sym not in positions:
            del _pending[sym]  # buy never filled; forget it
    for sym in sorted(positions):
        close = _history[sym][-1] if _history[sym] else 0.0
        if sym not in _entries:
            pend = _pending.pop(sym, None)
            _entries[sym] = {
                "seq": pend["seq"] if pend else seq,
                "close": pend["close"] if pend and pend["close"] > 0 else close,
                "peak_close": close,
            }
        elif close > _entries[sym]["peak_close"]:
            _entries[sym]["peak_close"] = close
    for sym in sorted(list(_entries)):
        if sym not in positions:
            del _entries[sym]

    orders = []
    exited = set()

    def sell(sym):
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

    # --- equity drawdown circuit breaker: flatten + cooldown ---
    dd_blocked = drawdown > DD_LIMIT
    if dd_blocked and seq >= _cooldown_until:
        for sym in sorted(positions):
            sell(sym)
        _cooldown_until = seq + COOLDOWN_BARS
        # Reset the peak baseline so the strategy can re-enter after the
        # cooldown instead of being blocked forever by the old peak.
        _peak_equity = equity
        dd_blocked = False
        _orders_placed += len(orders)
        if orders:
            _last_order_seq = seq
        return orders[:MAX_ORDERS_PER_BAR]

    # --- exits first ---
    for sym in sorted(positions):
        entry = _entries.get(sym)
        holding = positions[sym]
        cost = int(getattr(holding, "cost", 0) or 0)
        value = _position_value(state, sym)
        pnl = value / cost - 1.0 if cost > 0 else 0.0
        close = _history[sym][-1] if _history[sym] else 0.0
        should_exit = False
        if pnl >= TAKE_PROFIT or pnl <= STOP_LOSS:
            should_exit = True
        elif entry and entry["close"] > 0 and entry["peak_close"] > 0:
            peak_pnl = entry["peak_close"] / entry["close"] - 1.0
            if (
                peak_pnl >= TRAIL_ARM_PNL
                and close > 0
                and close <= entry["peak_close"] * (1.0 - TRAIL_DROP)
            ):
                should_exit = True
            elif seq - entry["seq"] >= TIME_STOP_BARS:
                should_exit = True
        elif entry and seq - entry["seq"] >= TIME_STOP_BARS:
            should_exit = True
        if should_exit:
            sell(sym)

    held_after_exits = [s for s in sorted(positions) if s not in exited]
    exposure_value = sum(
        _position_value(state, s) for s in held_after_exits
    )
    exposure_frac = exposure_value / equity if equity > 0 else 0.0
    in_cooldown = seq < _cooldown_until

    # --- momentum ranking ---
    ret12 = {s: _ret(s, 12) for s in SYMBOLS}
    breadth = sum(1 for s in SYMBOLS if ret12[s] is not None and ret12[s] > 0)
    ranked = []
    for sym in SYMBOLS:
        r12 = ret12[sym]
        if r12 is None:
            continue
        r24 = _ret(sym, 24)
        if r24 is None:
            r24 = r12
        ranked.append((-(0.6 * r12 + 0.4 * r24), sym, r12))
    ranked.sort()  # score desc, symbol asc tie-break: deterministic

    buys = []
    spent = 0
    if (
        not in_cooldown
        and not dd_blocked
        and breadth >= MIN_BREADTH
        and len(held_after_exits) < MAX_HELD
    ):
        for rank_idx, (_neg_score, sym, r12) in enumerate(ranked):
            if len(buys) >= MAX_BUYS_PER_BAR:
                break
            if len(held_after_exits) + len(buys) >= MAX_HELD:
                break
            if sym in positions or sym in exited or sym in _pending:
                continue  # no averaging down, no same-bar re-entry
            if r12 <= MIN_RET12:
                continue
            close = _history[sym][-1]
            ema = _ema(sym, 24)
            if ema is None:
                ema = _ema(sym, 12)
            if ema is None or close <= ema:
                continue
            r3 = _ret(sym, 3)
            if r3 is not None and r3 <= MAX_RET3_DROP:
                continue
            sigma = _sigma(sym)
            if sigma is not None and sigma > MAX_SIGMA:
                continue
            target = (SIZE_TOP if rank_idx == 0 else SIZE_OTHER) * equity
            amount = _buy_amount(state, sym, target, spent, exposure_value)
            if amount <= 0:
                continue
            buys.append(
                {
                    "side": "buy",
                    "symbol": sym,
                    "notional_quote_units": amount,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                }
            )
            spent += amount
            _pending[sym] = {"seq": seq, "close": close}

    # --- activity floor: keep the ledger turning over in quiet tape ---
    # Reserve one held slot for a real momentum entry: verified in a
    # flat-market replay that $250 activity buys otherwise fill all
    # MAX_HELD slots with zero-momentum names, blocking a 20% top-ranked
    # entry until a time stop frees a slot 36 bars later.
    if (
        not buys
        and _bars_seen >= ACTIVITY_MIN_BARS
        and _orders_placed + len(orders) < ACTIVITY_MAX_ORDERS
        and exposure_frac < ACTIVITY_MAX_EXPOSURE
        and not in_cooldown
        and not dd_blocked
        and seq - _last_order_seq >= ACTIVITY_GAP_BARS
        and len(held_after_exits) < MAX_HELD - 1
    ):
        candidates = [
            (r12, sym)
            for sym in SYMBOLS
            for r12 in [ret12[sym]]
            if r12 is not None
            and r12 > ACTIVITY_MIN_RET12
            and sym not in positions
            and sym not in exited
            and sym not in _pending
        ]
        candidates.sort(key=lambda x: (-x[0], x[1]))
        for _r12, sym in candidates:
            amount = _buy_amount(state, sym, ACTIVITY_BUY, 0, exposure_value)
            if amount <= 0:
                continue
            buys.append(
                {
                    "side": "buy",
                    "symbol": sym,
                    "notional_quote_units": amount,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                }
            )
            _pending[sym] = {"seq": seq, "close": _history[sym][-1]}
            break

    orders.extend(buys)
    orders = orders[:MAX_ORDERS_PER_BAR]
    if orders:
        _orders_placed += len(orders)
        _last_order_seq = seq
    return orders


def on_batch(state, batch):
    try:
        return _on_batch(state, batch)
    except Exception:
        return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
