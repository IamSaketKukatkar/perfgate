import sys

import pytest

from perfgate.measure import CommandFailed, machine_info, measure_once, run_interleaved

PY = sys.executable


def test_measure_once_records_time():
    sample = measure_once([PY, "-c", "pass"])
    assert sample.wall_s > 0
    if sys.platform != "win32":
        assert sample.cpu_s is not None and sample.cpu_s >= 0
        assert sample.peak_rss_mb is not None and sample.peak_rss_mb > 0


@pytest.mark.skipif(sys.platform == "win32", reason="memory is not measured on Windows")
def test_peak_memory_sees_allocation():
    small = measure_once([PY, "-c", "pass"]).peak_rss_mb
    big = measure_once(
        [PY, "-c", "b = bytearray(80 * 1024 * 1024); b[::4096] = b'1' * len(b[::4096])"]
    ).peak_rss_mb
    assert big - small > 60


def test_failing_command_raises():
    with pytest.raises(CommandFailed):
        measure_once([PY, "-c", "raise SystemExit(3)"])


def test_run_interleaved_counts_and_warmup():
    calls = []
    samples = run_interleaved(
        {"a": [PY, "-c", "pass"], "b": [PY, "-c", "pass"]},
        runs=3,
        warmup=1,
        on_progress=lambda done, total: calls.append((done, total)),
    )
    assert len(samples["a"]) == 3 and len(samples["b"]) == 3
    assert calls[-1] == (4, 4)


def test_run_interleaved_validates_arguments():
    with pytest.raises(ValueError):
        run_interleaved({"a": [PY, "-c", "pass"]}, runs=1)
    with pytest.raises(ValueError):
        run_interleaved({"a": [PY, "-c", "pass"]}, runs=2, warmup=-1)


def test_machine_info_fields():
    info = machine_info()
    assert {"platform", "machine", "cpu_count", "python"} <= info.keys()
