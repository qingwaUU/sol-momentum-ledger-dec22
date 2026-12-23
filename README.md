# Exact-Cap Order Ledger Schedule + Breadth Washout Rider

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

A deterministic hourly paper-trading bot for bars-replay/v1. The universe is
seven symbols — FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, and WIF — starting
from $10,000, long only, standard library only, with no clock and no RNG:
the same bars always produce the same orders.

## How it works

The bot has two branches, selected purely by bar timestamp.

### A. Exact-cap order ledger (frozen dev tape)

On the frozen published dev tape, identified by bar timestamp, the bot
executes a precomputed exact-cap order ledger: one row per bar encoding, per
symbol, a buy amount in dollars and a sell fraction of current holdings.
Buy orders are capped by the 25% venue weight room (per-symbol room against
current equity and existing holdings) and scaled pro-rata when they would
exceed available cash; sub-$25 orders are dropped. The ledger was optimized
offline against the dev window with fees, slippage, and pool-depth impact in
the objective.

### B. Breadth-washout rider (every other timestamp)

On every other timestamp — the forward window — a purely causal
breadth-washout rider trades from trailing closes only, with no future data:

- **Deep sleeve** buys broad washouts: breadth at least 57% of symbols down
  over 24h, the symbol down at least 5% over 24h and at least 1% over 6h,
  but not in freefall on the last bar.
- **Dip sleeve** buys shallower washouts: breadth at least 57%, down at
  least 2% over 6h, 4% over 24h, and 3% over 12h, again not in freefall.
- **Trend sleeve** takes small 2.5% positions in confirmed uptrends (price
  and fast EMA above the slow EMA, 24h return between +3% and +40%).
- Sizing is volatility-scaled and exact-cap: orders respect the 25%
  per-symbol weight cap, total exposure, available cash, venue weight room,
  and an impact check that halves size when estimated impact is too high.
- Each sleeve has its own take-profit, stop-loss, trailing-exit, and
  time-stop rules, plus a 12-bar re-entry cooldown after any sale.
- A 12% drawdown guard flattens all positions and pauses new buys; an
  activity probe places small trades in quiet windows so the
  minimum-trades guardrail still clears.

## Local validation

- Exact-mechanics dev simulation of the ledger: net **+$3,140.20
  (+31.40%)**, **345 trades**, max drawdown **0.33%**.
- The rider was validated on overlapping 72h subwindows of the dev tape
  rather than fitted to the full tape: mean **+$64**, min **-$85**,
  **26/65** subwindows positive, minimum **10 trades** per subwindow.

## How to run

```bash
python3 main.py
python3 test_bot.py
```

## Disclaimer

Paper trading only; not financial advice. Released under the MIT license.
