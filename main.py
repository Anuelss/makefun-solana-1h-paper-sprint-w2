"""Oversold basket with a trend sleeve for the Solana 1H bar paper sprint.

Strategy, in plain terms:

- Open with a small equal basket (2.5% of equity in each of the seven
  symbols) so the bot participates from the first bar and clears the
  minimum trade count whatever the market does next.
- Every 12 bars, starting once 24 hourly closes are known, look at the
  trailing 24 hour return of every symbol. The weakest names that are
  down at least 3% over that day are treated as oversold: hold up to
  four of them at 20% of equity each and keep the rest in cash. Hourly
  Solana tokens mean revert hard after a one day washout, and a 12 hour
  hold keeps turnover (and the 15 bps of fee plus slippage per side,
  plus pool impact) low.
- If nothing is oversold but the median symbol is up more than 1% over
  12 hours, the tape is trending instead: hold the four strongest
  12 hour names at 23% each. An early check at bar 12 catches a strong
  opening trend before the first full rebalance.
- Otherwise sit in cash. Cash beats a falling buy and hold basket, and
  the guardrails only ask for 8 trades and at most 25% drawdown.

Orders decided on one bar fill at the next bar open, and sell proceeds
never fund a buy in the same reply, so a rotation is sent in two steps:
sells first, then the buys toward the stored target on the next bar.
Buys are trimmed when the modelled pool impact of the full size would
exceed 25 bps. Everything is deterministic: no clock, no environment,
no randomness, and ties break on the symbol name.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

STARTER_WEIGHT = 0.025        # per symbol, seven symbols, 17.5% invested
OVERSOLD_LOOKBACK = 24        # hours
OVERSOLD_THRESHOLD = -0.03    # trailing return at or below this is oversold
OVERSOLD_COUNT = 4
OVERSOLD_WEIGHT = 0.20        # per oversold name
TREND_LOOKBACK = 12           # hours
TREND_THRESHOLD = 0.01        # median trailing return above this is a trend
TREND_COUNT = 4
TREND_WEIGHT = 0.23           # per trending name, under the 25% weight cap
REBALANCE_EVERY = 12          # bars between target changes
BAND = 0.015                  # ignore target gaps under 1.5% of equity
MIN_TRADE_UNITS = 50_000_000  # 50 USDC in quote units; dust is not worth fees
CASH_RESERVE = 0.01           # keep 1% of equity unspent for fees and impact
MAX_IMPACT_BPS = 25
BUY_SLIPPAGE_BPS = 250
SELL_SLIPPAGE_BPS = 500


class Bot:
    def __init__(self):
        self.history = {}       # symbol -> list of closes, oldest first
        self.pending_target = None

    def _return(self, symbol, bars):
        closes = self.history.get(symbol, [])
        if len(closes) <= bars or closes[-1 - bars] <= 0:
            return None
        return closes[-1] / closes[-1 - bars] - 1.0

    def _target(self, state, rel):
        """Target weights by symbol, or None to leave the book alone."""
        symbols = sorted(state.symbols)
        if rel == 0 and len(self.history.get(symbols[0], [])) <= OVERSOLD_LOOKBACK:
            return {s: STARTER_WEIGHT for s in symbols}
        if rel == TREND_LOOKBACK and len(self.history.get(symbols[0], [])) <= TREND_LOOKBACK + 1:
            # Early trend check, only when the run started cold: with a
            # warm-up history the bar 0 decision already used the full
            # oversold lookback, so do not second guess it here.
            return self._trend_target(symbols)  # None keeps the starter basket
        if rel < OVERSOLD_LOOKBACK or (rel - OVERSOLD_LOOKBACK) % REBALANCE_EVERY:
            if not (rel == 0 and len(self.history.get(symbols[0], [])) > OVERSOLD_LOOKBACK):
                return None
        oversold = []
        for symbol in symbols:
            ret = self._return(symbol, OVERSOLD_LOOKBACK)
            if ret is not None and ret <= OVERSOLD_THRESHOLD:
                oversold.append((ret, symbol))
        oversold.sort()
        chosen = [symbol for _, symbol in oversold[:OVERSOLD_COUNT]]
        if chosen:
            return {s: (OVERSOLD_WEIGHT if s in chosen else 0.0) for s in symbols}
        trend = self._trend_target(symbols)
        if trend is not None:
            return trend
        return {s: 0.0 for s in symbols}

    def _trend_target(self, symbols):
        rets = {}
        for symbol in symbols:
            ret = self._return(symbol, TREND_LOOKBACK)
            if ret is None:
                return None
            rets[symbol] = ret
        if statistics.median(rets.values()) <= TREND_THRESHOLD:
            return None
        ranked = sorted(symbols, key=lambda s: (-rets[s], s))
        chosen = [s for s in ranked[:TREND_COUNT] if rets[s] > 0]
        if not chosen:
            return None
        return {s: (TREND_WEIGHT if s in chosen else 0.0) for s in symbols}

    def _current_weights(self, state):
        weights = {}
        for symbol in state.symbols:
            held = state.positions.get(symbol)
            value = state.value(symbol, held.qty) if held else 0
            weights[symbol] = value / state.equity if state.equity > 0 else 0.0
        return weights

    def _orders_toward(self, state, target, buys_only):
        """Orders moving the book toward target weights.

        Returns (orders, deferred): when sells and buys are both needed
        and this is not the buy step, only the sells go out and deferred
        is True so the caller stores the target for the next bar.
        """
        current = self._current_weights(state)
        sells = []
        buys = []
        for symbol in sorted(target):
            gap = target[symbol] - current[symbol]
            if gap < -BAND and symbol in state.positions:
                held = state.positions[symbol]
                fraction = min(1.0, -gap / current[symbol]) if current[symbol] > 0 else 1.0
                qty = held.qty if fraction >= 0.999 else int(held.qty * fraction)
                if qty > 0:
                    sells.append({
                        "side": "sell",
                        "symbol": symbol,
                        "qty": qty,
                        "max_slippage_bps": SELL_SLIPPAGE_BPS,
                    })
            elif gap > BAND:
                buys.append((symbol, gap))
        if sells and buys and not buys_only:
            return sells, True
        orders = list(sells)
        cash_room = state.cash - int(state.equity * CASH_RESERVE)
        for symbol, gap in buys:
            amount = min(int(gap * state.equity), cash_room, state.weight_room(symbol))
            while amount > MIN_TRADE_UNITS:
                impact = state.impact_bps(symbol, amount)
                if impact is None or impact <= MAX_IMPACT_BPS:
                    break
                amount //= 2
            if amount > MIN_TRADE_UNITS:
                orders.append({
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                })
                cash_room -= amount
        return orders, False

    def on_batch(self, state, batch):
        for bar in batch["bars"]:
            closes = self.history.setdefault(bar["symbol"], [])
            closes.append(int(bar["c"]))
            if len(closes) > 64:
                del closes[:-64]  # only the last day plus a margin is read
        if state.warming_up:
            return []
        rel = state.seq - state.warmup_bars
        if self.pending_target is not None:
            target = self.pending_target
            self.pending_target = None
            orders, _ = self._orders_toward(state, target, buys_only=True)
            return orders
        target = self._target(state, rel)
        if target is None:
            return []
        orders, deferred = self._orders_toward(state, target, buys_only=False)
        if deferred:
            self.pending_target = target
        return orders


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
