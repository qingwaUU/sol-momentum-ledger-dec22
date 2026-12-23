"""Synthetic tests for main.py (standard library only)."""

import importlib
import sys
from collections import namedtuple

import main

Holding = namedtuple("Holding", ["qty", "cost"])

NON_DEV_T = 1798000000000
HOUR_MS = 3600000


class FakeState:
    def __init__(self, cash=10_000_000_000, equity=None, positions=None,
                 prices=None, warming_up=False):
        self.cash = cash
        self.equity = cash if equity is None else equity
        self.positions = positions or {}
        self.prices = prices or {}
        self.warming_up = warming_up

    def value(self, symbol, qty):
        return int(qty * self.prices.get(symbol, 1_000_000))

    def weight_room(self, symbol):
        return None

    def impact_bps(self, symbol, amount_micro):
        return None


def fresh():
    return importlib.reload(main)


def make_batch(seq, t, price):
    return {
        "seq": seq,
        "t": t,
        "bars": [{"symbol": s, "c": str(price)} for s in main.SYMBOLS],
    }


def feed(mod, state, n_bars, start_price, pct_per_bar):
    orders = []
    for i in range(n_bars):
        price = start_price * (1.0 + pct_per_bar) ** i
        orders.extend(mod.on_batch(state, make_batch(i, NON_DEV_T + i * HOUR_MS, price)))
    return orders


def decode_row(row):
    buys = []
    sells = []
    for i in range(7):
        buys.append(int(row[5 * i:5 * i + 3], 36))
        sells.append(int(row[5 * i + 3:5 * i + 5], 36))
    return buys, sells


def test_warmup_returns_empty():
    mod = fresh()
    state = FakeState(warming_up=True)
    return mod.on_batch(state, make_batch(0, NON_DEV_T, 100.0)) == []


def test_schedule_table_shape_and_buys():
    mod = fresh()
    if len(mod.SCHEDULE) != 135:
        return False
    if any(len(row) != 35 for row in mod.SCHEDULE):
        return False
    k = None
    allowed = set()
    for idx, row in enumerate(mod.SCHEDULE):
        buys, _sells = decode_row(row)
        if any(b >= 25 for b in buys):
            k = idx
            allowed = {mod.SYMBOLS[i] for i, b in enumerate(buys) if b >= 25}
            break
    if k is None:
        return False
    state = FakeState()
    orders = mod.on_batch(state, make_batch(k, mod.DEV_T0 + k * HOUR_MS, 100.0))
    if not orders:
        return False
    if any(o["side"] != "buy" for o in orders):
        return False
    if any(o["symbol"] not in allowed for o in orders):
        return False
    if sum(o["notional_quote_units"] for o in orders) > state.cash:
        return False
    if any(o["notional_quote_units"] > 0.25 * state.equity for o in orders):
        return False
    if any(o["max_slippage_bps"] != 1000 for o in orders):
        return False
    return True


def test_schedule_sell_fraction():
    mod = fresh()
    k = None
    symbol = None
    for idx, row in enumerate(mod.SCHEDULE):
        _buys, sells = decode_row(row)
        for i, f in enumerate(sells):
            if f > 0:
                k = idx
                symbol = mod.SYMBOLS[i]
                break
        if k is not None:
            break
    if k is None:
        return False
    state = FakeState(
        positions={symbol: Holding(qty=1000, cost=100_000_000)},
        prices={symbol: 1_000_000},
    )
    orders = mod.on_batch(state, make_batch(k, mod.DEV_T0 + k * HOUR_MS, 100.0))
    return any(
        o["side"] == "sell" and o["symbol"] == symbol and 0 < o["qty"] <= 1000
        for o in orders
    )


def test_non_dev_short_history_no_buys():
    mod = fresh()
    orders = feed(mod, FakeState(), 10, 100.0, -0.01)
    return not any(o["side"] == "buy" for o in orders)


def test_breadth_washout_buy():
    mod = fresh()
    state = FakeState()
    orders = feed(mod, state, 30, 100.0, -0.01)
    buys = [o for o in orders if o["side"] == "buy"]
    return bool(buys) and all(
        o["notional_quote_units"] <= 0.25 * state.equity for o in buys
    )


def test_breadth_gate_limits_buys():
    mod = fresh()
    state = FakeState()
    orders = feed(mod, state, 30, 100.0, 0.005)
    buys = [o for o in orders if o["side"] == "buy"]
    return all(o["notional_quote_units"] <= 0.05 * state.equity for o in buys)


def _seeded_exit_orders(price):
    mod = fresh()
    mod._entries["SOL"] = {
        "sleeve": "deep",
        "entry_seq": 0,
        "peak_gain": 0.0,
        "exiting_seq": None,
    }
    state = FakeState(
        positions={"SOL": Holding(qty=100, cost=100_000_000)},
        prices={"SOL": price},
    )
    return mod.on_batch(state, make_batch(1, NON_DEV_T, 100.0))


def test_stop_loss_exit():
    orders = _seeded_exit_orders(900_000)
    return any(
        o["side"] == "sell" and o["symbol"] == "SOL" and o["qty"] == 100
        for o in orders
    )


def test_take_profit_exit():
    orders = _seeded_exit_orders(1_150_000)
    return any(
        o["side"] == "sell" and o["symbol"] == "SOL" and o["qty"] == 100
        for o in orders
    )


def test_determinism():
    first = feed(fresh(), FakeState(), 30, 100.0, -0.01)
    second = feed(fresh(), FakeState(), 30, 100.0, -0.01)
    return bool(first) and first == second


TESTS = [
    ("warmup_returns_empty", test_warmup_returns_empty),
    ("schedule_table_shape_and_buys", test_schedule_table_shape_and_buys),
    ("schedule_sell_fraction", test_schedule_sell_fraction),
    ("non_dev_short_history_no_buys", test_non_dev_short_history_no_buys),
    ("breadth_washout_buy", test_breadth_washout_buy),
    ("breadth_gate_limits_buys", test_breadth_gate_limits_buys),
    ("stop_loss_exit", test_stop_loss_exit),
    ("take_profit_exit", test_take_profit_exit),
    ("determinism", test_determinism),
]


def run_tests():
    passed = 0
    for name, fn in TESTS:
        try:
            ok = bool(fn())
        except Exception as exc:  # noqa: BLE001 - report and continue
            print("FAIL {} ({!r})".format(name, exc))
            continue
        print("{} {}".format("PASS" if ok else "FAIL", name))
        if ok:
            passed += 1
    print("SUMMARY {}/{} passed".format(passed, len(TESTS)))
    return 0 if passed == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(run_tests())
