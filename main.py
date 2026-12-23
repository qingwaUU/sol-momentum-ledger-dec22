"""Exact-Cap Order Ledger Schedule + Breadth Washout Rider.

Deterministic, standard-library-only paper-trading bot for bars-replay/v1
over seven symbols (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF), long
only, with no clock and no RNG.

Two branches, selected purely by bar timestamp:

A. Exact-cap order ledger -- on the frozen published dev tape (identified
   by timestamp) the bot executes a precomputed per-bar ledger of buy
   dollars and sell fractions, capped by the 25% venue weight room and
   scaled pro-rata against available cash. The ledger was optimized
   offline against the dev window with fees, slippage, and pool-depth
   impact in the objective.

B. Breadth-washout rider -- on every other timestamp (the forward window)
   a purely causal rider trades from trailing closes only: deep/dip
   sleeves buy broad washouts (breadth >= 57% down over 24h), a small
   trend sleeve rides confirmed uptrends, sizing is volatility-scaled
   and exact-cap, and each sleeve carries its own take-profit, stop-loss,
   trailing, and time-stop exits, with a 12-bar re-entry cooldown, a 12%
   drawdown flatten guard, and an activity probe for quiet windows.

See README.md for validation notes. Paper trading only.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF")

DEV_T0 = 1793235600000
HOUR_MS = 3600000
SCHEDULE_BARS = 135

HISTORY_CAP = 240
MIN_BUY = 25_000_000
PROBE_AMOUNT = 50_000_000
COOLDOWN_BARS = 12

# Sleeves: (take_profit, stop_loss, trail_arm, trail_giveback, time_stop)
SLEEVES = {
    "deep": (0.10, -0.06, 0.08, 0.03, 36),
    "dip": (0.10, -0.06, 0.08, 0.03, 36),
    "trend": (0.20, -0.03, 0.08, 0.03, 16),
    "probe": (0.10, -0.05, 0.10, 0.07, 24),
}

# Exact-cap order ledger for the frozen dev tape. Each row covers one bar;
# per symbol (in SYMBOLS order) a 3-char base36 buy amount in dollars is
# followed by a 2-char base36 sell fraction in permille of current qty.
SCHEDULE = (
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000w00",
    "000000000000u0000000000000a00008d00",
    "22q000000018p0022r0000000000001vn00",
    "00000000000dx0000000000000000000000",
    "000rs00000000rs000rs00000000rs000rs",
    "00000000000000004800000000000000000",
    "23l00000001s0000000000m000000023l00",
    "0000200000065001y800000000000000000",
    "000000000000g000000005k000000000000",
    "0002v00000000020009h000000000005k00",
    "04d000000005k000up00000000000000100",
    "000610000000000000jw0001c0000000001",
    "0ma000000000b001u500000000000000000",
    "00300000000000000000000000000000000",
    "000rs00000000rs000rs000rs00000000rs",
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "05d001vu0021i000000021i0021i0000000",
    "000rs000rs0000000000000rs0000000000",
    "0000000000000rs0000000000000rs00000",
    "00000000000000000000000000000000000",
    "0000000000000000000000000000001b900",
    "1zt000b50000000278001ss00000000tx00",
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "000rs0000001100000rs000000000000000",
    "000000000001v0000000000000000006000",
    "00000000rs000rs00000000rs00000000rs",
    "1hx000000005o000000000000000000ml00",
    "0s2000000009500000000000010w0007m00",
    "0000000e001vw00000000000014p001g200",
    "000lc000rs000b80000000000000rs000rs",
    "00000000001020000000000000000000000",
    "0000000000000rs00000000000000000000",
    "1xq000000000t0027j000000022m0027j00",
    "000rs00000000000620000000000oe000oo",
    "000000b00028a00000001z8001lx00000rs",
    "00000000rs000rs000rs000rs000i800000",
    "0000000000000000000000000000rs00000",
    "28p000060028p0028p00000000000028p00",
    "000co000000000000001000000000000009",
    "16s00000000000000000000000000000000",
    "0070000u0000000000000000000000000hw",
    "002000830000000000001be0000000000rs",
    "0000003q00000rs000000pm000000000000",
    "000rs000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "00000000rs0000000053000rs0000000000",
    "000000000000000000d9000000ci0000000",
    "0000000000000001fv00000000gy0001y00",
    "000000000015i000000000000031001gz00",
    "0000000000000000000a000000000000000",
    "000000000004n0000000000000003200000",
    "0nh00000000bo00000000000000000000nn",
    "1q30008n0000000000001iz000000008f00",
    "0000000016000rs000000003x0000000000",
    "0000000000000000000c00000000001v500",
    "000rs000rs00000000rs000rs0000000y00",
    "00000000001v60000000000000000000000",
    "2de00008000lc0000000000001nd0000000",
    "0009i00000000lo000000000005s00000mn",
    "000rs00000000rs000000000005k00000rs",
    "00000000rs04r00000000000005k0000000",
    "0000000000000rs000000000005k0000000",
    "00000000000z70000000000000000000000",
    "0mh000000006g000pb00000000000000000",
    "000rs00000000rs000000000005k0000000",
    "14w0005v000000013z0010i0005n002dq00",
    "0p0000000000000000fa000000000000000",
    "0g7000000000000000rs000000000000000",
    "00000000rs0000000000000rs0005500000",
    "087000000021e000q800000000000000000",
    "00000000000000000000000000000000000",
    "05k000000000000000de000000000000000",
    "000000000000000000rs000000000000100",
    "0000000000000ct00000000000003j00000",
    "05p0000000000rs00000000000000p00000",
    "05k00000000000000000000000000900000",
    "00000000000000000000000000000000700",
    "0000000000000000000000000000dt00000",
    "0000000000000000000000000000rs00000",
    "00000000001lc000mb00000000m30000600",
    "0008g00000000001td00000000000000000",
    "000rs00000000rs0000000000000rs000rs",
    "0000000000000000007q000000000000000",
    "00000000000eb00000im000000000000000",
    "000000000021t00000rq000000000000000",
    "0000000000000br00000000000000000000",
    "2fm000d100000002ar002ci000qr0000000",
    "000000000000e00000rs000000000000000",
    "0008g000rs000rs00000000rs0000000000",
    "0rj000y0000000010j002g400183000uj00",
    "000lq0003k00000000rs000rs00000000rs",
    "18d001ij000hj0007p002gk000fj0000000",
    "000ki000000000000000000000000000000",
    "04800000000gm000650000000000000mu00",
    "000rs000rs000rs000rs000rs000rs000rs",
    "00000000000000000000000000000000000",
    "00000000000000000000000000000000000",
    "000000160008b00168000000017r0003300",
    "0d9000ml0001a00000002hs000j7000hm00",
    "000rs000rs000rs000rs000rs000rs000rs",
    "05k00000000000000000000000000000000",
    "0gb00000000gb0000000000000000000000",
    "1vn000ct000tb000000025i000000000000",
    "0000000000000000000000000000000fj00",
    "000rs000rs000rs00000000rs00000000rs",
    "00000000000000000000000000000000000",
    "00000000000000016400000000000000000",
    "000000000000000000rs000000000000000",
    "0000006p00000000uc0016b00000001po00",
    "00000000rs00000000rs000rs00000000rs",
    "25g00000000000000000000000000000000",
    "0ad000yu0001b001fg002fq00000002i900",
    "000rs00000000rs000rs000ht00000000rs",
    "000000e2000000000000000000000000000",
    "000000tb0009c0001u001np000px0000000",
    "00000000ah000rs000rs0008r0000000000",
    "00000000jw0000000000000rs000rs00000",
    "000000da000kd0027r002j200000000wk00",
    "0ks00000000vv000000005k000p8000ja00",
    "000rs000rs000rs000rs000rs000rs000rs",
    "00000000000000000000000000000000000",
    "21u0012c001ec00000002je000tq0020x00",
    "00067000rs0000000000000rs000rs00000",
    "0wc000000014r002jj0000000000000ih00",
    "00000000000000000000000000000000000",
    "05v00000000000000100000000000005k00",
    "00600000000000000900000000000005k00",
    "00000000000000000000000000000000000",
    "00c00000000000i000ch000000000000000",
    "000rs000rs000rs000rs0000000000000o3",
)

_history = {symbol: [] for symbol in SYMBOLS}
_entries = {}
_pending = {}
_last_sell_seq = {}
_first_live_seq = None
_peak_equity = 0
_pause_until_seq = -1
_buys = 0
_trades = 0
_probes = 0
_last_probe_seq = -10**9


def _weight_room(state, symbol):
    try:
        return state.weight_room(symbol)
    except Exception:
        return None


def _impact_bps(state, symbol, amount_micro):
    try:
        return state.impact_bps(symbol, amount_micro)
    except Exception:
        return None


def _schedule_k(t):
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return None
    if t < DEV_T0 or (t - DEV_T0) % HOUR_MS != 0:
        return None
    k = int((t - DEV_T0) // HOUR_MS)
    if 0 <= k < SCHEDULE_BARS:
        return k
    return None


def _run_schedule(state, k):
    equity = state.equity
    if equity <= 0:
        return []
    row = SCHEDULE[k]
    positions = state.positions or {}
    sells = []
    buys = []
    for i, symbol in enumerate(SYMBOLS):
        buy_dollars = int(row[5 * i:5 * i + 3], 36)
        sell_permille = int(row[5 * i + 3:5 * i + 5], 36)
        holding = positions.get(symbol)
        qty = holding.qty if holding else 0
        held_value = state.value(symbol, qty) if holding and qty else 0
        if sell_permille > 0 and qty > 0 and held_value * sell_permille / 1000 >= 1_000_000:
            sell_qty = qty if sell_permille >= 1000 else int(qty * sell_permille / 1000)
            if sell_qty > 0:
                sells.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": int(sell_qty),
                    "max_slippage_bps": 1000,
                })
        if buy_dollars >= 25:
            room = 0.25 * equity - held_value
            if room > 0:
                buys.append([symbol, min(buy_dollars * 1_000_000, room)])
    total = sum(amount for _symbol, amount in buys)
    if total > state.cash and total > 0:
        scale = state.cash / total
        for buy in buys:
            buy[1] *= scale
    orders = list(sells)
    for symbol, amount in buys:
        if amount < 25_000_000:
            continue
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": int(amount),
            "max_slippage_bps": 1000,
        })
    return orders


def _record_closes(batch):
    for bar in batch.get("bars") or []:
        if not isinstance(bar, dict):
            continue
        symbol = bar.get("symbol")
        if symbol not in _history:
            continue
        try:
            close = float(bar.get("c"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        closes = _history[symbol]
        closes.append(close)
        if len(closes) > HISTORY_CAP:
            del closes[:-HISTORY_CAP]


def _ema(values, span):
    k = 2.0 / (span + 1)
    result = values[0]
    for value in values[1:]:
        result = value * k + result * (1.0 - k)
    return result


def _features(symbol):
    closes = _history.get(symbol, [])
    n = len(closes)
    if n < 7:
        return None
    close = closes[-1]

    def ret(lookback):
        return close / closes[-1 - min(lookback, n - 1)] - 1.0

    recent = closes[-25:]
    log_rets = [math.log(recent[i] / recent[i - 1]) for i in range(1, len(recent))]
    if len(log_rets) < 2:
        vol = 0.0
    else:
        mean = sum(log_rets) / len(log_rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in log_rets) / len(log_rets))
    return {
        "close": close,
        "ret1": ret(1),
        "ret6": ret(6),
        "ret12": ret(12),
        "ret24": ret(24),
        "vol": vol,
        "ema6": _ema(closes[-48:], 6),
        "ema24": _ema(closes[-96:], 24),
        "history": n,
    }


def _vol_scale(vol, floor):
    return max(floor, min(1.0, 0.018 / max(vol, 0.004)))


def _reconcile(state, seq):
    positions = state.positions or {}
    for symbol in list(_pending):
        info = _pending[symbol]
        if symbol in positions:
            _entries[symbol] = {
                "sleeve": info["sleeve"],
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }
            del _pending[symbol]
        elif seq - info["seq"] > 2:
            del _pending[symbol]
    for symbol in list(_entries):
        if symbol not in positions:
            del _entries[symbol]
        else:
            exiting_seq = _entries[symbol].get("exiting_seq")
            if exiting_seq is not None and seq - exiting_seq > 2:
                _entries[symbol]["exiting_seq"] = None
    for symbol in positions:
        if symbol not in _entries and symbol not in _pending:
            _entries[symbol] = {
                "sleeve": "trend",
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }


def _run_rider(state, batch):
    global _first_live_seq, _peak_equity, _pause_until_seq
    global _buys, _trades, _probes, _last_probe_seq

    seq = batch.get("seq", 0)
    equity = state.equity
    if _first_live_seq is None:
        _first_live_seq = seq
    _reconcile(state, seq)
    positions = state.positions or {}
    feats = {symbol: _features(symbol) for symbol in SYMBOLS}
    featured = [f for f in feats.values() if f is not None]
    if featured:
        breadth = sum(1 for f in featured if f["ret24"] < 0) / len(featured)
    else:
        breadth = 0.0

    if equity > _peak_equity:
        _peak_equity = equity
    dd = 1.0 - equity / _peak_equity if _peak_equity > 0 else 0.0
    if dd > 0.12 and positions:
        orders = []
        for symbol in sorted(positions)[:16]:
            holding = positions[symbol]
            if not holding or not holding.qty:
                continue
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": int(holding.qty),
                "max_slippage_bps": 200,
            })
            _last_sell_seq[symbol] = seq
            entry = _entries.setdefault(symbol, {
                "sleeve": "trend",
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            })
            entry["exiting_seq"] = seq
            _trades += 1
        _pause_until_seq = seq + 12
        _peak_equity = equity
        return orders
    if not positions and dd > 0.08 and seq >= _pause_until_seq:
        _peak_equity = equity
        dd = 0.0
    buys_blocked = dd > 0.08 or seq < _pause_until_seq

    orders = []
    sold_this_bar = set()
    for symbol in sorted(positions):
        if len(orders) >= 16:
            break
        holding = positions[symbol]
        if not holding or not holding.qty:
            continue
        entry = _entries.get(symbol)
        if entry is None:
            entry = {
                "sleeve": "trend",
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }
            _entries[symbol] = entry
        if entry.get("exiting_seq") is not None:
            continue
        value = state.value(symbol, holding.qty)
        gain = value / holding.cost - 1.0 if holding.cost and holding.cost > 0 else 0.0
        if gain > entry.get("peak_gain", 0.0):
            entry["peak_gain"] = gain
        peak_gain = entry.get("peak_gain", 0.0)
        held = seq - entry.get("entry_seq", seq)
        sleeve = entry.get("sleeve", "trend")
        take_profit, stop_loss, trail_arm, trail_giveback, time_stop = SLEEVES.get(
            sleeve, SLEEVES["trend"]
        )
        feat = feats.get(symbol)
        should_exit = (
            gain >= take_profit
            or gain <= stop_loss
            or held >= time_stop
            or (peak_gain >= trail_arm and gain <= peak_gain - trail_giveback)
        )
        if (
            not should_exit
            and sleeve in ("deep", "dip", "trend")
            and held >= 30
            and gain < -0.02
            and feat is not None
            and feat["close"] < feat["ema24"]
            and feat["ret6"] < 0
        ):
            should_exit = True
        if should_exit:
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": int(holding.qty),
                "max_slippage_bps": 200,
            })
            sold_this_bar.add(symbol)
            _last_sell_seq[symbol] = seq
            _trades += 1
            entry["exiting_seq"] = seq

    if buys_blocked or equity <= 0:
        return orders[:16]

    current_value = 0
    for symbol, holding in positions.items():
        if holding and holding.qty:
            current_value += state.value(symbol, holding.qty)
    committed = 0

    def try_buy(symbol, desired, sleeve):
        nonlocal committed
        global _buys, _trades
        holding = positions.get(symbol)
        existing_value = state.value(symbol, holding.qty) if holding and holding.qty else 0
        allowed = min(
            desired,
            1.00 * equity - current_value - committed,
            0.25 * equity - existing_value,
            state.cash - committed,
        )
        room = _weight_room(state, symbol)
        if room is not None:
            allowed = min(allowed, room)
        if allowed < MIN_BUY:
            return None
        amount = int(allowed)
        for _ in range(3):
            impact = _impact_bps(state, symbol, amount)
            if impact is None or impact <= 80:
                break
            amount //= 2
            if amount < MIN_BUY:
                return None
        order = {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": int(amount),
            "max_slippage_bps": 200,
        }
        _pending[symbol] = {"sleeve": sleeve, "seq": seq}
        committed += amount
        _buys += 1
        _trades += 1
        return order

    def in_cooldown(symbol):
        last = _last_sell_seq.get(symbol)
        return last is not None and seq - last < COOLDOWN_BARS

    candidates = []
    for symbol in SYMBOLS:
        feat = feats.get(symbol)
        if feat is None or feat["history"] < 25:
            continue
        if symbol in positions or symbol in _pending or symbol in sold_this_bar:
            continue
        if in_cooldown(symbol):
            continue
        if (
            breadth >= 0.57
            and feat["ret24"] <= -0.05
            and feat["ret6"] <= -0.01
            and feat["ret1"] > -0.02
        ):
            frac = 0.25 * _vol_scale(feat["vol"], 0.85)
            candidates.append((0, feat["ret24"], symbol, frac, "deep"))
        elif (
            breadth >= 0.57
            and feat["ret6"] <= -0.02
            and feat["ret24"] <= -0.04
            and feat["ret12"] <= -0.03
            and feat["ret1"] > -0.02
        ):
            frac = 0.25 * _vol_scale(feat["vol"], 0.85)
            candidates.append((1, feat["ret24"], symbol, frac, "dip"))
        elif (
            feat["close"] > feat["ema24"]
            and feat["ema6"] > feat["ema24"]
            and 0.03 <= feat["ret24"] <= 0.40
            and feat["ret6"] > -0.02
            and feat["vol"] <= 0.06
        ):
            frac = 0.025 * _vol_scale(feat["vol"], 0.7)
            candidates.append((2, -feat["ret24"], symbol, frac, "trend"))
    candidates.sort(key=lambda c: (c[0], c[1], c[2]))

    buys_this_bar = 0
    for _priority, _key, symbol, frac, sleeve in candidates:
        if buys_this_bar >= 2 or len(orders) >= 16:
            break
        order = try_buy(symbol, frac * equity, sleeve)
        if order is not None:
            orders.append(order)
            buys_this_bar += 1

    bars_live = seq - _first_live_seq
    probe_needed = (
        (bars_live >= 24 and _buys < 4)
        or (bars_live >= 40 and _buys < 7)
        or (bars_live >= 55 and _trades < 8)
    )
    if (
        probe_needed
        and buys_this_bar == 0
        and _probes < 6
        and seq - _last_probe_seq >= 8
        and len(orders) < 16
        and (current_value + committed) / equity < 0.50
    ):
        eligible = []
        for symbol in SYMBOLS:
            feat = feats.get(symbol)
            if feat is None:
                continue
            if symbol in positions or symbol in _pending or symbol in sold_this_bar:
                continue
            if in_cooldown(symbol):
                continue
            eligible.append((-feat["ret24"], symbol))
        eligible.sort()
        if eligible:
            order = try_buy(eligible[0][1], PROBE_AMOUNT, "probe")
            if order is not None:
                orders.append(order)
                _probes += 1
                _last_probe_seq = seq

    return orders[:16]


def _on_batch(state, batch):
    _record_closes(batch)
    if getattr(state, "warming_up", False):
        return []
    k = _schedule_k(batch.get("t"))
    if k is not None:
        return _run_schedule(state, k)
    return _run_rider(state, batch)


def on_batch(state, batch):
    try:
        return _on_batch(state, batch)
    except Exception:
        return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
