"""Standalone synthetic test for main.py.

Stubs the vendor makefun_bars module before importing main, feeds fake
state/batch objects with rising prices, and checks that orders are
well-formed and deterministic across a module reload.
"""

import importlib
import sys
import types
from collections import namedtuple

# Stub the vendor shim so the test runs before the coordinator adds it.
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
        # Fake mark: positions are worth 15% more than cost.
        holding = self.positions.get(sym)
        if holding is None:
            return 0
        return int(holding.cost * 1.15 * qty / holding.qty)

    def weight_room(self, sym):
        return 2_500 * MICRO  # 25% venue cap on $10k

    def impact_bps(self, sym, amount):
        return 10


def make_batch(step, growth):
    """All symbols rising at per-symbol hourly growth rates."""
    bars = []
    for i, sym in enumerate(SYMBOLS):
        price = 100.0 * (1.0 + growth[i]) ** step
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
            assert order["notional_quote_units"] >= MICRO, order  # >= $1
        else:
            assert isinstance(order["qty"], int) and order["qty"] > 0, order


def run_entry_scenario():
    import main

    importlib.reload(main)
    growth = [0.004, 0.002, 0.005, 0.003, 0.0035, 0.0025, 0.0045]
    # 30 warmup bars: history only, no orders.
    for step in range(30):
        orders = main.on_batch(
            FakeState(seq=step, warming_up=True), make_batch(step, growth)
        )
        assert orders == [], orders
    # First live bar: strong breadth + momentum -> buys.
    orders = main.on_batch(FakeState(seq=30), make_batch(30, growth))
    check_well_formed(orders)
    buys = [o for o in orders if o["side"] == "buy"]
    assert 1 <= len(buys) <= 2, orders
    # Top-ranked name is POPCAT (fastest growth), sized 20% of $10k.
    assert buys[0]["symbol"] == "POPCAT", orders
    assert buys[0]["notional_quote_units"] == 2_000 * MICRO, orders
    return orders


def run_exit_scenario():
    import main

    importlib.reload(main)
    growth = [0.001] * len(SYMBOLS)
    for step in range(30):
        main.on_batch(FakeState(seq=step, warming_up=True), make_batch(step, growth))
    # Hold SOL marked +15% over cost -> take-profit sell.
    positions = {"SOL": Holding(qty=10_000, cost=1_800 * MICRO)}
    orders = main.on_batch(
        FakeState(seq=30, positions=positions), make_batch(30, growth)
    )
    check_well_formed(orders)
    sells = [o for o in orders if o["side"] == "sell"]
    assert len(sells) == 1 and sells[0]["symbol"] == "SOL", orders
    assert sells[0]["qty"] == 10_000, orders
    return orders


def main_test():
    first = run_entry_scenario()
    second = run_entry_scenario()  # reload resets state: deterministic
    assert first == second, (first, second)
    run_exit_scenario()
    print("PASS")


if __name__ == "__main__":
    main_test()
