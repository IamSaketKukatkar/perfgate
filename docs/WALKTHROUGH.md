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
  resource usage (`usage`). This is the key detail: it is the usage of exactly
  the process we started, not of all children or of PerfGate itself.
  * `usage.ru_utime + usage.ru_stime` is CPU time: time spent running our code
    (user) plus time the kernel spent working for it (system).
  * `usage.ru_maxrss` is peak resident set size: the most physical memory the
    process held at once. macOS reports it in bytes, Linux in kilobytes, so
    `_maxrss_to_mb` converts by platform.
* `proc.returncode = os.waitstatus_to_exitcode(status)` tells the `Popen`
  object the child is already collected, so it does not try to wait again.
* Windows has no `wait4`, so there we fall back to `proc.wait()` and record
  wall time only.

**Wall time vs CPU time.** Wall time is what a user waits. CPU time is work
done. If a program waits on disk or the network, wall time grows but CPU time
does not; if it uses several cores, CPU time can exceed wall time. Looking at
both helps tell "doing more work" apart from "waiting more".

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

`compare_metric` skips a metric if it was not recorded (CPU and memory on
Windows) by returning `None`.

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
* `_split` turns a quoted command string into arguments. On Windows it splits
  without POSIX escaping, because backslashes in paths are not escapes there,
  and strips the surrounding quotes itself.

## 6. Checking the tool itself: `scripts/experiment.py`

A gate is only useful if it rarely raises false alarms and still catches real
problems. The script measures both on the current machine:

* **False alarms:** the same command on both sides, many times. Any
  "regression" here is wrong.
* **Sensitivity:** add 2%, 5%, 10% and 20% extra work and count detections.

It also shows a real effect worth knowing: extra work in a loop is diluted by
fixed costs such as interpreter start-up, so "+10% work" measured about +7%
overall.
