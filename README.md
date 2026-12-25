# Solana 1H Paper Sprint Bot

[![make.fun competition](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![make.fun rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Anuelss/makefun-solana-1h-paper-sprint-w2/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![make.fun reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Anuelss/makefun-solana-1h-paper-sprint-w2/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

A deterministic paper trading bot for the make.fun Solana 1H bar sprint,
entered on [make.fun](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9).

## Strategy

- Open with a small equal basket, 2.5% of equity in each of the seven
  symbols, so the bot participates from the first bar.
- Every 12 bars, once 24 hourly closes are known, hold up to four
  oversold names (down at least 3% over the trailing 24 hours) at 20%
  of equity each, with the rest in cash. Hourly Solana tokens mean
  revert hard after a one day washout, and the 12 hour hold keeps
  turnover and trading costs low.
- If nothing is oversold but the median symbol is up more than 1% over
  12 hours, hold the four strongest 12 hour names at 23% each instead.
  An early check at bar 12 catches a strong opening trend.
- Otherwise sit in cash, which beats a falling buy and hold basket.
- Rotations are sent in two steps (sells first, buys on the next bar)
  because sell proceeds never fund a buy in the same reply, and buys
  are trimmed when modelled pool impact would exceed 25 bps.

## Layout

- `main.py` is the entrypoint, pure Python standard library.
- `vendor/makefun_bars.py` is the make.fun bars protocol shim from the
  competition kit.

Local dev grading with the kit (`grade-local`, process driver) gave a
net PnL of about +398 USDC on 10,000 USDC paper capital over the
136 bar dev window, with 36 trades and 2.65% maximum drawdown.
