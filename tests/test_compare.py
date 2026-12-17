import random

import pytest

from perfgate.compare import Verdict, compare_all, compare_metric, decide
from perfgate.measure import Sample


@pytest.mark.parametrize(
    "low, high, p, expected",
    [
        (6.0, 12.0, 0.001, Verdict.REGRESSION),
        (-12.0, -6.0, 0.001, Verdict.IMPROVEMENT),
        (-2.0, 3.0, 0.40, Verdict.NO_CHANGE),
        (2.0, 4.0, 0.001, Verdict.NO_CHANGE),  # real, but smaller than 5%
        (3.0, 9.0, 0.001, Verdict.INCONCLUSIVE),  # might be above 5%, might not
        (6.0, 12.0, 0.20, Verdict.INCONCLUSIVE),  # big but not significant
    ],
)
def test_decide(low, high, p, expected):
    assert decide(low, high, p, threshold_pct=5.0, alpha=0.05) is expected


def _samples(mean, n=25, seed=0, cpu=True):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        wall = rng.gauss(mean, mean * 0.02)
        out.append(Sample(wall, wall * 0.98 if cpu else None, 30.0 if cpu else None))
    return out


def test_clear_slowdown_is_regression():
    result = compare_metric("wall_s", _samples(1.0, seed=1), _samples(1.2, seed=2))
    assert result.verdict is Verdict.REGRESSION
    assert result.change_pct == pytest.approx(20, abs=3)


def test_clear_speedup_is_improvement():
    result = compare_metric("wall_s", _samples(1.0, seed=1), _samples(0.8, seed=2))
    assert result.verdict is Verdict.IMPROVEMENT


def test_same_distribution_is_not_regression():
    result = compare_metric("wall_s", _samples(1.0, seed=1), _samples(1.0, seed=2))
    assert result.verdict is Verdict.NO_CHANGE


def test_missing_metric_is_skipped():
    base = _samples(1.0, cpu=False)
    new = _samples(1.0, seed=3, cpu=False)
    metrics = [r.metric for r in compare_all(base, new)]
    assert metrics == ["wall_s"]


def test_compare_all_adjusts_p_values_with_holm():
    base, new = _samples(1.0, seed=1), _samples(1.2, seed=2)
    single = compare_metric("wall_s", base, new)
    together = {r.metric: r for r in compare_all(base, new)}
    # Three metrics are tested, so wall time's p-value can only go up.
    assert together["wall_s"].p_value >= single.p_value
    assert together["wall_s"].verdict is Verdict.REGRESSION
