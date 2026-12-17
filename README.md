# PerfGate

**Catch real performance regressions, not noise.**

PerfGate runs a program many times, measures each run (wall time, CPU time and
peak memory), and uses statistics to decide whether a change really made it
slower or bigger, really made it faster or smaller, or made no difference you
can trust. It can fail a CI build when a real regression appears.

It is small on purpose: under 750 lines of Python with **no runtime
dependencies**, and every statistical step is written out so it can be read
and checked.

[![CI](https://github.com/IamSaketKukatkar/perfgate/actions/workflows/ci.yml/badge.svg)](https://github.com/IamSaketKukatkar/perfgate/actions/workflows/ci.yml)

## The problem

Run the same program twice and you get two different times. Background
processes, CPU frequency changes, caches and heat all move the result. So when
a change makes a benchmark 3% slower, the honest question is: *is that the
change, or is that noise?*

Comparing one run before and one run after cannot answer it. PerfGate answers
it the way a careful engineer would:

1. **Measure many runs on both sides, taking turns** (A, B, A, B, ...), so
   slow drift such as the machine warming up affects both sides equally.
2. **Throw away warm-up runs**, which are often slower while files are read
   into the cache for the first time.
3. **Compare medians**, which one unusually slow run barely moves.
4. **Put a 95% confidence interval on the change** with a bootstrap.
5. **Test whether the difference is real** with a Mann-Whitney U test, which
   does not assume timings follow a bell curve (they usually have a long tail
   of slow runs).
6. **Only call it a regression when it is both real and big enough to
   matter**: p < 0.05 *and* the whole confidence interval is above the
   threshold (5% by default).

## Real use: making Retrace start 4x faster

[Retrace](https://github.com/IamSaketKukatkar/retrace) is another project of
mine, a RAG debugging tool. A quick check of how long each of my tools takes
just to print its help text showed Retrace as the outlier: well over half a
second, while the others took between 0.03 and 0.26 s.

**Finding the cause.** `python -X importtime -m retrace --help` lists how long
every import takes. About 0.47 s of the 0.62 s import time was
`retrace.retrieval.embeddings` importing scikit-learn, even though `--help`,
`list` and `show` never use it.

**The fix.** Import scikit-learn inside the class that uses it instead of at
the top of the file
([the commit](https://github.com/IamSaketKukatkar/retrace/commit/a239788)).
Retrace's 58 tests still pass and its demo gives exactly the same accuracy
(57.8% and 77.8%), so behaviour did not change.

**Proving it.** PerfGate measured 30 runs before the change and 30 after
(3 warm-up runs each, MacBook with Apple M5, macOS 26.6, Python 3.12,
17 Dec 2026):

```bash
perfgate run -n 30 -w 3 -o case-study/help_before.json -- python -m retrace --help
# ...apply the fix...
perfgate run -n 30 -w 3 -o case-study/help_after.json  -- python -m retrace --help
perfgate compare case-study/help_before.json case-study/help_after.json --html report.html
```

```
Time went down 76% (658 ms to 156 ms). This is real, not noise.
CPU time went down 76% (654 ms to 155 ms). This is real, not noise.
Memory went down 63% (132.3 MB to 49.6 MB). This is real, not noise.
```

`retrace list` improved the same way: 663 ms to 158 ms, and 132.2 MB to
50.7 MB. The raw runs are in [`case-study/`](case-study/), so anyone can
re-run the comparison.

The HTML report (`--html`) shows every run as a dot, so you can see the
difference and the noise yourself:

![PerfGate report for the Retrace start-up fix](docs/case-study.png)

## A controlled example

A real run on a MacBook (Apple M5, macOS 26.6, Python 3.12), recorded on
17 Dec 2026. The "new" side does 20% more work in its main loop and also holds
50 MB of extra memory:

```
$ perfgate ab -n 20 \
    --base ".venv/bin/python examples/workload.py" \
    --new  ".venv/bin/python examples/workload.py --slowdown 20 --extra-mb 50"

Metric            Base median  New median  Change   95% CI              p-value   Verdict
----------------  -----------  ----------  -------  ------------------  --------  ----------
Wall time (s)     0.2037       0.2344      +15.1%   [+12.5%, +17.0%]    7.95e-07  regression
CPU time (s)      0.2021       0.2322      +14.9%   [+12.3%, +16.7%]    7.95e-07  regression
Peak memory (MB)  25.6         75.7        +195.6%  [+194.9%, +197.7%]  6.49e-08  regression

Regression found.            (exit code 1)
```

Notice that 20% more work in the loop made the whole program about 15% slower,
not 20%. Python's start-up time is part of every run and did not change, so it
dilutes the difference. Measuring the whole program, not just the part you
changed, is what users actually feel.

## Does it work? Measured on this machine

[`scripts/experiment.py`](scripts/experiment.py) checks PerfGate against
itself. Full output: [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) and
[`docs/experiments.json`](docs/experiments.json). Settings: 15 runs per side,
2 warm-up rounds, wall time, 5% threshold, alpha 0.05. Same MacBook as above.

**False alarms.** The same program on both sides, 20 times:

| Verdict | Count |
|---|---|
| regression (a false alarm) | 0 of 20 |
| no meaningful change | 18 of 20 |
| inconclusive | 2 of 20 |

**Sensitivity.** A known amount of extra work added to the loop, 5 trials each:

| Extra work added | Reported as regression | Median measured change |
|---|---|---|
| +2% | 0 of 5 | +1.7% |
| +5% | 0 of 5 | +3.6% |
| +10% | 1 of 5 | +7.2% |
| +20% | 5 of 5 | +13.6% |

How to read this:

* No false alarms in 20 tries, which is what a CI gate needs: a gate that
  cries wolf gets switched off.
* Changes smaller than the 5% threshold are, by design, not reported. Most
  "+10% work" trials measured about 7% overall, so their confidence interval
  overlapped 5% and the verdict was *inconclusive* rather than a guess. More
  runs narrow the interval; that is what "inconclusive" is asking for.
* These numbers are for one quiet laptop and one workload. Shared CI machines
  are noisier, which is why the CI demo job reports but does not fail.

## How it works

```
perfgate/
  html.py      the visual report: plain-English verdicts and a dot per run
  measure.py   run a command, measure one run, take turns between commands
  stats.py     median, percent change, bootstrap interval, Mann-Whitney U
  compare.py   the decision rule: regression / improvement / no change / inconclusive
  results.py   save and load runs as JSON, with the machine they ran on
  report.py    terminal table and Markdown table
  cli.py       the perfgate command
```

* **Measuring one run.** `subprocess.Popen` starts the program and
  `os.wait4` waits for it. `wait4` returns the resource usage of exactly that
  child process: user + system CPU time and peak resident memory
  (`ru_maxrss`, which is bytes on macOS and kilobytes on Linux). Wall time
  comes from `time.perf_counter`. Windows has no `wait4`, so there PerfGate
  records wall time only.
* **Statistics.** Implemented with the standard library and checked against
  SciPy in the tests (25 random datasets, plus ties).
* **Decision rule.** In [`compare.py`](perfgate/compare.py), 10 lines.

A line-by-line guide is in [`docs/WALKTHROUGH.md`](docs/WALKTHROUGH.md).

## Install and run

Requires Python 3.11 or newer. macOS, Linux and Windows.

```bash
git clone https://github.com/IamSaketKukatkar/perfgate.git
cd perfgate
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
```

### Commands

```bash
# Measure two commands, taking turns, and compare them
perfgate ab -n 20 --base "python old.py" --new "python new.py"

# Save a baseline once, compare later builds against it
perfgate run -n 20 -o base.json -- python app.py
perfgate run -n 20 -o new.json  -- python app.py
perfgate compare base.json new.json

# Options for compare and ab
--threshold 5     smallest change in percent that counts
--alpha 0.05      significance level
--html report.html  write a visual report (plain English plus a chart)
--title "..."       heading for the reports
--markdown f.md   also write the table as Markdown
--summary         add the table to the GitHub Actions run summary
--no-fail         exit 0 even if a regression is found
```

Exit codes: `0` no regression, `1` regression found, `2` error (for example the
measured command failed).

`compare` warns when two result files were recorded on different machines,
because then the difference may come from the machine and not the code.

## CI

[`ci.yml`](.github/workflows/ci.yml) runs lint and the 65 tests on Ubuntu,
macOS and Windows with Python 3.11, 3.12 and 3.13. A second job measures the
demo workload against a +20% version on each operating system and writes the
result table to the run's summary page, so real Windows and Linux measurements
are visible there.

## Limitations

* It measures whole processes. It does not show *where* time is spent inside a
  program; use a profiler for that once PerfGate says something changed.
* Peak memory and CPU time are not recorded on Windows.
* The Mann-Whitney p-value uses the normal approximation, which is accurate
  for about 10 or more runs per side. With fewer runs, use more runs.
* Results from different machines should not be compared; PerfGate stores the
  machine description with every result file and warns on a mismatch.
* The experiment above covers one workload on one machine.

## License

MIT
