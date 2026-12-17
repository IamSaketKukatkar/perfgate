"""Format comparison results as a terminal table or Markdown."""

from __future__ import annotations

from .compare import MetricResult, Verdict
from .measure import METRICS

HEADERS = ["Metric", "Base median", "New median", "Change", "95% CI", "p (Holm)", "Verdict"]


def _fmt_value(value: float) -> str:
    return f"{value:.4f}" if value < 10 else f"{value:.1f}"


def _row(r: MetricResult) -> list[str]:
    return [
        METRICS[r.metric],
        _fmt_value(r.base_median),
        _fmt_value(r.new_median),
        f"{r.change_pct:+.1f}%",
        f"[{r.ci_low:+.1f}%, {r.ci_high:+.1f}%]",
        f"{r.p_value:.3g}",
        r.verdict.value,
    ]


def to_text(results: list[MetricResult]) -> str:
    rows = [HEADERS] + [_row(r) for r in results]
    widths = [max(len(row[i]) for row in rows) for i in range(len(HEADERS))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)) for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def to_markdown(results: list[MetricResult], title: str = "PerfGate result") -> str:
    lines = [f"### {title}", "", "| " + " | ".join(HEADERS) + " |"]
    lines.append("|" + "---|" * len(HEADERS))
    for r in results:
        lines.append("| " + " | ".join(_row(r)) + " |")
    return "\n".join(lines) + "\n"


def any_regression(results: list[MetricResult]) -> bool:
    return any(r.verdict is Verdict.REGRESSION for r in results)
