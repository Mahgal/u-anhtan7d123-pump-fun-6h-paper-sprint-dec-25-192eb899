# Pump.fun 6H Paper Sprint (Dec 25): Free Entry, Top 10 Paid

[![make.fun · u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![rank](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/Mahgal/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/rank.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![reward](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/Mahgal/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/reward.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)

A second-wave paper-trading bot for the make.fun pump.fun
replay. Free entry, verified from the official kit:
`competition.yaml` carries no `entry_fee` field and
`RULES.txt` has no entry-fee section.

## Idea

The final window is 24 hours, so the scarce resource is not
coins but the five position slots. The bot buys only the
second wave: real reserve up at least 28% over roughly five
minutes, price confirmed between 1.15x and 2.8x first sight,
and no distribution sag in the last ~150 slots. Candidates
are ranked by inflow velocity, stakes are 0.06 SOL (never
under the 0.012 SOL that clears the 20-coin round-trip
guardrail), and exits are mechanical: +85% take profit, -28%
stop, a 25% trailing exit once up 25%, a reserve-collapse
exit, a 24-minute hard time exit, and a stagnation exit that
sells anything still under +5% after about 12 minutes —
in a day-long window a flat coin is a blocked slot. One buy
per mint, five positions at most, so at most 0.3 of the
10 SOL bankroll is ever at risk.

## Run

`python3 -P -s main.py` speaks the kit protocol on stdin/stdout.
`python3 main.py --selftest` runs the built-in checks. Decisions
use only batch contents and slot numbers — no clock, no
randomness — so two runs produce byte-identical action logs.

## Files

- `main.py` — the entry, written for this competition.
- `vendor/makefun_bot.py` — the official kit SDK, unmodified.
- `.makefun/owner.json` — claim file naming the entrant's wallet.

MIT licensed; see `LICENSE`.
