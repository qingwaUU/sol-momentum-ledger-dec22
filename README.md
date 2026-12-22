# Momentum Ledger — Top-3 Hourly Rotation, Cash on Weak Breadth

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

A deterministic hourly momentum-rotation bot for the make.fun
bars-replay/v1 Solana trading bounty. Universe: FARTCOIN, JITOSOL,
POPCAT, RAY, SOL, WETH, WIF. Starting capital $10,000 (micro-USDC
accounting), long only, no leverage.

## Strategy

The bot keeps a ledger of closes per symbol (last 240 hourly bars,
including warmup history, during which it places no orders).

**Entries** (at most 2 buys per bar, at most 3 symbols held, never
averaging down into a held symbol):

- Rank symbols by momentum score `0.6 * ret12 + 0.4 * ret24`
  (12-bar and 24-bar returns; ret24 falls back to ret12 when history
  is short).
- A candidate needs ret12 > +1.5%, close above its EMA24 (EMA12 on
  short history), a 3-bar return above -2% (no buying a fresh
  rollover), and hourly log-return volatility (stdev over the last
  24 returns) at or below 0.04 when computable.
- Breadth gate: at least 3 of the 7 symbols must have ret12 > 0,
  otherwise the bot stays in cash — weak breadth, no rotation.
- Sizing: 20% of equity for the top-ranked name, 18% for others,
  subject to a 60% total-exposure cap, a 20% per-symbol cap, venue
  weight room, a 98%-of-cash check, estimated market impact at or
  below 80 bps, and a $150 minimum buy.

**Exits** (checked before entries, every bar):

- Take profit at +10%, stop loss at -5% (versus position cost).
- Trailing stop: once peak pnl reaches +5%, exit if the close falls
  3.5% below the peak close since entry.
- Time stop after 36 bars in the position.
- Equity circuit breaker: if equity draws down more than 14% from
  its peak, flatten everything and cool down for 10 bars before
  re-entering (the peak baseline resets so the bot is not blocked
  forever by an old high).

**Activity floor:** if at least 14 live bars have passed, fewer than
10 orders have been placed, exposure is under 30%, the bot is not in
cooldown or drawdown-blocked, and 8+ bars have passed since the last
order, it buys $250 of the strongest ret12 symbol (ret12 > -3%),
still respecting all caps and the impact check. This keeps the
strategy participating in quiet tape instead of sitting idle.

The bot is fully deterministic: no clock, environment, or randomness;
iteration is sorted; `on_batch` never raises.

## How to run

The entry point is `main.py`, which loads the vendor shim from
`vendor/makefun_bars.py` and hands it the `on_batch(state, batch)`
callback:

```bash
python3 main.py
```

A standalone synthetic test (fake state objects, rising prices,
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
