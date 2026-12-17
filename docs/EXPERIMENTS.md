# Experiment results

Recorded 2026-12-17T17:17:34+00:00 on macOS-26.6-arm64-arm-64bit (10 CPUs, Python 3.12.16).
Each comparison: 15 measured runs per side, 2 warm-up rounds, taking turns. Metric: wall time. Threshold 5%, alpha 0.05.

## False alarms (same program on both sides)

| Verdict | Count |
|---|---|
| no meaningful change | 18 of 20 |
| inconclusive | 2 of 20 |

## Sensitivity (known extra work added)

| Extra work added | Reported as regression | Median measured change |
|---|---|---|
| +2% | 0 of 5 | +1.7% |
| +5% | 0 of 5 | +3.6% |
| +10% | 1 of 5 | +7.2% |
| +20% | 5 of 5 | +13.6% |
