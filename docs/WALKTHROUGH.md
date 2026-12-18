# Walkthrough

How PerfGate works, file by file, in the order a run flows through it.

## 1. `measure.py`: measuring one run

```python
start = time.perf_counter()
proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
_, status, usage = os.wait4(proc.pid, 0)
wall = time.perf_counter() - start
```

* `time.perf_counter()` is a high-resolution clock meant for measuring
  intervals. Unlike `time.time()`, it never jumps if the system clock is
  changed.
* `subprocess.Popen` starts the program. Output goes to `DEVNULL` because
  printing to a terminal takes time and would become part of the measurement.
* `os.wait4(pid, 0)` waits for that one child to finish and returns its
  resource usage (`usage`). This is the key detail: it is the usage of the
  process we started (plus any processes it started and waited for), not of
  PerfGate itself or of anything else running on the machine.
  * `usage.ru_utime + usage.ru_stime` is CPU time: time spent running our code
    (user) plus time the kernel spent working for it (system).
  * `usage.ru_maxrss` is peak resident set size: the most physical memory the
    process held at once. macOS reports it in bytes, Linux in kilobytes, so
    `_maxrss_to_mb` converts by platform.
* `proc.returncode = os.waitstatus_to_exitcode(status)` tells the `Popen`
  object the child is already collected, so it does not try to wait again.
* Windows has no `wait4`, so `measure_once` calls `measure_windows` from
  `windows.py` instead (next section).

**Wall time vs CPU time.** Wall time is what a user waits. CPU time is work
done. If a program waits on disk or the network, wall time grows but CPU time
does not; if it uses several cores, CPU time can exceed wall time. Looking at
both helps tell "doing more work" apart from "waiting more".

### `_linux_helper.py`: why Linux needs a helper

The first CI run on Linux failed: an empty Python program measured about
118 MB, exactly the size of the pytest process. On Linux, when a process
starts a new program, the kernel keeps the old peak memory value
(`ru_maxrss`), so the command can never look smaller than its parent.

The fix: PerfGate runs `python -I -S _linux_helper.py <command>`. The helper
imports only `os`, `sys` and `time`, so it is small. It `fork`s, the child
`exec`s the command, and the helper uses `wait4` and prints one line: wall
time, CPU time, peak memory, exit code. The helper times the command itself,
so the helper's own start-up is not counted. `-I` (isolated mode) and `-S`
(no site packages) keep it as small as possible. A test checks that an empty
Python program measures under 40 MB.

### `windows.py`: measuring on Windows with a Job Object

The obvious Windows call, `GetProcessTimes`, reports one process only. That
is often the wrong process: on Windows, `python.exe` in a virtual environment
and console scripts such as `retrace.exe` are small launchers that start the
real interpreter as a second process. Measuring only the launcher would show
almost no CPU time and almost no memory.

A **Job Object** is a Windows kernel object that groups a process with every
process it starts, and Windows keeps totals for the whole group. The steps:

1. `CreateJobObjectW` makes an empty job.
2. `Popen(..., creationflags=CREATE_SUSPENDED)` creates the process but does
   not let it run yet. Without this, the command could start a child before
   it is in the job, and that child would be missed.
3. `AssignProcessToJobObject` puts the process in the job. Every process it
   starts from now on joins the job automatically.
4. `NtResumeProcess` lets it run. (Popen closes its handle to the main thread,
   so the usual `ResumeThread` cannot be used.)
5. After `proc.wait()`, `QueryInformationJobObject` reads:
   * `JobObjectBasicAccountingInformation`: `TotalUserTime` and
     `TotalKernelTime` for all processes in the job, in 100-nanosecond ticks,
     so CPU seconds = (user + kernel) / 10,000,000.
   * `JobObjectExtendedLimitInformation`: `PeakProcessMemoryUsed`, the peak
     committed memory of the largest process in the job.

The Windows API is called through `ctypes`, Python's built-in way to call C
functions in a DLL, so there is still no third-party dependency. The
`ctypes.Structure` classes copy the C struct layouts from the Windows headers
field by field. Peak committed memory is close to, but not the same as, peak
resident memory on macOS and Linux, so Windows results should be compared only
with other Windows results.

### Is the machine busy?

`load_average()` returns the 1-minute load average (`os.getloadavg()`), the
average number of processes that wanted a CPU. Before and after measuring,
`busy_warning` prints a warning if other programs used more than 70% of the
CPUs, because they may have slowed some runs. PerfGate's own process counts
as about 1 after measuring, so it is subtracted. Windows has no load average,
so there no warning is given.

### `run_interleaved`

Runs the commands in turns (A, B, A, B, ...) for `warmup + runs` rounds and
keeps only the rounds after the warm-up. Taking turns means anything that
drifts over time, such as the laptop warming up and slowing its CPU, affects
both sides about equally instead of only the side that ran second.

## 2. `stats.py`: the statistics

**`median`.** Sort and take the middle. A single 3x slower run (a background
update, for example) would drag the mean up but barely moves the median.

**`percent_change`.** `(median(new) - median(base)) / median(base) * 100`.
Positive means bigger, and for time and memory bigger is worse.

