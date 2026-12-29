# JepHanz Crypto Momentum

[![make.fun](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/jephanz/predicted-crypto-jephanz-20261229/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/jephanz/predicted-crypto-jephanz-20261229/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

A volatility-targeted spot trend bot for the predicted-crypto-week-02 race
on predicted.gg. It trades BTC-USD, ETH-USD and SOL-USD spot only: no
leverage, no hourly funding, no liquidation tail, because the score is
annualised MPPM at gamma 10, which punishes variance far more than it
rewards raw return, and floors any liquidated entry at -100.

## Strategy

Five candidates were weighed: spot EMA trend long/flat, leveraged perp
mean-reversion, perp momentum with a funding filter, a spot dip-buy
ladder, and a volatility-targeted spot trend blend. The blend won. Each
hour it reads Kraken hourly closes, requires the 12-hour EMA above the
26-hour EMA plus positive 24-hour momentum, then sizes each coin's slice
of a 60%-of-equity gross cap by trend strength scaled down when realised
hourly volatility rises. Exposure therefore shrinks exactly when daily
return splits would otherwise swing, and goes flat in downtrends instead
of shorting into funding and mark-price liquidation risk.

Every order is tagged `mf1.<commit8>.<n>`, one order opens at most 10% of
equity (the race allows 25%), and small hourly rebalancing clips clear
the ten-fill gate early in the week.

## Run

The sandbox entrypoint only copies the signed bind receipt:

    python3 main.py            # copies PREDICTED.json to /output/

The live bot runs on the entrant's own machine, standard library only.
The API key stays outside the repository, in the environment or in a
mode-600 JSON file:

    PREDICTED_KEY_FILE=/path/to/agent.json RACE_COMMIT8=<commit8> python3 bot.py
    PREDICTED_KEY_FILE=/path/to/agent.json RACE_COMMIT8=<commit8> python3 bot.py --dry-run

`PREDICTED.json` binds the predicted.gg agent to this entry by signed
receipt; the resting bind order never fills.
