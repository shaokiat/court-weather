# Backtest: clim-v1

Generated 2026-12-13 by `cw backtest`. Test slots 2021-01-05 to 2026-12-01, every court x hour 07:00-21:00.
Each week (Monday C) is predicted only from hours before C - 14 days (booking lead). Prior strength 20.

**Verdict: PASS** (bar: >= 15% fewer rain-outs than the best habit baseline and BSS > 0).
Model picks rain out 0.92% of the time vs 1.43% for the best habit: 35.7% fewer. BSS 0.0048.

## Decision simulation (2 weekend slots per court-week, 07:00-21:00)

| strategy | slots | rain_out_pct |
|---|---|---|
| Model (2 lowest-odds slots) | 12122 | 0.92 |
| Habit: always 19:00 | 12064 | 1.43 |
| Random weekend slot | 12122 | 2.91 |
| Habit: always 08:00 | 12006 | 3.25 |

Rain-outs avoided by the model vs each baseline: Habit: always 19:00 35.7%, Random weekend slot 68.4%, Habit: always 08:00 71.7%.

## Probability skill

Slots 632,925, base rate 2.72%. Brier model 0.02633 vs monthly climatology without hour 0.02646; BSS 0.0048.

### By season

| season | slots | rain_out_pct | bss |
|---|---|---|---|
| Inter-monsoon 1 (Apr-May) | 105850 | 2.2 | -0.0003 |
| Inter-monsoon 2 (Oct-Nov) | 105241 | 3.1 | 0.0105 |
| NE monsoon (Dec-Mar) | 209612 | 3.2 | 0.0059 |
| SW monsoon (Jun-Sep) | 212222 | 2.3 | 0.0018 |

Weekend-pick rain-out % by season:

| season | Habit: always 08:00 | Habit: always 19:00 | Model (2 lowest-odds slots) | Random weekend slot |
|---|---|---|---|---|
| Inter-monsoon 1 (Apr-May) | 3.0 | 0.9 | 1.0 | 3.0 |
| Inter-monsoon 2 (Oct-Nov) | 2.3 | 0.8 | 0.8 | 2.2 |
| NE monsoon (Dec-Mar) | 2.6 | 2.3 | 1.1 | 4.0 |
| SW monsoon (Jun-Sep) | 4.4 | 1.2 | 0.7 | 2.1 |

### Reliability

| bin | slots | predicted_pct | observed_pct |
|---|---|---|---|
| 0.0 | 630873 | 2.4 | 2.7 |
| 0.1 | 2052 | 10.9 | 8.0 |

## Limits
- Station rainfall is not quality-controlled (NEA disclaimer); stuck-sensor checks not done yet.
- Venue location stands in for each court; stations are 1-3 km apart.
- Rain-out = inverse-distance-weighted wet minutes >= 30 in the hour; not yet calibrated against real cancellations.
