"""A one-file HTML report: a plain-English verdict and a dot chart per metric.

Every dot is one real run, so a reader can see the noise and the difference
with their own eyes instead of trusting a p-value.
"""

from __future__ import annotations

import html
from datetime import datetime

from .compare import MetricResult, Verdict
from .measure import METRICS, Sample

UNITS = {"wall_s": "s", "cpu_s": "s", "peak_rss_mb": "MB"}
NAMES = {"wall_s": "Time", "cpu_s": "CPU time", "peak_rss_mb": "Memory"}


def _fmt(value: float, metric: str) -> str:
    if UNITS[metric] == "s":
        return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.2f} s"
    return f"{value:.1f} MB"


def plain_sentence(r: MetricResult, threshold_pct: float) -> str:
    """One sentence a non-statistician can read."""
    name = NAMES[r.metric]
    before, after = _fmt(r.base_median, r.metric), _fmt(r.new_median, r.metric)
    size = f"{abs(r.change_pct):.0f}%"
    if r.verdict is Verdict.IMPROVEMENT:
        return f"{name} went down {size} ({before} to {after}). This is real, not noise."
    if r.verdict is Verdict.REGRESSION:
        return f"{name} went up {size} ({before} to {after}). This is real, not noise."
    if r.verdict is Verdict.NO_CHANGE:
        return (
            f"{name} did not change in any way that matters "
            f"({before} to {after}, within {threshold_pct:g}%)."
        )
    return f"{name}: not sure yet ({before} to {after}). Run more times to decide."


def _strip_chart(metric: str, base: list[float], new: list[float]) -> str:
    """Two rows of dots, Before and After, on one shared scale."""
    width, left, right, row_h = 640, 70, 20, 34
    lo, hi = min(base + new), max(base + new)
    pad = (hi - lo) * 0.08 or hi * 0.05 or 1.0
    lo, hi = lo - pad, hi + pad

    def x(v: float) -> float:
        return left + (v - lo) / (hi - lo) * (width - left - right)

    parts = [
        f'<svg viewBox="0 0 {width} {row_h * 2 + 30}" role="img" '
        f'aria-label="{html.escape(NAMES[metric])} of every run, before and after">'
    ]
    for row, (label, values, cls) in enumerate(
        [("Before", base, "before"), ("After", new, "after")]
    ):
        y = 18 + row * row_h
        parts.append(f'<text x="0" y="{y + 4}" class="lbl">{label}</text>')
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y}" y2="{y}" class="axis"/>')
        for v in values:
            parts.append(f'<circle cx="{x(v):.1f}" cy="{y}" r="5" class="dot {cls}"/>')
        mid = sorted(values)[len(values) // 2]
        parts.append(
            f'<line x1="{x(mid):.1f}" x2="{x(mid):.1f}" y1="{y - 12}" y2="{y + 12}" '
            f'class="median {cls}"/>'
        )
    axis_y = 18 + 2 * row_h - 6
    for v in (lo + pad, (lo + hi) / 2, hi - pad):
        parts.append(
            f'<text x="{x(v):.1f}" y="{axis_y + 10}" class="tick">{_fmt(v, metric)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


CSS = """
:root { color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --ink:#15181d; --muted:#5b6470;
  --line:#d9dde3; --before:#7b8594; --after:#2563eb;
  --good:#15803d; --bad:#b91c1c; --warn:#a16207; }
@media (prefers-color-scheme: dark) { :root { --bg:#0f1115; --card:#171a21; --ink:#e8eaee;
  --muted:#9aa3ae; --line:#2b313b; --before:#8b95a5; --after:#60a5fa; --good:#4ade80;
  --bad:#f87171; --warn:#facc15; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:16px/1.5 -apple-system, "Segoe UI", system-ui, sans-serif; }
main { max-width: 760px; margin: 40px auto; padding: 0 20px; }
h1 { font-size: 28px; margin: 0 0 4px; }
.sub { color: var(--muted); margin: 0 0 28px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 20px 22px; margin-bottom: 16px; }
.verdict { font-size: 19px; font-weight: 600; margin: 0 0 12px; }
.improvement .verdict { color: var(--good); } .regression .verdict { color: var(--bad); }
.inconclusive .verdict { color: var(--warn); }
svg { width: 100%; height: auto; display: block; }
.lbl, .tick { fill: var(--muted); font-size: 12px; } .tick { text-anchor: middle; }
.axis { stroke: var(--line); }
.dot { fill-opacity: .55; } .dot.before { fill: var(--before); } .dot.after { fill: var(--after); }
.median { stroke-width: 3; } .median.before { stroke: var(--before); }
.median.after { stroke: var(--after); }
details { color: var(--muted); font-size: 14px; margin-top: 8px; }
table { border-collapse: collapse; margin-top: 6px; }
td { padding: 2px 14px 2px 0; }
footer { color: var(--muted); font-size: 13px; margin: 24px 0; }
"""


def to_html(
    title: str,
    results: list[MetricResult],
    base: list[Sample],
    new: list[Sample],
    threshold_pct: float,
    command: str = "",
) -> str:
    cards = []
    for r in results:
        b = [getattr(s, r.metric) for s in base]
        n = [getattr(s, r.metric) for s in new]
        cards.append(
            f'<section class="card {r.verdict.name.lower()}">'
            f'<p class="verdict">{html.escape(plain_sentence(r, threshold_pct))}</p>'
            f"{_strip_chart(r.metric, b, n)}"
            "<details><summary>Details</summary><table>"
            f"<tr><td>Metric</td><td>{METRICS[r.metric]}</td></tr>"
            f"<tr><td>Median before / after</td><td>{_fmt(r.base_median, r.metric)} / "
            f"{_fmt(r.new_median, r.metric)}</td></tr>"
            f"<tr><td>Change</td><td>{r.change_pct:+.1f}%</td></tr>"
            f"<tr><td>95% confidence interval</td><td>{r.ci_low:+.1f}% to {r.ci_high:+.1f}%"
            "</td></tr>"
            f"<tr><td>p-value (Mann-Whitney U, Holm-adjusted)</td><td>{r.p_value:.3g}</td></tr>"
            f"<tr><td>Runs</td><td>{len(b)} before, {len(n)} after</td></tr>"
            "</table></details></section>"
        )
    when = datetime.now().strftime("%d %b %Y, %H:%M")
    cmd = f"<code>{html.escape(command)}</code> · " if command else ""
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p class='sub'>{cmd}Each dot is one real run. The thick line is the middle "
        "(median) run.</p>"
        + "".join(cards)
        + f"<footer>Made by PerfGate on {when}.</footer></main></body></html>\n"
    )
