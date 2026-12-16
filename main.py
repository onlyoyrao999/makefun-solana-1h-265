"""Solana 1H Bars Sprint entry: volatility-scaled momentum rotation.

The scored window is only 72 hourly bars and the prize bar is the
equal-weight buy-and-hold of the whole universe, so this bot does the
two things buy-and-hold cannot: it concentrates in the few assets that
are actually trending, and it sits in cash when nothing is.

How a symbol earns a slot
-------------------------
Each bar, every symbol with enough history gets a score: a blend of
its 6-bar and 18-bar trailing returns (recent hours weighted a little
heavier), divided by a volatility term built from the standard
deviation of its last 24 hourly returns. Dividing by volatility is
the point -- a memecoin that jumped 6% in one wild hour should not
outrank a steadier asset that climbed 4% smoothly, because the wild
one is far likelier to give it back inside a 72-hour window. A small
constant in the denominator keeps near-flat series from exploding
the score.

Entries happen on a 6-bar cadence. A candidate must clear three
gates: a positive blended return, a 6-bar return that is not already
rolling over, and a close above its 10-bar EMA. Up to three names are
held at about 20% of equity each (inside the 25% weight cap), sized
from cash on hand and the harness weight room, so an order is never
larger than the account can fund. A broad-market brake also applies:
when the median symbol's 12-bar return is deeply negative, new
entries need a much stronger score, because in a falling tape most
apparent "leaders" are just falling last.

Exits are checked every bar, not just on the cadence: a holding is
sold in full if it falls 3.2% from its post-entry peak, closes
decisively below its 10-bar EMA, or its 6-bar return drops under
-2%. In a three-day window, protecting a gain matters more than
squeezing the last hour out of it.

Guardrail: the contest wants at least 8 trades. If the tape has been
so poor that fewer than 8 orders have gone out by tradable bar 40,
small 6% probe buys in the best-ranked unheld symbols top the count
up, and any probes still held at bar 54 are sold again. The probes
are deliberately small so satisfying the activity floor cannot
dominate the result.

Everything is deterministic: fixed parameters, symbol-name tie
breaks, no clock, no environment, no randomness. State is just the
close history, a post-entry peak per holding, the probe set, and an
order counter; nothing touches disk.
"""

import math
import os
import sys

# The vendored protocol shim sits beside this file; the grader runs
# with -P, so put vendor/ on the path explicitly before importing.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- Fixed strategy parameters, chosen for a 72-bar hourly window ---
MAX_HOLDINGS = 3          # concentration: fewer than half the universe
TARGET_WEIGHT = 0.20      # equity fraction per name (cap is 0.25)
CADENCE = 6               # bars between entry checks
FAST_LOOKBACK = 6         # recent-return leg of the score
SLOW_LOOKBACK = 18        # slower-return leg of the score
FAST_WEIGHT = 0.55        # weight of the recent leg in the blend
VOL_WINDOW = 24           # hourly returns used for the volatility term
VOL_FLOOR = 0.004         # denominator floor, stops flat-series blowups
EMA_SPAN = 10             # trend filter span
EMA_EXIT_BUFFER = 0.005   # close must be 0.5% under the EMA to exit
TRAIL_STOP = 0.032        # sell 3.2% below the post-entry peak
FAST_EXIT = -0.02         # sell if the 6-bar return is under -2%
MIN_BLEND = 0.0015        # minimum blended return to enter
MIN_FAST = -0.002         # 6-bar return must not be rolling over
BRAKE_MEDIAN = -0.01      # median 12-bar return that arms the brake
BRAKE_MIN_BLEND = 0.012   # entry bar while the brake is armed
PROBE_BAR = 40            # tradable bar by which activity is topped up
PROBE_SELL_BAR = 54       # probes still held here are sold
PROBE_WEIGHT = 0.06       # probe size as an equity fraction
MIN_ORDERS = 8            # contest minimum-trades guardrail
LAST_ENTRY_BAR = 68       # no fresh buys this late in a 72-bar window
SLIPPAGE_BPS = 3000       # wide cap: missing a fill costs more here

closes_by_symbol = {}     # symbol -> [close, ...], one per batch
peak_by_symbol = {}       # symbol -> highest close since entry
probe_symbols = set()     # symbols bought only for the activity floor
orders_sent = 0


def ema_of(values, span):
    """Exponential moving average seeded with the first value.

    Seeding instead of an SMA warm-up keeps the filter defined on the
    first close; with the last 80 closes fed in, the seed's influence
    has long decayed by the time it matters.
    """
    k = 2.0 / (span + 1)
    avg = float(values[0])
    for value in values[1:]:
        avg = value * k + avg * (1.0 - k)
    return avg


def trailing_return(closes, bars):
    """Return over the last `bars` bars, or None if history is short.

    Strict inequality: with exactly `bars` closes there is no anchor
    bar `bars` back, and silently shortening the window would change
    what the score means from symbol to symbol.
    """
    if len(closes) <= bars:
        return None
    return closes[-1] / closes[-1 - bars] - 1.0


