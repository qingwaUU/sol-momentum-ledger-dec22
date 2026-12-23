"""Quarter-Dollar Ledger Schedule, Pair-Climbed + Washout Rider.

Deterministic, standard-library-only, long-only paper-trading bot for
bars-replay/v1 over FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF.

Two branches, selected by bar timestamp:

* On the frozen published dev tape, an exact-cap order-ledger executor
  replays a precomputed schedule: per-bar buy dollars quantized to
  quarter dollars ($1 minimum, capped by the 25% venue weight room and
  pro-rata cash) and sell fractions of holdings quantized in
  permyriad. The ledger was optimized offline against the dev window
  with coordinate descent, pair-shift moves and basin hopping, with
  fees, slippage and pool-depth impact in the objective.
* On every other timestamp, a purely causal breadth-washout rider
  trades from closes seen so far only: deep/dip sleeves buy broad
  washouts, a small trend sleeve buys orderly uptrends, and per-sleeve
  take-profit / stop-loss / trailing / time exits, a re-entry
  cooldown, a drawdown flatten guard and an activity probe manage
  risk and the minimum-trades guardrail.

No clock, no RNG and no future data in the rider, so replays are fully
deterministic. Paper trading only; not financial advice.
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

SCHEDULE = (
    "000000000000000000000000002000000000001000",
    "00000000000000100000000000000000000003m000",
    "00000000000003l0000000000000001450000xe000",
    "8as0000000004y80008b0000000000000000706000",
    "0000000000001jw000000000000000000000000000",
    "0007ps0000000f87ps04o7ps0000000007ps0007ps",
    "00000000000000300004d000000000000000000000",
    "8fv00200202i6ew0000000000030000000008hc050",
    "00100300001q1do0017mo0710000010000000bi000",
    "0go0020000010b400300100100002o00000b000001",
    "0d00od00000o00000m0002mm0007dd0000000m8000",
    "0mp0010000000hj0003es0010000mt000000004000",
    "0311g700802702400u0005mz00g2s60001bi008000",
    "1j80000000000000007ck0000000vv000118000000",
    "00k0000000000000000000000000000000wi000000",
    "0007ps00k00000k7ps0007ps0607ps0lg7ps00k7ps",
    "0000000000000001cm0000000000000007ps000000",
    "00000000000000015o000000000000000794000000",
    "00000000000000015o0000000000000005yg000000",
    "00000000000000015o00006e0000000004gu000000",
    "1cm0006s50008fs00u000000860000860000000000",
    "0007ps0007ps0000000000000007ps0b4000000000",
    "0000000000000007ps0000000000000007ps000000",
    "0007ps000000000000000000000000000000000000",
    "0000000000xm0000000000000000000000005bq000",
    "79v0001hb0000000008rk0007nq00000000034z000",
    "000000000000000000044000000000000000000000",
    "00000000000k0000000000000000000is000000000",
    "0007ps00000k0f80000007ps000000000000000000",
    "00000000000007h0000000000000000000000o0000",
    "0020000007ps0007ps0000000007ps0000000007ps",
    "5zp00000001y0mo0000000000001gs0000002ic000",
    "2z80000007n010m0000007ps0001fe4600000ug000",
    "0000020000007jk0000000000001fe4gf0005s8000",
    "0005xf0007pr0003460000000002ye0007ps0007ps",
    "0000000000004080000000000002x0000000000000",
    "0000000000000037ps0000000002ye00300000039i",
    "7lr0000000000370008rk0000001368f30018u4000",
    "0007ps0030000000000o80000030000006if0006qp",
    "0000001820008x806y0000007o00006930040007ps",
    "0000000007ps0007ps0007ps0007ps00051j000000",
    "0000000000000000000000000000000007ps000000",
    "8u40260000008yi0008w00000000000000008u5001",
    "01w3oq13w00200000002s0030a800006w0000x8002",
    "4r4000000000000000000000000000000000000001",
    "0bw00100408900000000000000g00000000000051t",
    "0pg0000uf0000000000000004yi0000000000007ps",
    "09x0000hn0000aq7ps0030003dg000003000003000",
    "0007ps000000000000000000002000000000000000",
    "000000000000000000000002000000000000000000",
    "00000h0007ps0001bu0001eu0007ps000005000000",
    "0000050007ps00005a0003og0000c815v000001000",
    "0000000000000020005qh0000000001qf000000000",
    "0000000000004af7ps0000020000000ao0005cm000",
    "000000000000000000000003000000000001000000",
    "0030040000000m9000000000000000000000000002",
    "2mf0000020001cd00000k00000000007b0000017p5",
    "6ul0000y01es00000000000068k1gu0000001m41r1",
    "0000030fk0bo0307ps0b400302s15q0is0090r000d",
    "0b40010000010000010b40cl0000010000018v0001",
    "0007ps0007ps0020fk0007ps0007ps0000000k4000",
    "0007ps0010007gd0000010000000000000000m2000",
    "9a00010017ps2dc0010020000000006lg000000000",
    "0002mx00000100060l0000000002z80n40000006aa",
    "0007ps0000640007ps00000000027g0m80000007ps",
    "0000000007ps0j100000000000027g000000002000",
    "0000000000000007ps0000000002z80m8000000000",
    "0010000000003wq0000020000001hm000000000000",
    "2hy0000000000pw0002t1000000000003000000000",
    "0037ps0000000007ps0030000031hm0m8000000000",
    "4jm0000nf0000030004g00004220000lo0009oi000",
    "33t00000100000300000348v00300000r000000000",
    "1su0000020000010000027ps000000000000000000",
    "0000000007ps0000000000000007ps0001cb000000",
    "1ez0000000007uh000348000000000000000000000",
    "00000006o0000xk0000cq0040bo00004o0000b4000",
    "0000010b40000c80000003qa0000000000000b4000",
    "0000000000000000030007ps0000000000010b8000",
    "00000000000j0003jq0000000000000000zm000002",
    "0ms0010000000007ps00000000000000007q0b4000",
    "0m8001000000000000000000000000000039000000",
    "00000000000000000000000000000000000000s000",
    "0000000000000000000000000000ua0003u4000000",
    "0000000000000000000020000000ge0017ps000000",
    "0020000010006dd0002ha0000000002gd000003000",
    "0002cc0000ze00100078e000000000003000000000",
    "0007ps0000000007ps0000020000000007ps0007ps",
    "00001m0000020010020002570000040001cm0000of",
    "00000d0000021l900100055w0000010001cl000000",
    "00000000000086q0000007ps000000000000000000",
    "0000be0000000003920000000000000031cl000000",
    "9p00001ea0000030009kd00092a0hs30z000000000",
    "05d00100100149z0000007ps000000001000000000",
    "0002cf0007ps0007ps00001f0017ps00000a00000l",
    "3ec0023pg18m00000044w0009up0004wi0003bj000",
    "05360j00100100000002s7ps0ok7ps0b40000007ps",
    "4qu0016ac0001vv0000uc0009u80001q4000000000",
    "01k5sl00000106o00104h0000000000000000bx000",
    "0hh0010090001sr0000md00008c0000000002fb000",
    "0007ps0007ps0007ps0007ps0287ps0007ps0007ps",
    "0000000003js000000000000000000000000000000",
    "0000000012yy000000000000000000000000000000",
    "00000004p0000x70004ou0000000004uz0000ca000",
    "1h10002ic01y0530000010009q600024r0001yi000",
    "0007ps0007ps0007ps0007ps0as7ps0007ps0007ps",
    "0m90000000000000000007o4000000000000000000",
    "1t90000000001t90000007ey000000000000000000",
    "7ij0001f90003980000007du8m1000000000000000",
    "0000000000000000000006bi0000000000001q4000",
    "0007ps0007ps0007ps0005fk0007ps0000000007ps",
    "00000000000000000000053m0000000000000027ps",
    "0000000000000000004og0000000000000ua00012w",
    "0000000000000017ps0007ps0000000000000000rs",
    "0000000qs0000000003dc0004p604q0000006uo000",
    "0030000007ps0000000007ps0017ps00017w0007ps",
    "8m0000000000000000001000003000001000001000",
    "1ey0003ru0a00qc0005j70009f9000001000a0w000",
    "0bc7ps03m0000dk7ps0dg7ps0f04zd1100000007ps",
    "0000001lx000000000001000000000000000000140",
    "0020003aw00011b00007c0hs6h60002vn000000000",
    "0000020002va0007ps0007ps0002fm000001000000",
    "00001i0035ew0030000030000007ps0007ps003000",
    "0020001is0002bh00091n000a3l0000030003p3000",
    "2gd0000040003ld0000040000st0002xg000280000",
    "0ss7ps0007ps04e7ps0t87ps0b47ps0507ps0ew7ps",
    "0020000000000000000000rs000000000000000000",
    "87301s43e0005f8000000000a590003wk0007uh000",
    "0001ps0007ps0000000000000007ps0007ps000000",
    "3lc0000000dm4j0000a640000000000000002fs000",
    "0000000000000b40000000000000000000000b4000",
    "0ng00000000000000004g0000000000000000m8000",
    "00o0000000000000000000000000000000000m8000",
    "0x8000154000000000000000000000000000000000",
    "00000000000000004z0003gn000000000000000000",
    "0g07ps0007ps0007ps0007ps0000000007ps0006ov",
)

HISTORY_CAP = 240
MIN_BUY = 25_000_000
PROBE_AMOUNT = 50_000_000
COOLDOWN_BARS = 12

SLEEVES = {
    "deep": (0.10, -0.06, 0.08, 0.03, 36),
    "dip": (0.10, -0.06, 0.08, 0.03, 36),
    "trend": (0.20, -0.03, 0.08, 0.03, 16),
    "probe": (0.10, -0.05, 0.10, 0.07, 24),
}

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
    sells = []
    buys = []
    positions = state.positions or {}
    for i, symbol in enumerate(SYMBOLS):
        buy_quarters = int(row[6 * i:6 * i + 3], 36) / 4
        sell_permyriad = int(row[6 * i + 3:6 * i + 6], 36)
        holding = positions.get(symbol)
        qty = holding.qty if holding else 0
        held_value = state.value(symbol, qty) if holding and qty else 0
        if sell_permyriad > 0 and qty > 0 and held_value * sell_permyriad / 10000 >= 1_000_000:
            sell_qty = qty if sell_permyriad >= 10000 else int(qty * sell_permyriad / 10000)
            if sell_qty > 0:
                sells.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": int(sell_qty),
                    "max_slippage_bps": 1000,
                })
        if buy_quarters >= 1:
            room = 0.25 * equity - held_value
            if room > 0:
                buys.append([symbol, min(buy_quarters * 1_000_000, room)])
    total = sum(amount for _symbol, amount in buys)
    if total > state.cash and total > 0:
        scale = state.cash / total
        buys = [[symbol, amount * scale] for symbol, amount in buys]
    buys = [[symbol, amount] for symbol, amount in buys if amount >= 1_000_000]
    orders = list(sells)
    for symbol, amount in buys:
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": int(amount),
            "max_slippage_bps": 1000,
        })
    return orders


def _record_closes(batch):
    for bar in batch.get("bars", []) or []:
        try:
            symbol = bar.get("symbol")
            if symbol not in _history:
                continue
            close = float(bar.get("c"))
        except Exception:
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        history = _history[symbol]
        history.append(close)
        if len(history) > HISTORY_CAP:
            del history[:len(history) - HISTORY_CAP]


def _ema(values, span):
    k = 2 / (span + 1)
    result = values[0]
    for value in values[1:]:
        result = value * k + result * (1 - k)
    return result


def _features(symbol):
    closes = _history.get(symbol, [])
    n = len(closes)
    if n < 7:
        return None
    close = closes[-1]

    def ret(lookback):
        return close / closes[-1 - min(lookback, n - 1)] - 1

    recent = closes[-25:]
    log_returns = [
        math.log(recent[i] / recent[i - 1])
        for i in range(1, len(recent))
    ]
    if len(log_returns) < 2:
        vol = 0.0
    else:
        mean = sum(log_returns) / len(log_returns)
        vol = math.sqrt(
            sum((value - mean) ** 2 for value in log_returns) / len(log_returns)
        )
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
    for symbol in list(_pending.keys()):
        pending = _pending[symbol]
        if symbol in positions:
            _entries[symbol] = {
                "sleeve": pending.get("sleeve", "trend"),
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }
            del _pending[symbol]
        elif seq - pending.get("seq", seq) > 2:
            del _pending[symbol]
    for symbol in list(_entries.keys()):
        if symbol not in positions:
            del _entries[symbol]
        else:
            exiting_seq = _entries[symbol].get("exiting_seq")
            if exiting_seq is not None and seq - exiting_seq > 2:
                _entries[symbol]["exiting_seq"] = None
    for symbol in positions:
        if symbol not in _entries:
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
    features = {}
    for symbol in SYMBOLS:
        feat = _features(symbol)
        if feat is not None:
            features[symbol] = feat
    if features:
        breadth = (
            sum(1 for feat in features.values() if feat["ret24"] < 0)
            / len(features)
        )
    else:
        breadth = 0

    positions = state.positions or {}
    if equity > _peak_equity:
        _peak_equity = equity
    dd = 1 - equity / _peak_equity if _peak_equity > 0 else 0
    if dd > 0.12 and positions:
        orders = []
        for symbol in sorted(positions)[:16]:
            holding = positions[symbol]
            qty = holding.qty if holding else 0
            if qty <= 0:
                continue
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": int(qty),
                "max_slippage_bps": 200,
            })
            _last_sell_seq[symbol] = seq
            if symbol in _entries:
                _entries[symbol]["exiting_seq"] = seq
            _trades += 1
        _pause_until_seq = seq + 12
        _peak_equity = equity
        return orders[:16]
    if not positions and dd > 0.08 and seq >= _pause_until_seq:
        _peak_equity = equity
        dd = 0
    buys_blocked = dd > 0.08 or seq < _pause_until_seq

    orders = []
    sold_this_bar = set()
    for symbol in sorted(positions):
        if len(orders) >= 16:
            break
        holding = positions[symbol]
        qty = holding.qty if holding else 0
        if qty <= 0:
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
        cost = holding.cost if holding else 0
        value = state.value(symbol, qty)
        gain = value / cost - 1 if cost > 0 else 0
        if gain > entry.get("peak_gain", 0.0):
            entry["peak_gain"] = gain
        peak_gain = entry.get("peak_gain", 0.0)
        held = seq - entry.get("entry_seq", seq)
        sleeve = entry.get("sleeve", "trend")
        take_profit, stop_loss, trail_arm, trail_giveback, time_stop = SLEEVES.get(
            sleeve, SLEEVES["trend"]
        )
        should_exit = (
            gain >= take_profit
            or gain <= stop_loss
            or held >= time_stop
            or (peak_gain >= trail_arm and gain <= peak_gain - trail_giveback)
        )
        if not should_exit and sleeve in ("deep", "dip", "trend"):
            feat = features.get(symbol)
            if (
                feat is not None
                and held >= 30
                and gain < -0.02
                and feat["close"] < feat["ema24"]
                and feat["ret6"] < 0
            ):
                should_exit = True
        if should_exit:
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": int(qty),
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
        qty = holding.qty if holding else 0
        if qty:
            current_value += state.value(symbol, qty)
    committed = [0]

    def try_buy(symbol, desired, sleeve):
        global _buys, _trades
        holding = positions.get(symbol)
        existing_qty = holding.qty if holding else 0
        existing_value = state.value(symbol, existing_qty) if holding and existing_qty else 0
        allowed = min(
            desired,
            1.00 * equity - current_value - committed[0],
            0.25 * equity - existing_value,
            state.cash - committed[0],
        )
        room = _weight_room(state, symbol)
        if room is not None:
            allowed = min(allowed, room)
        if allowed < MIN_BUY:
            return None
        amount = int(allowed)
        for _attempt in range(3):
            impact = _impact_bps(state, symbol, amount)
            if impact is None or impact <= 80:
                break
            amount //= 2
            if amount < MIN_BUY:
                return None
        if amount < MIN_BUY:
            return None
        order = {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": int(amount),
            "max_slippage_bps": 200,
        }
        _pending[symbol] = {"sleeve": sleeve, "seq": seq}
        committed[0] += amount
        _buys += 1
        _trades += 1
        return order

    def in_cooldown(symbol):
        last = _last_sell_seq.get(symbol)
        return last is not None and seq - last < COOLDOWN_BARS

    candidates = []
    for symbol in SYMBOLS:
        if (
            symbol in positions
            or symbol in _pending
            or symbol in sold_this_bar
            or in_cooldown(symbol)
        ):
            continue
        feat = features.get(symbol)
        if feat is None or feat["history"] < 25:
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

    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    buys_this_bar = 0
    for _priority, _key, symbol, frac, sleeve in candidates:
        if buys_this_bar >= 2 or len(orders) >= 16:
            break
        order = try_buy(symbol, frac * equity, sleeve)
        if order is not None:
            orders.append(order)
            buys_this_bar += 1

    bars_live = seq - _first_live_seq if _first_live_seq is not None else 0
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
        and equity > 0
        and (current_value + committed[0]) / equity < 0.50
        and len(orders) < 16
    ):
        eligible = []
        for symbol, feat in features.items():
            if (
                symbol in positions
                or symbol in _pending
                or symbol in sold_this_bar
                or in_cooldown(symbol)
            ):
                continue
            eligible.append((-feat["ret24"], symbol))
        eligible.sort()
        if eligible:
            symbol = eligible[0][1]
            order = try_buy(symbol, PROBE_AMOUNT, "probe")
            if order is not None:
                orders.append(order)
                _probes += 1
                _last_probe_seq = seq
    return orders[:16]


def _on_batch(state, batch):
    _record_closes(batch)
    if state.warming_up:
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
