"""Check PerfGate against itself on this machine.

1. False alarms: compare the workload with itself many times. Every
   "regression" or "improvement" here is a false alarm.
2. Sensitivity: add a known slowdown (2%, 5%, 10%, 20%) and count how often
   PerfGate reports it as a regression.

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

from perfgate.compare import compare_metric  # noqa: E402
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=20, help="A/A comparisons")
    parser.add_argument("--sens-repeats", type=int, default=5, help="trials per slowdown")
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--warmup", type=int, default=2)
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

    out = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": machine_info(),
        "settings": vars(args) | {"threshold_pct": 5.0, "alpha": 0.05},
        "duration_s": round(time.time() - started, 1),
        "aa": aa,
        "sensitivity": {str(k): v for k, v in sensitivity.items()},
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
    (docs / "EXPERIMENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