def hourly_volatility(closes):
    """Stdev of the last VOL_WINDOW hourly returns (0.0 if too short)."""
    if len(closes) <= VOL_WINDOW:
        return 0.0
    rets = [closes[i] / closes[i - 1] - 1.0
            for i in range(len(closes) - VOL_WINDOW, len(closes))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return math.sqrt(var)


def rank_symbols(state, excluded):
    """Rank unheld, unsold symbols by volatility-scaled momentum.

    Returns a list of (score, blend, fast_return, symbol), best
    first; the symbol name breaks ties so replays are identical.
    Symbols without a full slow-lookback history are not ranked at
    all rather than ranked on a flattering partial window.
    """
    ranked = []
    for symbol in sorted(state.symbols):
        if symbol in state.positions or symbol in excluded:
            continue
        closes = closes_by_symbol.get(symbol, [])
        fast = trailing_return(closes, FAST_LOOKBACK)
        slow = trailing_return(closes, SLOW_LOOKBACK)
        if fast is None or slow is None or not closes:
            continue
        blend = FAST_WEIGHT * fast + (1.0 - FAST_WEIGHT) * slow
        score = blend / (VOL_FLOOR + hourly_volatility(closes))
        ranked.append((score, blend, fast, symbol))
    ranked.sort(key=lambda item: (-item[0], item[3]))
    return ranked


def market_median_return():
    """Median 12-bar return across symbols with enough history."""
    values = []
    for closes in closes_by_symbol.values():
        ret = trailing_return(closes, 12)
        if ret is not None:
            values.append(ret)
    if not values:
        return 0.0
    values.sort()
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    return 0.5 * (values[mid - 1] + values[mid])


def buy_order(state, symbol, weight, cash_left):
    """A buy sized by target weight, cash, and the harness cap.

    Returns (order, amount) or (None, 0) when the sized amount falls
    under the harness minimum notional (with a small absolute floor
    so dust orders never go out).
    """
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    amount = min(int(state.equity * weight), cash_left,
                 state.weight_room(symbol))
    if amount < max(min_notional, 50_000_000):
        return None, 0
    order = {"side": "buy", "symbol": symbol,
             "notional_quote_units": amount,
             "max_slippage_bps": SLIPPAGE_BPS}
    return order, amount


def on_batch(state, batch):
    """One hourly batch: record closes, exit losers, maybe enter."""
    global orders_sent

    # Record closes even during warm-up so indicators are ready the
    # moment the scored window opens.
    for symbol in state.symbols:
        close = state.close(symbol)
        if close is not None:
            closes_by_symbol.setdefault(symbol, []).append(close)
    if state.warming_up:
        return []

    tradable = state.seq - state.warmup_bars
    orders = []
    sold = set()

    # --- Exits, every bar -------------------------------------------
    # Full sells only: partial trims would just pay the fee twice in
    # a window this short. Probe holdings are exempt until their
    # scheduled sell bar unless a hard stop fires, so the activity
    # floor is not undone by an early trend wiggle.
    for symbol, holding in sorted(state.positions.items()):
        closes = closes_by_symbol.get(symbol, [])
        if not closes:
            continue
        peak_by_symbol[symbol] = max(
            peak_by_symbol.get(symbol, closes[-1]), closes[-1])
        fast = trailing_return(closes, FAST_LOOKBACK)
        trend_broken = closes[-1] < ema_of(closes[-80:], EMA_SPAN) * (
            1.0 - EMA_EXIT_BUFFER)
        trail_hit = closes[-1] / peak_by_symbol[symbol] - 1.0 < -TRAIL_STOP
        fast_collapse = fast is not None and fast < FAST_EXIT
        probe_due = symbol in probe_symbols and tradable >= PROBE_SELL_BAR
        if trail_hit or fast_collapse or probe_due or (
                trend_broken and symbol not in probe_symbols):
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            sold.add(symbol)
            peak_by_symbol.pop(symbol, None)
            probe_symbols.discard(symbol)

    ranked = rank_symbols(state, sold)
    held_after = len(state.positions) - len(sold)
    slots = MAX_HOLDINGS - held_after
    cash_left = state.cash

    # --- Activity guardrail ------------------------------------------
    # Only fires in a tape so weak that normal entries never came;
    # buys the best-ranked unheld names small, regardless of gates.
    probing = (tradable >= PROBE_BAR and tradable < PROBE_SELL_BAR
               and orders_sent + len(orders) < MIN_ORDERS)
    if probing and slots > 0:
        needed = MIN_ORDERS - (orders_sent + len(orders))
        for _score, _blend, _fast, symbol in ranked:
            if needed <= 0 or slots <= 0:
                break
            order, amount = buy_order(state, symbol, PROBE_WEIGHT, cash_left)
            if order is None:
                continue
            orders.append(order)
            cash_left -= amount
            slots -= 1
            needed -= 1
            probe_symbols.add(symbol)
        orders_sent += len(orders)
        return orders

    # --- Normal entries on the cadence -------------------------------
    if tradable % CADENCE == 0 and tradable <= LAST_ENTRY_BAR and slots > 0:
        brake = market_median_return() < BRAKE_MEDIAN
        blend_bar = BRAKE_MIN_BLEND if brake else MIN_BLEND
        for _score, blend, fast, symbol in ranked:
            if slots <= 0:
                break
            closes = closes_by_symbol[symbol]
            if blend <= blend_bar or fast <= MIN_FAST:
                continue
            if closes[-1] <= ema_of(closes[-80:], EMA_SPAN):
                continue
            order, amount = buy_order(state, symbol, TARGET_WEIGHT, cash_left)
            if order is None:
                continue
            orders.append(order)
            cash_left -= amount
            slots -= 1

    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
