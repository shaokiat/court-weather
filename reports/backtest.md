# Backtest: clim-v1

Generated 2026-12-13 by `cw backtest`. Test slots 2019-01-07 to 2026-12-01, every court x hour 07:00-21:00.
Each week (Monday C) is predicted only from hours before C - 14 days (booking lead). Prior strength 20.

**Verdict: FAIL** (bar: >= 15% fewer rain-outs than the best habit baseline and BSS > 0).
Model picks rain out 2.5% of the time vs 1.6% for the best habit: -56.2% fewer. BSS -0.017.

## Decision simulation (2 weekend slots per court-week, 07:00-21:00)

| strategy | slots | rain_out_pct |
|---|---|---|
| Random weekend slot | 2958 | 1.08 |
| Habit: always 19:00 | 2871 | 1.6 |
| Habit: always 08:00 | 2900 | 1.97 |
| Model (2 lowest-odds slots) | 2958 | 2.5 |

Rain-outs avoided by the model vs each baseline: Random weekend slot -131.5%, Habit: always 19:00 -56.2%, Habit: always 08:00 -26.9%.

## Probability skill

Slots 154,222, base rate 1.63%. Brier model 0.01639 vs monthly climatology without hour 0.01611; BSS -0.017.

### By season

| season | slots | rain_out_pct | bss |
|---|---|---|---|
| Inter-monsoon 1 (Apr-May) | 25462 | 1.8 | -0.0145 |
| Inter-monsoon 2 (Oct-Nov) | 23867 | 2.0 | -0.0048 |
| NE monsoon (Dec-Mar) | 53911 | 2.1 | -0.0183 |
| SW monsoon (Jun-Sep) | 50982 | 0.9 | -0.0291 |

Weekend-pick rain-out % by season:

| season | Habit: always 08:00 | Habit: always 19:00 | Model (2 lowest-odds slots) | Random weekend slot |
|---|---|---|---|---|
| Inter-monsoon 1 (Apr-May) | 0.2 | 0.0 | 1.1 | 0.8 |
| Inter-monsoon 2 (Oct-Nov) | 0.0 | 7.1 | 1.7 | 2.2 |
| NE monsoon (Dec-Mar) | 5.7 | 1.7 | 6.1 | 1.3 |
| SW monsoon (Jun-Sep) | 0.0 | 0.0 | 0.1 | 0.6 |

### Reliability

| bin | slots | predicted_pct | observed_pct |
|---|---|---|---|
| 0.0 | 152451 | 2.3 | 1.6 |
| 0.1 | 1771 | 11.7 | 3.3 |

## Limits
- Station rainfall is not quality-controlled (NEA disclaimer); stuck-sensor checks not done yet.
- Venue location stands in for each court; stations are 1-3 km apart.
- Rain-out = inverse-distance-weighted wet minutes >= 30 in the hour; not yet calibrated against real cancellations.
