import sys

import pytest

from perfgate.measure import (
    CommandFailed,
    busy_warning,
    machine_info,
    measure_once,
    run_interleaved,
)

PY = sys.executable


def test_measure_once_records_time():
    sample = measure_once([PY, "-c", "pass"])
    assert sample.wall_s > 0
    assert sample.cpu_s is not None and sample.cpu_s >= 0
    assert sample.peak_rss_mb is not None and sample.peak_rss_mb > 0


def test_peak_memory_sees_allocation():
    small = measure_once([PY, "-c", "pass"]).peak_rss_mb
    big = measure_once(
        [PY, "-c", "b = bytearray(80 * 1024 * 1024); b[::4096] = b'1' * len(b[::4096])"]
    ).peak_rss_mb
    assert big - small > 60


def test_small_command_is_not_reported_as_big():
    # Regression test: on Linux, the peak memory of the process that starts a
    # command carries over to the command. The test process is over 100 MB, so
    # without the helper an empty Python program measured over 100 MB there.
    assert measure_once([PY, "-c", "pass"]).peak_rss_mb < 40


def test_cpu_of_child_processes_is_counted():
    # The command starts a second Python process that does the real work, like
    # a launcher does. Its CPU time must be counted too.
    burn = "s = 0\nfor i in range(8_000_000): s += i"
    launcher = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {burn!r}])"
    direct = measure_once([PY, "-c", burn]).cpu_s
    via_child = measure_once([PY, "-c", launcher]).cpu_s
    assert via_child > 0.8 * direct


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


def test_busy_warning():
    assert busy_warning(None, 8) is None  # load unknown (Windows)
    assert busy_warning(3.0, 8) is None  # quiet
    assert busy_warning(7.0, 8) is not None  # 6 other processes on 8 CPUs
    assert busy_warning(6.0, 8, own=0) is not None
    assert busy_warning(6.0, 8, own=1) is None  # 5 others: 5 < 0.7 * 8
