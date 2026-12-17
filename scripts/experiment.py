"""Check PerfGate against itself on this machine.

1. False alarms: compare the workload with itself many times. Every
   "regression" or "improvement" here is a false alarm.
2. Sensitivity: add a known slowdown (2%, 5%, 10%, 20%) and count how often
   PerfGate reports it as a regression.
3. Measuring more when unsure (--max-runs): repeat the false-alarm check, but
   let PerfGate add runs while any metric is inconclusive. Looking at the data
   several times can raise the false-alarm rate, so this checks it.

Results go to docs/experiments.json and docs/EXPERIMENTS.md. Every number in
the README comes from this script.

    python scripts/experiment.py --repeats 20 --runs 15
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from perfgate.cli import measure_ab  # noqa: E402
from perfgate.compare import Verdict, compare_all, compare_metric  # noqa: E402
from perfgate.measure import machine_info, run_interleaved  # noqa: E402

WORKLOAD = [sys.executable, str(ROOT / "examples" / "workload.py")]


def trial(slowdown: float, runs: int, warmup: int) -> dict:
    commands = {"base": WORKLOAD, "new": WORKLOAD + ["--slowdown", str(slowdown)]}
    samples = run_interleaved(commands, runs, warmup)
    r = compare_metric("wall_s", samples["base"], samples["new"])
    return {
        "change_pct": round(r.change_pct, 3),
        "ci": [round(r.ci_low, 3), round(r.ci_high, 3)],
        "p_value": r.p_value,
        "verdict": r.verdict.value,
        "base_median_s": r.base_median,
    }


def extend_trial(runs: int, warmup: int, max_runs: int) -> dict:
    commands = {"base": WORKLOAD, "new": WORKLOAD}
    samples = measure_ab(commands, runs, warmup, max_runs)
    results = compare_all(samples["base"], samples["new"])
    false_alarm = [
        r.metric for r in results if r.verdict in (Verdict.REGRESSION, Verdict.IMPROVEMENT)
    ]
    return {
        "runs_used": len(samples["base"]),
        "verdicts": {r.metric: r.verdict.value for r in results},
        "false_alarm_metrics": false_alarm,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=20, help="A/A comparisons")
    parser.add_argument("--sens-repeats", type=int, default=5, help="trials per slowdown")
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--max-runs", type=int, default=45)
    args = parser.parse_args()

    started = time.time()
    print(f"False-alarm check: {args.repeats} A/A comparisons", file=sys.stderr)
    aa = []
    for i in range(args.repeats):
        aa.append(trial(0, args.runs, args.warmup))
        print(f"  {i + 1}/{args.repeats}: {aa[-1]['verdict']}", file=sys.stderr)

    sensitivity = {}
    for slowdown in (2, 5, 10, 20):
        print(f"Sensitivity: +{slowdown}% slowdown", file=sys.stderr)
        sensitivity[slowdown] = [
            trial(slowdown, args.runs, args.warmup) for _ in range(args.sens_repeats)
        ]

    print(f"Measuring more when unsure: up to {args.max_runs} runs", file=sys.stderr)
    extended = []
    for i in range(args.repeats):
        extended.append(extend_trial(args.runs, args.warmup, args.max_runs))
        print(f"  {i + 1}/{args.repeats}: {extended[-1]}", file=sys.stderr)

    out = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": machine_info(),
        "settings": vars(args) | {"threshold_pct": 5.0, "alpha": 0.05},
        "duration_s": round(time.time() - started, 1),
        "aa": aa,
        "sensitivity": {str(k): v for k, v in sensitivity.items()},
        "extended": extended,
    }
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "experiments.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    aa_counts = Counter(t["verdict"] for t in aa)
    lines = [
        "# Experiment results",
        "",
        f"Recorded {out['created_utc']} on {out['machine']['platform']} "
        f"({out['machine']['cpu_count']} CPUs, Python {out['machine']['python']}).",
        f"Each comparison: {args.runs} measured runs per side, {args.warmup} warm-up rounds, "
        "taking turns. Metric: wall time. Threshold 5%, alpha 0.05.",
        "",
        "## False alarms (same program on both sides)",
        "",
        "| Verdict | Count |",
        "|---|---|",
    ]
    lines += [f"| {v} | {c} of {len(aa)} |" for v, c in aa_counts.most_common()]
    lines += [
        "",
        "## Sensitivity (known extra work added)",
        "",
        "| Extra work added | Reported as regression | Median measured change |",
        "|---|---|---|",
    ]
    for slowdown, trials in sensitivity.items():
        hits = sum(t["verdict"] == "regression" for t in trials)
        changes = sorted(t["change_pct"] for t in trials)
        mid = changes[len(changes) // 2]
        lines.append(f"| +{slowdown}% | {hits} of {len(trials)} | {mid:+.1f}% |")
    alarms = sum(bool(t["false_alarm_metrics"]) for t in extended)
    still = sum("inconclusive" in t["verdicts"].values() for t in extended)
    used = sorted(t["runs_used"] for t in extended)
    lines += [
        "",
        f"## Measuring more when unsure (--max-runs {args.max_runs})",
        "",
        f"Same program on both sides, {args.repeats} times. Starts with {args.runs} runs "
        f"and adds {args.runs} more while any metric (time, CPU time, memory) is "
        f"inconclusive, up to {args.max_runs}. p-values are Holm-adjusted across metrics.",
        "",
        "| Result | Count |",
        "|---|---|",
        f"| a false regression or improvement on any metric | {alarms} of {len(extended)} |",
        f"| still inconclusive at {args.max_runs} runs | {still} of {len(extended)} |",
        f"| runs used (smallest, median, largest) | {used[0]}, {used[len(used) // 2]}, "
        f"{used[-1]} |",
    ]
    (docs / "EXPERIMENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
