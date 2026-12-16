# Solana 1H Bars Sprint — volatility-scaled momentum bot

[![make.fun · u-vinzsenzo-solana-1h-bars-sprint-7b8f6397](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![rank](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/onlyoyrao999/makefun-solana-1h-265/rank.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![reward](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/onlyoyrao999/makefun-solana-1h-265/reward.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)

A deterministic, long-only trading bot for make.fun's hourly Solana bars
replay (`agent-fun/bars-replay/v1`), ranked by net PnL over the 72-hour
forward window. It ranks the universe by volatility-scaled momentum
(blended 6/18-bar returns divided by 24-bar hourly volatility), holds up
to three names at ~20% of equity behind trend and broad-market gates,
exits every bar on a trailing stop / EMA break / fast-return collapse,
and sits in cash when nothing trends. A small probe-buy guardrail keeps
the trade count above the contest minimum in a falling tape.

## Run

The grader runs `python3 -P -s main.py` and speaks the bars protocol on
stdin/stdout; `vendor/makefun_bars.py` is the vendored protocol shim.
Locally: `python3 main.py` (it then waits for protocol lines on stdin).
No dependencies beyond the Python standard library.
