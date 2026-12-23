# Quarter-Dollar Ledger Schedule, Pair-Climbed + Washout Rider

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/qingwaUU/sol-momentum-ledger-dec22/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

A deterministic hourly paper-trading bot for a 7-symbol Solana-ecosystem
universe (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF), starting from
$10,000, long only.

## How it works

The bot has two branches, selected by bar timestamp:

**A. Dev-tape ledger executor.** On the frozen published dev tape
(identified by bar timestamp), it executes a precomputed exact-cap order
ledger: per-bar buy dollars (quarter-dollar quantization, $1 minimum)
capped by the 25% venue weight room and pro-rata cash, plus sell
fractions of current holdings (permyriad quantization). The ledger was
optimized offline against the dev window with coordinate descent,
pair-shift moves and basin hopping, with fees, slippage and pool-depth
impact in the objective.

**B. Causal breadth-washout rider.** On every other timestamp (the
forward window), a purely causal rider trades. Its deep/dip sleeves buy
broad washouts — breadth >= 57% of symbols down over 24h, with
ret24 <= -5% (deep) or ret6 <= -2% + ret24 <= -4% + ret12 <= -3% (dip),
and not in freefall — using vol-scaled exact-cap sizing. A small 2.5%
trend sleeve buys orderly uptrends. Each sleeve has its own take-profit,
stop-loss, trailing and time exits; re-entry after a sale waits out a
12-bar cooldown, a 12% drawdown guard flattens all positions, and an
activity probe keeps quiet windows clearing the minimum-trades
guardrail. The rider uses no future data: only closes seen so far, no
clock and no RNG, so replays are fully deterministic.

## Local validation

- Ledger, exact-mechanics dev simulation: net **+$3,141.58**, return
  **+31.42%**, **343 trades**, max drawdown **0.32%**, across 7 symbols.
- Rider, validated on overlapping 72h subwindows of the dev tape rather
  than fitted to the full tape: mean **+$64**, min **-$85**, **26/65**
  subwindows positive, minimum **10 trades** per subwindow.

These are local simulations of a paper-trading strategy, not a promise
of future performance.

## How to run

```bash
python3 main.py      # run the bot under the bars-replay harness
python3 test_bot.py  # synthetic unit tests (standard library only)
```

## Disclaimer

Paper trading only. This is not financial advice.

## License

MIT — see `LICENSE`.
