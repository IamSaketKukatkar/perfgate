from perfgate.compare import MetricResult, Verdict
from perfgate.html import plain_sentence


def _result(verdict, change=-50.0, metric="wall_s"):
    return MetricResult(metric, 0.66, 0.16, change, change - 1, change + 1, 0.001, verdict)


def test_sentences_are_plain():
    assert plain_sentence(_result(Verdict.IMPROVEMENT), 5) == (
        "Time went down 50% (660 ms to 160 ms). This is real, not noise."
    )
    assert plain_sentence(_result(Verdict.REGRESSION, 20.0), 5).startswith("Time went up 20%")
    assert "did not change" in plain_sentence(_result(Verdict.NO_CHANGE, 1.0), 5)
    assert "Run more times" in plain_sentence(_result(Verdict.INCONCLUSIVE, 6.0), 5)


def test_memory_uses_megabytes():
    r = MetricResult("peak_rss_mb", 132.3, 49.6, -62.5, -63, -62, 0.001, Verdict.IMPROVEMENT)
    assert "132.3 MB to 49.6 MB" in plain_sentence(r, 5)
