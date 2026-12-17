"""Turn two sets of measurements into a verdict for each metric."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from .measure import METRICS, Sample
from .stats import bootstrap_ci, holm, mann_whitney_u, median, percent_change


class Verdict(StrEnum):
    REGRESSION = "regression"  # real and bigger than the threshold: worse
    IMPROVEMENT = "improvement"  # real and bigger than the threshold: better
    NO_CHANGE = "no meaningful change"  # whole interval inside +/- threshold
    INCONCLUSIVE = "inconclusive"  # not enough evidence either way


@dataclass
class MetricResult:
    metric: str
    base_median: float
    new_median: float
    change_pct: float
    ci_low: float
    ci_high: float
    p_value: float
    verdict: Verdict


def decide(
    ci_low: float, ci_high: float, p_value: float, threshold_pct: float, alpha: float
) -> Verdict:
    """The decision rule. For every metric, lower is better.

    A regression needs two things at once:
      * the difference is statistically real (p_value < alpha), and
      * it is big enough to matter: even the low end of the 95% interval is
        above the threshold.
    Requiring both keeps PerfGate from failing a build over a real but tiny
    change, or over a big-looking change that is just noise.
    """
    significant = p_value < alpha
    if significant and ci_low > threshold_pct:
        return Verdict.REGRESSION
    if significant and ci_high < -threshold_pct:
        return Verdict.IMPROVEMENT
    if -threshold_pct <= ci_low and ci_high <= threshold_pct:
        return Verdict.NO_CHANGE
    return Verdict.INCONCLUSIVE


def compare_metric(
    metric: str,
    base: list[Sample],
    new: list[Sample],
    threshold_pct: float = 5.0,
    alpha: float = 0.05,
) -> MetricResult | None:
    """Compare one metric. Returns None if it was not recorded (e.g. Windows)."""
    base_values = [getattr(s, metric) for s in base]
    new_values = [getattr(s, metric) for s in new]
    if None in base_values or None in new_values:
        return None

    change = percent_change(base_values, new_values)
    ci_low, ci_high = bootstrap_ci(base_values, new_values)
    _, p_value = mann_whitney_u(base_values, new_values)
    return MetricResult(
        metric=metric,
        base_median=median(base_values),
        new_median=median(new_values),
        change_pct=change,
        ci_low=ci_low,
        ci_high=ci_high,
        p_value=p_value,
        verdict=decide(ci_low, ci_high, p_value, threshold_pct, alpha),
    )


def compare_all(
    base: list[Sample],
    new: list[Sample],
    threshold_pct: float = 5.0,
    alpha: float = 0.05,
) -> list[MetricResult]:
    """Compare every recorded metric.

    The p-values are Holm-adjusted across the metrics before deciding, so
    testing three metrics does not raise the chance of a false alarm.
    """
    results = []
    for metric in METRICS:
        result = compare_metric(metric, base, new, threshold_pct, alpha)
        if result is not None:
            results.append(result)
    adjusted = holm([r.p_value for r in results])
    return [
        replace(r, p_value=p, verdict=decide(r.ci_low, r.ci_high, p, threshold_pct, alpha))
        for r, p in zip(results, adjusted, strict=True)
    ]


def any_inconclusive(results: list[MetricResult]) -> bool:
    return any(r.verdict is Verdict.INCONCLUSIVE for r in results)