**`bootstrap_ci`.** We have one set of runs per side, but want to know how much
the percent change could vary by chance. The bootstrap treats each set as if it
were the whole population: draw a new set of the same size *with replacement*,
recompute the percent change, repeat 5,000 times, sort the results, and take
the values at 2.5% and 97.5%. That range is the 95% confidence interval. The
random generator has a fixed seed so results repeat exactly.

**`mann_whitney_u`.** Answers: *if both sides came from the same distribution,
how surprising is it to see this much separation?*

1. Put both samples together and rank them, smallest = 1. Ties share the
   average of their ranks (`_ranks`).
2. `U = (sum of A's ranks) - n1(n1 + 1)/2`. U counts, over every pair of one
   A value and one B value, how often A's is the larger one.
3. With no real difference, U should be near half of all pairs, `n1*n2/2`.
   Its variance is `n1*n2/12 * ((n + 1) - tie correction)`.
4. For about 10 or more runs per side, U is close to normally distributed, so
   `z = (|U - n1*n2/2| - 0.5) / sqrt(variance)`. The `0.5` is a continuity
   correction, because U moves in whole steps but the normal curve is smooth.
5. The two-sided p-value is `erfc(z / sqrt(2))`, the chance of a value at
   least this far from the middle in either direction.

Why not a t-test? A t-test assumes roughly bell-shaped data. Timings usually
have a long tail of slow runs. Mann-Whitney only uses the order of values, so
a few extreme runs cannot dominate it.

The tests compare `_ranks` and `mann_whitney_u` with SciPy on 25 random
datasets and on data with ties.

**`holm`.** PerfGate tests three metrics at once. If each test has a 5%
chance of a false alarm, three tests together have up to about a 14% chance
(1 - 0.95^3). Holm's method fixes that:

1. Sort the p-values from smallest to largest.
2. Multiply the smallest by 3, the next by 2, the last by 1 (in general, by
   the number of tests not yet handled). Cap each at 1.
3. Never let an adjusted value be smaller than the one before it.

Example: `[0.01, 0.04, 0.03]` becomes `[0.03, 0.06, 0.06]`. It is less strict
than multiplying everything by 3 (Bonferroni) but gives the same protection.

## 3. `compare.py`: the decision rule

```python
significant = p_value < alpha
if significant and ci_low > threshold_pct:
    return Verdict.REGRESSION
if significant and ci_high < -threshold_pct:
    return Verdict.IMPROVEMENT
if -threshold_pct <= ci_low and ci_high <= threshold_pct:
    return Verdict.NO_CHANGE
return Verdict.INCONCLUSIVE
```

* **Regression** needs both: statistically real (p < alpha) and big enough to
  matter (even the low end of the interval is above the threshold).
* **Improvement** is the mirror image.
* **No meaningful change**: the whole interval sits inside plus or minus the
  threshold, so whatever the change is, it is small. A real but tiny change
  (for example +2% with p = 0.001) lands here, on purpose.
* **Inconclusive**: anything else, typically an interval that crosses the
  threshold. The honest answer is "run more", not a guess.

`compare_metric` skips a metric if it was not recorded (for example in an old
result file) by returning `None`. `compare_all` compares every metric, then
replaces each p-value with its Holm-adjusted value and decides again.

## 4. `results.py`: saving runs

Saves the command, warm-up count, every sample, a timestamp and
`machine_info()` (platform, CPU count, Python version) to JSON. The file has a
`format_version` so an old or unknown file is refused rather than misread.
`compare` warns if the two files came from different machines.

## 5. `report.py` and `cli.py`

`report.py` builds the same rows as a padded terminal table or a Markdown
table. `cli.py` uses `argparse` with three subcommands (`run`, `compare`,
`ab`).

* Exit codes are the contract with CI: `0` fine, `1` regression, `2` error.
* `--summary` appends the Markdown table to the file named by the
  `GITHUB_STEP_SUMMARY` environment variable, which GitHub Actions shows on
  the run page.
* `measure_ab` handles `--max-runs`: after the first batch, if any metric is
  inconclusive, it measures another batch of the same size (no warm-up, the
  commands are already warm) and decides again, until every metric is clear or
  `--max-runs` is reached. Looking at the data several times like this can
  raise the false-alarm rate a little, so `scripts/experiment.py` measures it.
* `_split` turns a quoted command string into arguments. On Windows it splits
  without POSIX escaping, because backslashes in paths are not escapes there,
  and strips the surrounding quotes itself.

## 6. Checking the tool itself: `scripts/experiment.py`

A gate is only useful if it rarely raises false alarms and still catches real
problems. The script measures both on the current machine:

* **False alarms:** the same command on both sides, many times. Any
  "regression" here is wrong.
* **Sensitivity:** add 2%, 5%, 10% and 20% extra work and count detections.
* **Measuring more when unsure:** the false-alarm check again, with
  `--max-runs`, counting false alarms on any of the three metrics.

It also shows that noise changes between sessions on the same laptop: the
share of inconclusive same-program comparisons was 2 of 20 in one run and 9 of
20 in another. That is the reason `--max-runs` exists.
