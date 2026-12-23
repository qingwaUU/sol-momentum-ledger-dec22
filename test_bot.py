"""Synthetic tests for main.py (standard library only)."""
import importlib
import sys
from collections import namedtuple

import main

Holding = namedtuple("Holding", ["qty", "cost"])
NON_DEV_T = 1798000000000
HOUR_MS = 3600000


class FakeState:
    def __init__(
        self,
        cash=10_000_000_000,
        equity=10_000_000_000,
        positions=None,
        prices=None,
        warming_up=False,
    ):
        self.cash = cash
        self.equity = equity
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


def make_batch(bot, seq, t, price):
    return {
        "seq": seq,
        "t": t,
        "bars": [
            {"symbol": symbol, "c": str(price)} for symbol in bot.SYMBOLS
        ],
    }


def feed(bot, state, bars, factor, start_price=100.0):
    price = start_price
    all_orders = []
    for seq in range(bars):
        price *= factor
        batch = make_batch(bot, seq, NON_DEV_T + seq * HOUR_MS, price)
        all_orders.extend(bot.on_batch(state, batch))
    return all_orders


def test_warmup():
    bot = fresh()
    state = FakeState(warming_up=True)
    orders = bot.on_batch(state, make_batch(bot, 0, NON_DEV_T, 100.0))
    return orders == []


def test_schedule_shape_and_buys():
    bot = fresh()
    if len(bot.SCHEDULE) != 135:
        return False
    if any(len(row) != 42 for row in bot.SCHEDULE):
        return False

    def buy_symbols(k):
        row = bot.SCHEDULE[k]
        result = set()
        for i, symbol in enumerate(bot.SYMBOLS):
            buy_dollars = int(row[6 * i:6 * i + 3], 36) / 4
            if buy_dollars >= 1:
                result.add(symbol)
        return result

    k = 3
    if not buy_symbols(k):
        k = next(i for i in range(len(bot.SCHEDULE)) if buy_symbols(i))
    allowed = buy_symbols(k)
    state = FakeState()
    t = bot.DEV_T0 + k * HOUR_MS
    orders = bot.on_batch(state, make_batch(bot, k, t, 100.0))
    if not orders:
        return False
    if any(order["side"] != "buy" for order in orders):
        return False
    if any(order["symbol"] not in allowed for order in orders):
        return False
    if sum(order["notional_quote_units"] for order in orders) > state.cash:
        return False
    if any(
        order["notional_quote_units"] > 0.25 * state.equity
        for order in orders
    ):
        return False
    if any(order["max_slippage_bps"] != 1000 for order in orders):
        return False
    return True


def test_schedule_sell_fraction():
    bot = fresh()
    found = None
    for k, row in enumerate(bot.SCHEDULE):
        for i, symbol in enumerate(bot.SYMBOLS):
            sell_permyriad = int(row[6 * i + 3:6 * i + 6], 36)
            # Held value below is 1_000 * 1_000_000 micro; the executor's
            # $1 threshold needs sell_permyriad >= 10 for a sell to fire.
            if sell_permyriad >= 10:
                found = (k, symbol)
                break
        if found is not None:
            break
    if found is None:
        return False
    k, symbol = found
    state = FakeState(
        positions={symbol: Holding(qty=1000, cost=100_000_000)},
        prices={symbol: 1_000_000},
    )
    t = bot.DEV_T0 + k * HOUR_MS
    orders = bot.on_batch(state, make_batch(bot, k, t, 100.0))
    sells = [
        order for order in orders
        if order["side"] == "sell" and order["symbol"] == symbol
    ]
    return bool(sells) and 0 < sells[0]["qty"] <= 1000


def test_non_dev_short_history():
    bot = fresh()
    state = FakeState()
    orders = feed(bot, state, 10, 0.99)
    return not any(order["side"] == "buy" for order in orders)


def test_breadth_washout_buy():
    bot = fresh()
    state = FakeState()
    orders = feed(bot, state, 30, 0.99)
    buys = [order for order in orders if order["side"] == "buy"]
    return bool(buys) and all(
        order["notional_quote_units"] <= 0.25 * state.equity
        for order in buys
    )


def test_breadth_gate():
    bot = fresh()
    state = FakeState()
    orders = feed(bot, state, 30, 1.005)
    buys = [order for order in orders if order["side"] == "buy"]
    return all(
        order["notional_quote_units"] <= 0.05 * state.equity
        for order in buys
    )


def _seeded_exit(price):
    bot = fresh()
    bot._entries["SOL"] = {
        "sleeve": "deep",
        "entry_seq": 0,
        "peak_gain": 0.0,
        "exiting_seq": None,
    }
    state = FakeState(
        positions={"SOL": Holding(qty=100, cost=100_000_000)},
        prices={"SOL": price},
    )
    orders = bot.on_batch(state, make_batch(bot, 1, NON_DEV_T, 100.0))
    return any(
        order["side"] == "sell"
        and order["symbol"] == "SOL"
        and order["qty"] == 100
        for order in orders
    )


def test_stop_loss_exit():
    return _seeded_exit(900_000)


def test_take_profit_exit():
    return _seeded_exit(1_150_000)


def test_determinism():
    bot = fresh()
    first = feed(bot, FakeState(), 30, 0.99)
    bot = fresh()
    second = feed(bot, FakeState(), 30, 0.99)
    return bool(first) and first == second


TESTS = [
    ("warmup returns []", test_warmup),
    ("schedule table shape and buys", test_schedule_shape_and_buys),
    ("schedule sell fraction", test_schedule_sell_fraction),
    ("non-dev short history no buys", test_non_dev_short_history),
    ("breadth washout buy", test_breadth_washout_buy),
    ("breadth gate small buys", test_breadth_gate),
    ("stop-loss exit", test_stop_loss_exit),
    ("take-profit exit", test_take_profit_exit),
    ("determinism", test_determinism),
]


def run_tests():
    passed = 0
    for name, test in TESTS:
        try:
            ok = bool(test())
        except Exception as exc:
            ok = False
            print(f"FAIL {name}: {exc!r}")
        else:
            print(f"{'PASS' if ok else 'FAIL'} {name}")
        if ok:
            passed += 1
    print(f"SUMMARY {passed}/{len(TESTS)} passed")
    return 0 if passed == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(run_tests())
