# Washout Dip Rider — Exact-Cap Causal Rotation

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

A deterministic hourly washout dip-buying bot for the make.fun
bars-replay/v1 Solana trading bounty. Universe: FARTCOIN, JITOSOL,
POPCAT, RAY, SOL, WETH, WIF. Starting capital $10,000 (micro-USDC
accounting), long only, no leverage. Cash by default: the bot only
buys causal washout dips and banks the mean reversion. Every signal
uses closes up to the current bar only — no future data, no fitted
schedule. This iteration replaces the earlier top-3 momentum rotation,
which chased strength and finished deep in the field; the washout
rider instead buys dislocation and sells the recovery.

## Strategy

**Entries** (at most 2 buys per bar, at most 4 seats held):

- Deep dip: 8-bar return at or below -3.0%, 12-bar return at or below
  -2.5%, and the close at least 2.0% below its EMA24.
- Capitulation flush: 4-bar return at or below -2.5% inside a 24-bar
  slide of -5.0% or more, with the same EMA dislocation.
- Breadth: at least 3 of the 7 symbols must be down over 8 bars,
  unless the symbol itself is down 5%+ over 8 bars (idiosyncratic
  washout). Chaos tape (hourly sigma above 0.06) only admits extreme
  dips, and the last bar must not still be in freefall.
- Candidates rank by dip depth (55% 8-bar drop, 45% EMA dislocation);
  the deepest dips fill the seats first.
- Sizing is exact-cap: 99% of the venue weight room per symbol,
  clamped by cash, shrunk when estimated pool impact exceeds 60 bps
  and skipped if impact stays above 150 bps. In a broad persistent
  slide (median 24-bar return below -5% / -10%) or after equity
  drawdown past 6% / 10%, seats shrink to a half / a third so repeated
  knife-catching cannot compound at full size. A dip whose dislocation
  does not dwarf round-trip cost is skipped as churn.

**Exits** (checked before entries, every bar):

- Take profit at +3.5%, stop loss at -5.0% (versus position cost).
- Recovery bank: pnl at or above +1.2% once the EMA dislocation has
  healed to -0.5% or better.
- Trailing bank: once peak pnl reaches +2.5%, exit 1.8% below the
  peak close since entry.
- Falling-knife cut: held 8+ bars, pnl at or below -2.0%, and the
  8-bar return still at or below -3.0%.
- Time stop after 30 bars. Per-symbol cooldown after exits (6 bars,
  14 after a stop-loss); re-entry needs a deeper dip.
- Equity circuit breaker: drawdown past 12% flattens everything and
  cools down for 12 bars.

**Participation sleeves:**

- Trend seat: one 10%-of-equity seat in the 12-bar leader when at
  least 5 of 7 symbols have positive 12-bar returns and the leader is
  up 4%+ above its EMA24 (TP +5%, SL -4%, 24-bar time stop), so an
  up-trending window is not sat out entirely.
- Activity floor: after 48 live bars with fewer than 6 orders, buy
  the two deepest 12-bar dips at 15% each (repeat every 12 bars), so
  a quiet window still clears the minimum-trades guardrail.

The bot is fully deterministic: no clock, environment, or randomness;
iteration is sorted; `on_batch` never raises.

## How to run

The entry point is `main.py`, which loads the vendor shim from
`vendor/makefun_bars.py` and hands it the `on_batch(state, batch)`
callback:

```bash
python3 main.py
```

A standalone synthetic test (fake state objects, causal washout tape,
well-formedness and determinism checks across a module reload) runs
without the vendor shim:

```bash
python3 test_bot.py
# PASS
```

## Notes

Paper trading only — this is a backtest/replay strategy for the
make.fun bounty, not financial advice and not connected to any real
account or funds.

## License

MIT
