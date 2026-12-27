# VCP formula validation protocol

## Current code interpretation

See `scanner/vcp.py`. The ten boolean predicates are evaluated in Python only. No LLM participates in technical calculations.

- EMA: pandas `ewm(span=n, adjust=False, min_periods=n).mean()`.
- SMA: simple rolling arithmetic mean.
- WMA: linear weights 1..n, oldest to newest.
- Weekly bars: Friday-ending OHLCV aggregation; volume summed.
- Daily bar: last completed session before scan date.
- Weekly bar: Friday-labelled week; a shortened week is complete only when all remaining weekdays through Friday are explicitly present in the exchange holiday file.

## Required original-scanner comparison

Before equivalence is claimed, record one stock, exchange and scan date from the original scanner and compare:

1. Daily close and daily SMA(50).
2. Daily EMA(13) at current and 20-session lag.
3. Weekly OHLCV bars, including the last completed week.
4. Weekly EMA(13), EMA(26) at current and 20-week lag.
5. Weekly SMA(40) current, 5-week and 10-week lag; SMA(50) current.
6. Condition 4 rolling minimum and Condition 5 rolling maximum intermediate series.
7. WMA(8), SMA(8), and the exact scaled value for Condition 9.
8. Each of the ten pass/fail booleans.

Do not tune the implementation to match one final pass/fail result while intermediate values differ. Reconcile the exact DSL semantics first.

## Ambiguities retained rather than hidden

- `Weekly Min(50, Weekly Low × 1.3)` and `Weekly Max(50, Weekly High × 0.75)` are interpreted as rolling extrema after multiplying each weekly low/high.
- Condition 6 compares daily EMA(13) 20 trading sessions ago to weekly EMA(26) 20 weekly bars ago.
- EMA initialization can differ between platforms even when the span is identical.
- A WMA's weight orientation must be checked against the source scanner.
- The exact treatment of exchange-holiday shortened weeks depends on a complete holiday calendar.
