"""Pump.fun 6H Paper Sprint (Dec 25) — second-wave harvester.

What the kit says, in the numbers that matter here:
- 10 SOL of paper capital, at most 5 open positions, one buy
  capped at 1% of a coin's real SOL reserve, roughly 1.25% of
  curve fees per side plus a fixed per-order fee, 2 slots of
  latency on every order.
- Despite the title, the final window is 24 hours of pump.fun
  chain data collected after entries close. A prize needs net
  PnL above zero after fees, a round trip of at least
  0.01 SOL on at least 20 distinct coins, and maximum
  drawdown of 50% or less. Cash scores zero; one coin fails
  the breadth rail.
- 24 hours is a long window with thousands of launches. The
  binding constraint is not finding twenty coins, it is
  turning five slots over fast enough that the twenty are the
  good ones, and not sitting in a flat position while the
  next wave prints without us.

The design, built for that window:

- Buy the second wave, not the first candle. A coin is
  buyable only when three things agree: its real reserve has
  grown at least 28% over roughly the last 750 slots, its
  price is between 1.15x and 2.8x first sight (demand is real
  but not already exhausted), and the reserve has not sagged
  more than 3% over the last ~150 slots (nobody is quietly
  distributing into the strength). Reserve between 2.5 and
  90 SOL, at least 15 trades printed, under about an hour
  old. Price alone can be painted; reserve that keeps
  arriving, holds, and lifts price with it is harder to fake.
- Rank candidates by inflow velocity, fastest first, so the
  five slots go to the strongest current rather than the
  biggest puddle.
- Stake 0.06 SOL, clipped by the 1%-of-reserve cap, never
  under 0.012 SOL so every round trip clears the 0.01 SOL
  rail after fees. Five stakes risk at most 0.3 of 10 SOL,
  which keeps the 50% drawdown rail out of reach by
  construction while still sizing winners to matter.
- Exits are mechanical and checked before entries: take
  profit at +85%, stop at -28%, trail 25% under the peak
  once up 25%, leave if the reserve collapses under 0.6 SOL,
  and — the 24-hour rule — a stagnation exit: a position
  still under +5% after about 12 minutes is sold to free the
  slot. In a day-long window a flat coin is not neutral, it
  is a blocked slot. Hard time exit at about 24 minutes.
- One buy per mint, ever. Breadth is paid; rebuying our own
  exit liquidity is not.

Determinism: every decision is a function of batch contents
and slot numbers. No clock, no randomness, integer arithmetic
throughout, so the two graded executions produce
byte-identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# Entry window: second wave — inflow proven, held, and priced.
MIN_RESERVE = 5 * SOL // 2        # 2.5 SOL of strangers' money
MAX_RESERVE = 90 * SOL            # beyond this the move is mature
MIN_TRADES = 15                   # printed trades before trusting it
VELOCITY_SLOTS = 750              # look-back for reserve growth
VELOCITY_NUM = 128                # reserve >= 128% of look-back
VELOCITY_DEN = 100
SAG_SLOTS = 150                   # short look-back for distribution
SAG_NUM = 97                      # reserve >= 97% of short look-back
MIN_PRICE_NUM = 115               # price >= 1.15x first sight
MAX_PRICE_NUM = 280               # price <= 2.8x first sight
MAX_AGE_SLOTS = 9000              # ~60 min: old coins rarely revive

STAKE = 6 * SOL // 100            # 0.06 SOL per coin
MIN_STAKE = 12_000_000            # 0.012 SOL, clears the round-trip rail

# Exit rails, integer percents of cost so no float can flip a call.
TAKE_PROFIT_PCT = 185
STOP_LOSS_PCT = 72
TRAIL_ARM_PCT = 125               # trail only once up 25%
TRAIL_PCT = 75                    # of peak value
STAGNATION_SLOTS = 1800           # ~12 minutes
STAGNATION_PCT = 105              # still under +5% by then: leave
MAX_HOLD_SLOTS = 3600             # ~24 minutes, hard stop
COLLAPSE_RESERVE = 3 * SOL // 5   # 0.6 SOL: the crowd has left

SLIPPAGE_BPS = 3000               # wide: small stakes, fast curves

reserve_history = {}   # mint -> list of (slot, real_quote_reserves)
first_price = {}       # mint -> scaled price at first sight
peak_value = {}        # mint -> best position value seen, lamports
held_since = {}        # mint -> slot its position was first seen
traded = set()         # mints already bought; never rebuy
exiting = set()        # mints with a sell already sent


def scaled_price(curve):
    """Quote-per-token scaled by 1e12; integers only, no float drift."""
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves * 10**12 // curve.virtual_token_reserves


def observe(state, batch):
    """Sample reserve and price for every mint touched this batch."""
    for event in batch["events"]:
        mint = event["mint"]
        curve = state.curves.get(mint)
        if curve is None:
            continue
        price = scaled_price(curve)
        if price is not None and mint not in first_price:
            first_price[mint] = price
        history = reserve_history.setdefault(mint, [])
        # Thin samples to one per 50 slots; keep both look-backs covered.
        if not history or state.slot - history[-1][0] >= 50:
            history.append((state.slot, curve.real_quote_reserves))
            cutoff = state.slot - VELOCITY_SLOTS - 200
            while len(history) > 2 and history[1][0] <= cutoff:
                history.pop(0)


def baseline_at(mint, slot, lookback):
    """Reserve sampled about `lookback` slots ago, or None.

    The baseline must be recent enough to belong to the window
    it claims to measure: a coin unseen for a long stretch
    cannot pass on growth spread over far more than the
    look-back, which is drift, not the inflow we buy.
    """
    history = reserve_history.get(mint) or []
    chosen = None
    for sample_slot, sample_reserve in history:
        if sample_slot <= slot - lookback + 100:
            chosen = (sample_slot, sample_reserve)
        else:
            break
    if chosen is None or chosen[0] < slot - lookback - 200:
        return None
    return chosen[1]


def inflow_ok(mint, slot, reserve_now):
    """Velocity over 750 slots, and no distribution sag over 150."""
    base = baseline_at(mint, slot, VELOCITY_SLOTS)
    if not base or reserve_now * VELOCITY_DEN < base * VELOCITY_NUM:
        return False
    recent = baseline_at(mint, slot, SAG_SLOTS)
    if recent and reserve_now * 100 < recent * SAG_NUM:
        return False
    return True


def velocity_rank(mint, slot, reserve_now):
    """Growth ratio scaled by 1000, for ordering candidates."""
    base = baseline_at(mint, slot, VELOCITY_SLOTS)
    if not base:
        return 0
    return reserve_now * 1000 // base


def exit_orders(state):
    """Mechanical exits first: freeing slots beats finding entries."""
    orders = []
    for mint in sorted(state.positions):
        if mint in exiting:
            continue
        held = state.positions[mint]
        curve = state.curves.get(mint)
        price = scaled_price(curve)
        if held.token_amount <= 0 or price is None or curve.complete:
            continue
        if mint not in held_since:
            held_since[mint] = state.slot
        value = held.token_amount * price // 10**12
        if value > peak_value.get(mint, 0):
            peak_value[mint] = value
        cost = held.cost_lamports
        peak = peak_value[mint]
        held_for = state.slot - held_since[mint]
        should_exit = (
            value * 100 >= cost * TAKE_PROFIT_PCT
            or value * 100 <= cost * STOP_LOSS_PCT
            or (peak * 100 >= cost * TRAIL_ARM_PCT
                and value * 100 <= peak * TRAIL_PCT)
            or (held_for >= STAGNATION_SLOTS
                and value * 100 < cost * STAGNATION_PCT)
            or held_for >= MAX_HOLD_SLOTS
            or curve.real_quote_reserves < COLLAPSE_RESERVE
        )
        if should_exit:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": held.token_amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            exiting.add(mint)
    return orders


def entry_orders(state, batch, room):
    """Buy the second wave, fastest inflow first, while slots allow."""
    if room <= 0:
        return []
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    scored = []
    seen = set()
    for event in batch["events"]:
        mint = event["mint"]
        if mint in seen or mint in traded or mint in state.positions:
            continue
        seen.add(mint)
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        reserve = curve.real_quote_reserves
        if not (MIN_RESERVE <= reserve <= MAX_RESERVE):
            continue
        if curve.trades < MIN_TRADES:
            continue
        if curve.created_slot is not None and state.slot - curve.created_slot > MAX_AGE_SLOTS:
            continue
        price = scaled_price(curve)
        first = first_price.get(mint)
        if price is None or not first:
            continue
        if price * 100 < first * MIN_PRICE_NUM:
            continue
        if price * 100 > first * MAX_PRICE_NUM:
            continue
        if not inflow_ok(mint, state.slot, reserve):
            continue
        scored.append((velocity_rank(mint, state.slot, reserve), mint))
    scored.sort(key=lambda item: (-item[0], item[1]))
    orders = []
    for _rank, mint in scored:
        if len(orders) >= room or len(orders) >= caps["max_orders_per_batch"]:
            break
        amount = min(STAKE, state.max_buy_lamports(mint))
        if amount < MIN_STAKE or free < amount + tx:
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        traded.add(mint)
        free -= amount + tx
    return orders


def on_batch(state, batch):
    observe(state, batch)
    orders = exit_orders(state)
    caps = state.hello["caps"]
    # Sells sent now free their slot only when they fill, so entries
    # may use only the slots already free before this batch.
    room = caps["max_open_positions"] - state.committed_position_count()
    orders.extend(entry_orders(state, batch, room))
    return orders[: caps["max_orders_per_batch"]]


def selftest():
    assert MIN_STAKE > 10_000_000, "stake must clear the 0.01 SOL rail"
    assert STAKE * 5 <= 3 * SOL // 10, "five stakes risk at most 0.3 SOL"
    assert MIN_RESERVE < MAX_RESERVE
    # Velocity: +40% over the look-back with no sag passes.
    reserve_history["probe"] = [(0, 2 * SOL), (600, 27 * SOL // 10)]
    assert inflow_ok("probe", 750, 28 * SOL // 10)
    # Flat reserve fails velocity.
    assert not inflow_ok("probe", 750, 21 * SOL // 10)
    # Growth, then a distribution sag in the last 150 slots: fails.
    reserve_history["sag"] = [(0, 2 * SOL), (600, 32 * SOL // 10)]
    assert not inflow_ok("sag", 750, 29 * SOL // 10)
    # A stale baseline must not pass: growth spread over 10,000
    # slots is drift, not the 750-slot inflow the entry buys.
    reserve_history["stale"] = [(0, 2 * SOL)]
    assert not inflow_ok("stale", 10_000, 3 * SOL)
    assert not inflow_ok("never-seen", 750, 5 * SOL)
    # Second pass: drawdown discipline. Worst case if every open
    # stake hits its -28% stop together must stay far inside the
    # 50% drawdown gate on 10 SOL, and the hard hold must expire
    # before a position can ride a full curve round trip.
    worst_stop = STAKE * 5 * 28 // 100
    assert worst_stop < SOL // 10, "stops together under 0.1 SOL"
    assert MAX_HOLD_SLOTS <= 3600, "hard exit within ~24 minutes"
    assert MIN_STAKE * 20 >= SOL // 5, "20 round trips stay funded"
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        makefun_bot.run(on_batch)
