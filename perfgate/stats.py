"""Statistics used to compare two sets of measurements.

Everything here uses only the Python standard library, so each step can be
read and checked by hand. The tests compare the results against SciPy.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence


def median(values: Sequence[float]) -> float:
    """The middle value. One very slow run barely moves it, unlike the mean."""
    if not values:
        raise ValueError("median of an empty list")
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def percent_change(base: Sequence[float], new: Sequence[float]) -> float:
    """How much the median moved, in percent. Positive means ``new`` is higher."""
    base_median = median(base)
    if base_median == 0:
        raise ValueError("baseline median is zero; percent change is undefined")
    return (median(new) - base_median) / base_median * 100


def bootstrap_ci(
    base: Sequence[float],
    new: Sequence[float],
    confidence: float = 0.95,
    resamples: int = 5000,
    seed: int = 0,
) -> tuple[float, float]:
    """A confidence interval for ``percent_change`` by bootstrapping.

    We only have one set of runs per side. To see how much the result could
    wobble by chance, we pretend each set is the whole population: draw a new
    set of the same size from it, with replacement, and recompute the percent
    change. After thousands of draws, the middle 95% of those results is the
    95% confidence interval.

    A fixed ``seed`` makes the result repeatable, which keeps tests stable.
    """
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    rng = random.Random(seed)
    results = []
    for _ in range(resamples):
        b = rng.choices(base, k=len(base))
        n = rng.choices(new, k=len(new))
        results.append(percent_change(b, n))
    results.sort()
    tail = (1 - confidence) / 2
    low = results[int(tail * resamples)]
    high = results[min(int((1 - tail) * resamples), resamples - 1)]
    return low, high


def _ranks(values: Sequence[float]) -> list[float]:
    """Rank values from 1 upwards. Tied values share the average of their ranks."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        average_rank = (i + j) / 2 + 1  # positions i..j hold ranks i+1..j+1
        for k in range(i, j + 1):
            ranks[order[k]] = average_rank
        i = j + 1
    return ranks


def mann_whitney_u(a: Sequence[float], b: Sequence[float]) -> tuple[float, float]:
    """Two-sided Mann-Whitney U test. Returns ``(U, p_value)``.

    The question it answers: if A and B came from the same distribution, how
    surprising would it be to see A's values ranked this far from B's?

    1. Put both samples together and rank them.
    2. U counts, over all pairs (one from A, one from B), how often A's value
       is the larger one. It is computed from the rank sum of A.
    3. If there is no difference, U is close to half of all pairs (n1*n2/2).
       For samples of about 10 or more, U is close to normally distributed,
       so we turn its distance from n1*n2/2 into a z-score and a p-value.

    It does not assume a bell curve, which suits timings: they usually have a
    long tail of slow runs. Ties are corrected for, and a 0.5 continuity
    correction is applied, matching SciPy's ``method="asymptotic"``.
    """
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        raise ValueError("both samples need at least one value")

    combined = list(a) + list(b)
    ranks = _ranks(combined)
    rank_sum_a = sum(ranks[:n1])
    u_a = rank_sum_a - n1 * (n1 + 1) / 2

    n = n1 + n2
    expected = n1 * n2 / 2
    tie_term = sum(t**3 - t for t in Counter(combined).values())
    variance = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))
    if variance == 0:
        # Every value is identical: there is no evidence of any difference.
        return u_a, 1.0

    z = (abs(u_a - expected) - 0.5) / math.sqrt(variance)
    z = max(z, 0.0)
    p_value = math.erfc(z / math.sqrt(2))  # two-sided normal tail
    return u_a, min(p_value, 1.0)


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values, in the same order as given.

    PerfGate tests several metrics at once (time, CPU time, memory). Each test
    has a 5% chance of a false alarm, so three tests together have a higher
    chance. Holm's method corrects for that: the smallest p-value is multiplied
    by the number of tests, the next by one less, and so on, and an adjusted
    value is never allowed to be smaller than the one before it.
    """
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, i in enumerate(order):
        running_max = max(running_max, min(1.0, (m - rank) * p_values[i]))
        adjusted[i] = running_max
    return adjusted
