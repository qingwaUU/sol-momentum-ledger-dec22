"""Standalone synthetic test for main.py (Washout Dip Rider).

Stubs the vendor makefun_bars module before importing main, feeds fake
state/batch objects through a causal washout tape (flat warmup, sharp
correlated dip, stabilization), and checks orders are well-formed,
dip-sized at the venue cap, deterministic across a module reload, and
that a take-profit position is sold.
"""

import importlib
import sys
import types
from collections import namedtuple

_stub = types.ModuleType("makefun_bars")
_stub.run = lambda on_batch: None
sys.modules["makefun_bars"] = _stub

Holding = namedtuple("Holding", ["qty", "cost"])
SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
MICRO = 1_000_000


class FakeState:
    def __init__(self, seq=0, warming_up=False, positions=None):
        self.cash = 10_000 * MICRO
        self.equity = 10_000 * MICRO
        self.positions = positions or {}
        self.warming_up = warming_up
        self.seq = seq

    def value(self, sym, qty):
        holding = self.positions.get(sym)
        if holding is None:
            return 0
        return int(holding.cost * 1.15 * qty / holding.qty)

    def weight_room(self, sym):
        return 2_500 * MICRO  # 25% venue cap on $10k

    def impact_bps(self, sym, amount):
        return 10


def make_batch(step, prices):
    bars = []
    for sym in SYMBOLS:
        price = prices[sym]
        bars.append(
            {
                "symbol": sym,
                "t": step,
                "o": str(int(price * 10 ** 9)),
                "h": str(int(price * 10 ** 9)),
                "l": str(int(price * 10 ** 9)),
                "c": str(int(price * 10 ** 9)),
                "v": "1000",
            }
        )
    return {"bars": bars}


def check_well_formed(orders):
    assert isinstance(orders, list), orders
    assert len(orders) <= 16, orders
    for order in orders:
        assert order["side"] in ("buy", "sell"), order
        assert order["symbol"] in SYMBOLS, order
        assert isinstance(order["max_slippage_bps"], int), order
        if order["side"] == "buy":
            assert isinstance(order["notional_quote_units"], int), order
            assert order["notional_quote_units"] >= MICRO, order
        else:
            assert isinstance(order["qty"], int) and order["qty"] > 0, order


def run_washout_scenario():
    import main

    importlib.reload(main)
    prices = {s: 100.0 for s in SYMBOLS}
    # 40 warmup bars: flat history, no orders.
    for step in range(40):
        orders = main.on_batch(
            FakeState(seq=step, warming_up=True), make_batch(step, prices)
        )
        assert orders == [], orders
    # Live washout: -0.7%/bar for 8 bars (ret8 about -5.5%), deepest in
    # FARTCOIN (-0.9%/bar). No buys while still in freefall at the end.
    all_orders = []
    for step in range(40, 48):
        for sym in SYMBOLS:
            prices[sym] *= 0.991 if sym == "FARTCOIN" else 0.993
        orders = main.on_batch(FakeState(seq=step), make_batch(step, prices))
        check_well_formed(orders)
        all_orders.extend(orders)
    # Stabilization bar: flat close after the washout.
    orders = main.on_batch(FakeState(seq=48), make_batch(48, prices))
    check_well_formed(orders)
    all_orders.extend(orders)
    buys = [o for o in all_orders if o["side"] == "buy"]
    assert buys, all_orders  # the washout must produce dip entries
    # Seats never exceed the exact venue cap (99% of the 25% weight
    # room); in a broad slide the regime scaler halves them.
    for buy in buys:
        assert buy["notional_quote_units"] <= int(0.99 * 2_500 * MICRO), buy
    return all_orders


def run_exit_scenario():
    import main

    importlib.reload(main)
    prices = {s: 100.0 for s in SYMBOLS}
    for step in range(40):
        main.on_batch(
            FakeState(seq=step, warming_up=True), make_batch(step, prices)
        )
    # Hold SOL marked +15% over cost -> take-profit sell.
    positions = {"SOL": Holding(qty=10_000, cost=1_800 * MICRO)}
    orders = main.on_batch(
        FakeState(seq=40, positions=positions), make_batch(40, prices)
    )
    check_well_formed(orders)
    sells = [o for o in orders if o["side"] == "sell"]
    assert len(sells) == 1 and sells[0]["symbol"] == "SOL", orders
    assert sells[0]["qty"] == 10_000, orders
    return orders


def main_test():
    first = run_washout_scenario()
    second = run_washout_scenario()  # reload resets state: deterministic
    assert first == second, (first, second)
    run_exit_scenario()
    print("PASS")


if __name__ == "__main__":
    main_test()
