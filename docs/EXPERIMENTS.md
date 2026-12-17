# Experiment results

Recorded 2026-12-17T18:47:23+00:00 on macOS-26.6-arm64-arm-64bit (10 CPUs, Python 3.12.16).
Each comparison: 15 measured runs per side, 2 warm-up rounds, taking turns. Metric: wall time. Threshold 5%, alpha 0.05.

## False alarms (same program on both sides)

| Verdict | Count |
|---|---|
| no meaningful change | 11 of 20 |
| inconclusive | 9 of 20 |

## Sensitivity (known extra work added)

| Extra work added | Reported as regression | Median measured change |
|---|---|---|
| +2% | 0 of 5 | +1.4% |
| +5% | 0 of 5 | +4.9% |
| +10% | 3 of 5 | +9.8% |
| +20% | 5 of 5 | +17.0% |

## Measuring more when unsure (--max-runs 45)

Same program on both sides, 20 times. Starts with 15 runs and adds 15 more while any metric (time, CPU time, memory) is inconclusive, up to 45. p-values are Holm-adjusted across metrics.

| Result | Count |
|---|---|
| a false regression or improvement on any metric | 0 of 20 |
| still inconclusive at 45 runs | 0 of 20 |
| runs used (smallest, median, largest) | 15, 15, 30 |
