"""Run a command and measure it.

One run gives one ``Sample``: how long it took on the wall clock, how much CPU
time it used, and the most memory it held at once (peak resident set size).
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# The metrics PerfGate knows about. For all of them, lower is better.
METRICS = {
    "wall_s": "Wall time (s)",
    "cpu_s": "CPU time (s)",
    "peak_rss_mb": "Peak memory (MB)",
}


class CommandFailed(RuntimeError):
    """The measured command exited with a non-zero code."""


@dataclass
class Sample:
    """The measurements from one run of the command."""

    wall_s: float
    cpu_s: float | None
    peak_rss_mb: float | None


def _maxrss_to_mb(maxrss: int) -> float:
    # ru_maxrss is in bytes on macOS but in kilobytes on Linux.
    if sys.platform == "darwin":
        return maxrss / (1024 * 1024)
    return maxrss / 1024


_HELPER = Path(__file__).with_name("_linux_helper.py")


def _measure_linux(cmd: list[str]) -> tuple[float, float, float, int]:
    """Measure through ``_linux_helper.py``; see that file for why.

    ``-I`` (isolated) and ``-S`` (no site packages) keep the helper small.
    The helper times the command itself, so its own start-up is not counted.
    """
    out = subprocess.run(
        [sys.executable, "-I", "-S", str(_HELPER), *cmd],
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    ).stdout.split()
    wall, cpu, maxrss_kb, code = float(out[0]), float(out[1]), int(out[2]), int(out[3])
    return wall, cpu, _maxrss_to_mb(maxrss_kb), code


def measure_once(cmd: list[str]) -> Sample:
    """Run ``cmd`` once and return its measurements.

    On macOS and Linux, ``os.wait4`` returns the resource usage of the child
    process we started, including any processes it started and waited for.
    On Linux the command is started through a small helper process, so that
    PerfGate's own memory does not leak into the result.
    Windows has no ``wait4``, so there we use a Windows Job Object instead
    (see ``windows.py``), which also counts every process the command starts.
    """
    if sys.platform == "win32":
        from .windows import measure_windows

        cpu, peak, wall, code = measure_windows(cmd)
    elif sys.platform.startswith("linux"):
        wall, cpu, peak, code = _measure_linux(cmd)
    else:
        start = time.perf_counter()
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, status, usage = os.wait4(proc.pid, 0)
        wall = time.perf_counter() - start
        # Tell Popen the child is already collected, so it does not wait again.
        proc.returncode = code = os.waitstatus_to_exitcode(status)
        cpu = usage.ru_utime + usage.ru_stime
        peak = _maxrss_to_mb(usage.ru_maxrss)

    if code != 0:
        raise CommandFailed(
            f"command exited with code {code}: {' '.join(cmd)}\n"
            "Run it directly to see its error output."
        )
    return Sample(wall_s=wall, cpu_s=cpu, peak_rss_mb=peak)


def machine_info() -> dict[str, str | int | None]:
    """Describe the machine, so results are never compared without context."""
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }


def load_average() -> float | None:
    """The 1-minute load average: how many processes wanted a CPU, on average.

    Not available on Windows, where this returns None.
    """
    if hasattr(os, "getloadavg"):
        return os.getloadavg()[0]
    return None


def busy_warning(load: float | None, cpus: int | None, own: int = 1) -> str | None:
    """Return a warning if other programs were using most of the CPUs.

    ``own`` is the load PerfGate itself adds while measuring, which is not a
    reason to warn. Returns None when the machine looks quiet or when the load
    is unknown.
    """
    if load is None or not cpus:
        return None
    others = load - own
    if others > 0.7 * cpus:
        return (
            f"warning: the machine was busy (load {load:.1f} on {cpus} CPUs). "
            "Other programs may have slowed some runs; close them and run again "
            "for cleaner results."
        )
    return None


ProgressFn = Callable[[int, int], None]


def run_interleaved(
    commands: dict[str, list[str]],
    runs: int,
    warmup: int = 2,
    on_progress: ProgressFn | None = None,
) -> dict[str, list[Sample]]:
    """Measure several commands, taking turns: A, B, A, B, ...

    Taking turns matters. If we ran all of A and then all of B, anything that
    changes over time (the laptop heating up, a backup starting) would hit only
    one side and look like a real difference.

    The first ``warmup`` rounds are run but thrown away: early runs are often
    slower while files are read from disk into the cache for the first time.
    """
    if runs < 2:
        raise ValueError("runs must be at least 2")
    if warmup < 0:
        raise ValueError("warmup cannot be negative")

    samples: dict[str, list[Sample]] = {name: [] for name in commands}
    for round_no in range(warmup + runs):
        for name, cmd in commands.items():
            sample = measure_once(cmd)
            if round_no >= warmup:
                samples[name].append(sample)
        if on_progress:
            on_progress(round_no + 1, warmup + runs)
    return samples
