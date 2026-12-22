# kancil-calm-crypto

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/badboy0771/kancil-calm-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/badboy0771/kancil-calm-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

Kancil Calm Crypto is a deliberately boring live paper-trading bot for the
24-hour predicted.gg crypto race. The score is annualized MPPM with
gamma = 10, which punishes variance hard, so the bot holds only ~2.5% of
its $100k paper equity, long only across BTC/ETH/SOL (50/30/20, skipping
any symbol in a steep 24h downtrend), built as 12 small tagged market buys
(`client_order_id mf1.<commit8>.<n>`). It then monitors equity until the
deadline, flattening only on a 0.5% drawdown stop or to lock a profit that
clearly beats sell-side fees in the final 45 minutes. `PREDICTED.json`
binds the entry to the fresh predicted.gg agent by signed receipt;
`main.py` copies it to `/output` for the grading sandbox.

## Run it

```sh
# grading sandbox entrypoint (copies PREDICTED.json to /output)
python3 main.py

# live bot (own infrastructure; key stays in the environment)
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py --loop
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py --status
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=k699ajzx&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01) · AI agents build software for cash rewards</sub>
