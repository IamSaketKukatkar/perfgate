"""Measure a command on Windows with a Job Object.

Windows has no ``wait4``. ``GetProcessTimes`` would give the CPU time of one
process only, and that is often the wrong process: on Windows, ``python.exe``
inside a virtual environment and console scripts such as ``retrace.exe`` are
small launchers that start the real interpreter as a second process.

A Job Object groups a process with every process it starts, and Windows keeps
totals for the whole group. So we:

1. create the command's process suspended (it exists but runs no code yet),
2. put it into a new Job Object,
3. let it run, and wait for it,
4. read the job's total CPU time and its peak memory.

Starting it suspended matters: otherwise the command could start a child
process before it is in the job, and that child would not be counted.

Peak memory here is the peak *committed* memory of the largest process in the
job. That is what Windows tracks for a job. It is close to, but not the same
as, the peak resident memory measured on macOS and Linux, so compare Windows
results only with other Windows results.
"""

from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes

CREATE_SUSPENDED = 0x00000004
JOB_BASIC_ACCOUNTING = 1  # JobObjectBasicAccountingInformation
JOB_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation
TICKS_PER_SECOND = 10_000_000  # Windows counts time in 100-nanosecond ticks


class _BasicAccounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _api():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    # NtResumeProcess resumes every thread of a process. Popen closes the
    # handle to the main thread, so ResumeThread cannot be used here.
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    ntdll.NtResumeProcess.restype = ctypes.c_long
    return kernel32, ntdll


def _query(kernel32, job, info_class: int, struct: ctypes.Structure) -> None:
    ok = kernel32.QueryInformationJobObject(
        job, info_class, ctypes.byref(struct), ctypes.sizeof(struct), None
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def measure_windows(cmd: list[str]) -> tuple[float, float, float, int]:
    """Run ``cmd`` once. Returns ``(cpu_s, peak_mb, wall_s, exit_code)``."""
    kernel32, ntdll = _api()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        start = time.perf_counter()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_SUSPENDED,
        )
        handle = int(proc._handle)  # the process handle Popen keeps open
        if not kernel32.AssignProcessToJobObject(job, handle):
            error = ctypes.WinError(ctypes.get_last_error())
            proc.kill()
            proc.wait()
            raise error
        if ntdll.NtResumeProcess(handle) != 0:
            proc.kill()
            proc.wait()
            raise OSError("could not resume the measured process")
        code = proc.wait()
        wall = time.perf_counter() - start

        accounting = _BasicAccounting()
        _query(kernel32, job, JOB_BASIC_ACCOUNTING, accounting)
        limits = _ExtendedLimits()
        _query(kernel32, job, JOB_EXTENDED_LIMITS, limits)
    finally:
        kernel32.CloseHandle(job)

    cpu = (accounting.TotalUserTime + accounting.TotalKernelTime) / TICKS_PER_SECOND
    peak = limits.PeakProcessMemoryUsed / (1024 * 1024)
    return cpu, peak, wall, code
