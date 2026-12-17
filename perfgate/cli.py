"""Command line interface.

    perfgate run -n 20 -o base.json -- python app.py
    perfgate compare base.json new.json
    perfgate ab -n 20 --base "python old.py" --new "python new.py"

``compare`` and ``ab`` exit with code 1 when they find a regression, so a CI
pipeline can stop a change that makes things slower.
"""

from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path

from . import __version__, results
from .compare import any_inconclusive, compare_all
from .html import plain_sentence, to_html
from .measure import CommandFailed, Sample, busy_warning, load_average, run_interleaved
from .report import any_regression, to_markdown, to_text

EXIT_OK = 0
EXIT_REGRESSION = 1
EXIT_ERROR = 2


def _split(command: str) -> list[str]:
    """Split a quoted command string into a list of arguments."""
    if os.name != "nt":
        return shlex.split(command)
    # On Windows, POSIX rules would treat backslashes in paths as escapes, so
    # split without them and remove the surrounding quotes ourselves.
    parts = shlex.split(command, posix=False)
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p for p in parts]


def _progress(done: int, total: int) -> None:
    print(f"\r  round {done}/{total}", end="", file=sys.stderr, flush=True)
    if done == total:
        print(file=sys.stderr)


def _measure(commands: dict[str, list[str]], runs: int, warmup: int) -> dict[str, list[Sample]]:
    """Measure, and warn if other programs kept the machine busy meanwhile."""
    load_before = load_average()
    samples = run_interleaved(commands, runs, warmup, _progress)
    cpus = os.cpu_count()
    # Before measuring, PerfGate adds no load itself; afterwards the 1-minute
    # average still includes about one process of its own.
    warning = busy_warning(load_before, cpus, own=0) or busy_warning(load_average(), cpus)
    if warning:
        print(warning, file=sys.stderr)
    return samples


def _report(
    base: list[Sample],
    new: list[Sample],
    args: argparse.Namespace,
    title: str,
    command: str = "",
) -> int:
    comparison = compare_all(base, new, args.threshold, args.alpha)
    for r in comparison:
        print(plain_sentence(r, args.threshold))
    print()
    print(to_text(comparison), flush=True)
    markdown = to_markdown(comparison, title)
    if args.html:
        page = to_html(title, comparison, base, new, args.threshold, command)
        Path(args.html).write_text(page, encoding="utf-8")
        print(f"\nReport written to {args.html}")
    if args.markdown:
        Path(args.markdown).write_text(markdown, encoding="utf-8")
    # In GitHub Actions, this file is shown on the run's summary page.
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if args.summary and summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")
    if any_regression(comparison) and not args.no_fail:
        print("\nRegression found.", file=sys.stderr)
        return EXIT_REGRESSION
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("error: give the command to measure after --", file=sys.stderr)
        return EXIT_ERROR
    samples = _measure({"run": command}, args.runs, args.warmup)
    results.save(Path(args.output), command, samples["run"], args.warmup)
    print(f"Saved {len(samples['run'])} runs to {args.output}")
    return EXIT_OK


def cmd_compare(args: argparse.Namespace) -> int:
    base_meta, base = results.load(Path(args.base))
    new_meta, new = results.load(Path(args.new))
    if base_meta["machine"] != new_meta["machine"]:
        print(
            "warning: the two files were recorded on different machines; "
            "differences may come from the machine, not the code.",
            file=sys.stderr,
        )
    title = args.title or f"{args.base} vs {args.new}"
    return _report(base, new, args, title, " ".join(new_meta["command"]))


def measure_ab(
    commands: dict[str, list[str]],
    runs: int,
    warmup: int,
    max_runs: int | None = None,
    threshold_pct: float = 5.0,
    alpha: float = 0.05,
) -> dict[str, list[Sample]]:
    """Measure ``base`` and ``new``, taking turns.

    If ``max_runs`` is given and any metric is still inconclusive, measure
    more batches (each as big as the first) until every metric has a clear
    answer or ``max_runs`` is reached. No warm-up is needed for the extra
    batches: the commands are already warm.
    """
    if max_runs is not None and max_runs < runs:
        raise ValueError("--max-runs must be at least --runs")
    samples = _measure(commands, runs, warmup)
    while max_runs is not None:
        done = len(samples["base"])
        remaining = max_runs - done
        if remaining < 2:
            break
        comparison = compare_all(samples["base"], samples["new"], threshold_pct, alpha)
        if not any_inconclusive(comparison):
            break
        extra = min(runs, remaining)
        print(
            f"Not sure yet after {done} runs; measuring {extra} more (up to {max_runs}).",
            file=sys.stderr,
        )
        more = _measure(commands, extra, 0)
        for name in samples:
            samples[name].extend(more[name])
    return samples


def cmd_ab(args: argparse.Namespace) -> int:
    commands = {"base": _split(args.base), "new": _split(args.new)}
    samples = measure_ab(
        commands, args.runs, args.warmup, args.max_runs, args.threshold, args.alpha
    )
    title = args.title or "Before vs after"
    return _report(samples["base"], samples["new"], args, title, f"{args.base}  vs  {args.new}")


def _add_decision_options(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--threshold",
        type=float,
        default=5.0,
        help="smallest change in percent that counts (default 5)",
    )
    p.add_argument("--alpha", type=float, default=0.05, help="significance level (default 0.05)")
    p.add_argument("--title", help="heading for the reports")
    p.add_argument("--html", help="also write a visual HTML report to this file")
    p.add_argument("--markdown", help="also write the result table to this file")
    p.add_argument(
        "--summary", action="store_true", help="append the table to the GitHub Actions summary"
    )
    p.add_argument("--no-fail", action="store_true", help="exit 0 even when a regression is found")


def _add_run_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("-n", "--runs", type=int, default=20, help="measured runs (default 20)")
    p.add_argument("-w", "--warmup", type=int, default=2, help="runs to discard first (default 2)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="perfgate", description="Catch real performance regressions, not noise."
    )
    parser.add_argument("--version", action="version", version=f"perfgate {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="measure one command and save the results")
    _add_run_options(p_run)
    p_run.add_argument("-o", "--output", required=True, help="JSON file to write")
    p_run.add_argument("command", nargs=argparse.REMAINDER, help="command after --")
    p_run.set_defaults(func=cmd_run)

    p_cmp = sub.add_parser("compare", help="compare two saved result files")
    p_cmp.add_argument("base")
    p_cmp.add_argument("new")
    _add_decision_options(p_cmp)
    p_cmp.set_defaults(func=cmd_compare)

    p_ab = sub.add_parser("ab", help="measure two commands, taking turns, and compare")
    p_ab.add_argument("--base", required=True, help="baseline command, quoted")
    p_ab.add_argument("--new", required=True, help="changed command, quoted")
    _add_run_options(p_ab)
    p_ab.add_argument(
        "--max-runs",
        type=int,
        help="if a result is inconclusive, keep measuring more rounds up to this many runs",
    )
    _add_decision_options(p_ab)
    p_ab.set_defaults(func=cmd_ab)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (CommandFailed, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
