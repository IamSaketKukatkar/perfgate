import random

import pytest
from scipy import stats as sp

from perfgate.stats import _ranks, bootstrap_ci, holm, mann_whitney_u, median, percent_change


def test_median_odd_and_even():
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 3, 2]) == 2.5


def test_median_empty_raises():
    with pytest.raises(ValueError):
        median([])


def test_percent_change():
    assert percent_change([10, 10, 10], [11, 11, 11]) == pytest.approx(10.0)
    assert percent_change([10, 10, 10], [9, 9, 9]) == pytest.approx(-10.0)


def test_percent_change_zero_baseline():
    with pytest.raises(ValueError):
        percent_change([0, 0], [1, 1])


def test_ranks_average_ties():
    assert _ranks([10, 20, 20, 30]) == [1, 2.5, 2.5, 4]


def test_ranks_match_scipy():
    rng = random.Random(1)
    values = [rng.randint(0, 5) for _ in range(40)]
    assert _ranks(values) == pytest.approx(list(sp.rankdata(values)))


@pytest.mark.parametrize("seed", range(25))
def test_mann_whitney_matches_scipy(seed):
    rng = random.Random(seed)
    a = [rng.gauss(1.0, 0.1) for _ in range(rng.randint(5, 40))]
    b = [rng.gauss(1.0 + rng.choice([0, 0.05, 0.2]), 0.1) for _ in range(rng.randint(5, 40))]
    u, p = mann_whitney_u(a, b)
    ref = sp.mannwhitneyu(a, b, alternative="two-sided", method="asymptotic")
    assert u == pytest.approx(ref.statistic)
    assert p == pytest.approx(ref.pvalue, rel=1e-9, abs=1e-12)


def test_mann_whitney_with_ties_matches_scipy():
    a = [1, 2, 2, 3, 3, 3, 4]
    b = [2, 3, 3, 4, 4, 5, 5, 6]
    u, p = mann_whitney_u(a, b)
    ref = sp.mannwhitneyu(a, b, alternative="two-sided", method="asymptotic")
    assert u == pytest.approx(ref.statistic)
    assert p == pytest.approx(ref.pvalue)


def test_mann_whitney_identical_values():
    assert mann_whitney_u([5, 5, 5], [5, 5, 5])[1] == 1.0


def test_mann_whitney_empty_raises():
    with pytest.raises(ValueError):
        mann_whitney_u([], [1.0])


def test_bootstrap_ci_is_repeatable_and_contains_estimate():
    rng = random.Random(3)
    base = [rng.gauss(1.0, 0.05) for _ in range(30)]
    new = [rng.gauss(1.1, 0.05) for _ in range(30)]
    first = bootstrap_ci(base, new, seed=7)
    assert first == bootstrap_ci(base, new, seed=7)
    low, high = first
    assert low <= percent_change(base, new) <= high


def test_bootstrap_ci_narrows_with_more_data():
    rng = random.Random(4)
    small_b = [rng.gauss(1, 0.1) for _ in range(10)]
    small_n = [rng.gauss(1, 0.1) for _ in range(10)]
    big_b = [rng.gauss(1, 0.1) for _ in range(200)]
    big_n = [rng.gauss(1, 0.1) for _ in range(200)]
    small = bootstrap_ci(small_b, small_n)
    big = bootstrap_ci(big_b, big_n)
    assert (big[1] - big[0]) < (small[1] - small[0])


def test_bootstrap_bad_confidence():
    with pytest.raises(ValueError):
        bootstrap_ci([1, 2], [1, 2], confidence=1.5)


def test_holm_by_hand():
    # Sorted: 0.01 * 3 = 0.03, 0.03 * 2 = 0.06, 0.04 * 1 = 0.04 -> raised to 0.06.
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_holm_caps_at_one_and_keeps_single_value():
    assert holm([0.5, 0.9]) == [1.0, 1.0]
    assert holm([0.02]) == [0.02]
    assert holm([]) == []
