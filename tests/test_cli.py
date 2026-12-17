import json
import sys

from perfgate import results
from perfgate.cli import EXIT_ERROR, EXIT_OK, EXIT_REGRESSION, main
from perfgate.measure import Sample


def _write(path, walls):
    results.save(path, ["demo"], [Sample(w, None, None) for w in walls], warmup=0)


def test_run_saves_json(tmp_path):
    out = tmp_path / "r.json"
    code = main(["run", "-n", "3", "-w", "0", "-o", str(out), "--", sys.executable, "-c", "pass"])
    assert code == EXIT_OK
    data = json.loads(out.read_text())
    assert len(data["samples"]) == 3
    assert data["command"][0] == sys.executable


def test_run_without_command(tmp_path, capsys):
    assert main(["run", "-o", str(tmp_path / "r.json")]) == EXIT_ERROR


def test_compare_detects_regression(tmp_path, capsys):
    base, new = tmp_path / "b.json", tmp_path / "n.json"
    _write(base, [1.0 + i * 0.001 for i in range(20)])
    _write(new, [1.3 + i * 0.001 for i in range(20)])
    md = tmp_path / "out.md"
    assert main(["compare", str(base), str(new), "--markdown", str(md)]) == EXIT_REGRESSION
    assert "regression" in capsys.readouterr().out
    assert md.read_text().startswith("### ")


def test_compare_no_fail_flag(tmp_path):
    base, new = tmp_path / "b.json", tmp_path / "n.json"
    _write(base, [1.0 + i * 0.001 for i in range(20)])
    _write(new, [1.3 + i * 0.001 for i in range(20)])
    assert main(["compare", str(base), str(new), "--no-fail"]) == EXIT_OK


def test_compare_writes_github_summary(tmp_path, monkeypatch):
    base, new = tmp_path / "b.json", tmp_path / "n.json"
    _write(base, [1.0 + i * 0.001 for i in range(20)])
    _write(new, [1.0 + i * 0.001 for i in range(20)])
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main(["compare", str(base), str(new), "--summary"]) == EXIT_OK
    assert "no meaningful change" in summary.read_text()


def test_compare_missing_file(tmp_path):
    assert main(["compare", str(tmp_path / "x.json"), str(tmp_path / "y.json")]) == EXIT_ERROR


def test_compare_bad_format(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"format_version": 99, "samples": []}))
    assert main(["compare", str(bad), str(bad)]) == EXIT_ERROR


def test_ab_finds_real_slowdown(tmp_path):
    fast = f'"{sys.executable}" -c "pass"'
    slow = f'"{sys.executable}" -c "import time; time.sleep(0.05)"'
    assert main(["ab", "-n", "8", "-w", "1", "--base", fast, "--new", slow]) == EXIT_REGRESSION


def test_ab_failing_command(tmp_path):
    ok = f'"{sys.executable}" -c "pass"'
    bad = f'"{sys.executable}" -c "raise SystemExit(1)"'
    assert main(["ab", "-n", "2", "-w", "0", "--base", ok, "--new", bad]) == EXIT_ERROR


def test_compare_writes_html_report(tmp_path, capsys):
    base, new = tmp_path / "b.json", tmp_path / "n.json"
    _write(base, [1.0 + i * 0.001 for i in range(20)])
    _write(new, [0.5 + i * 0.001 for i in range(20)])
    page = tmp_path / "report.html"
    code = main(["compare", str(base), str(new), "--html", str(page), "--title", "My change"])
    assert code == EXIT_OK
    out = capsys.readouterr().out
    assert "Time went down 50%" in out
    text = page.read_text()
    assert "<h1>My change</h1>" in text
    assert text.count("<circle") == 40  # one dot per run, before and after


def test_ab_max_runs_measures_more_when_unsure(tmp_path, capsys):
    # With a threshold of 0%, wall time of the same command can never be
    # "no meaningful change", so PerfGate keeps measuring up to --max-runs.
    cmd = f'"{sys.executable}" -c pass'
    md = tmp_path / "out.md"
    args = ["ab", "-n", "3", "-w", "0", "--max-runs", "6", "--threshold", "0"]
    args += ["--base", cmd, "--new", cmd, "--no-fail", "--markdown", str(md)]
    assert main(args) == EXIT_OK
    assert "Not sure yet after 3 runs; measuring 3 more" in capsys.readouterr().err


def test_ab_max_runs_below_runs_is_an_error(capsys):
    cmd = f'"{sys.executable}" -c pass'
    args = ["ab", "-n", "5", "--max-runs", "3", "--base", cmd, "--new", cmd]
    assert main(args) == EXIT_ERROR
