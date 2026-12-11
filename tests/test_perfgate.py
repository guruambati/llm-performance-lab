import json
import math
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from perfgate.gate import check_budget, check_regression, check_server_side, main, render
from perfgate.stats import (
    EndpointStats, histogram_delta, histogram_quantile, parse_histogram, parse_k6_summary, parse_locust_csv,
)

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parents[1]
BUDGET = yaml.safe_load((ROOT / "perf_budget.yaml").read_text())


def stats(p95=150.0, p99=200.0, failures=0, requests=1000, rps=25.0, name="TOTAL"):
    return {name: EndpointStats(name, requests, failures, rps, 100.0, p95, p99, 300.0)}


def test_parse_locust_csv_real_run():
    s = parse_locust_csv(FIX / "locust_stats.csv")
    assert set(s) == {"GET /v1/samples", "POST /v1/triage [404 expected]",
                      "POST /v1/triage [known]", "POST /v1/triage [unknown]", "TOTAL"}
    total = s["TOTAL"]
    assert total.requests == sum(v.requests for k, v in s.items() if k != "TOTAL")
    assert total.p50_ms <= total.p95_ms <= total.p99_ms <= total.max_ms


def test_parse_locust_csv_handles_na(tmp_path):
    header = ("Type,Name,Request Count,Failure Count,Median Response Time,Average Response Time,"
              "Min Response Time,Max Response Time,Average Content Size,Requests/s,Failures/s,50%,95%,99%\n")
    f = tmp_path / "s.csv"
    f.write_text(header + "GET,/x,0,0,0,0,0,0,0,0,0,N/A,N/A,N/A\n")
    assert math.isnan(parse_locust_csv(f)["GET /x"].p95_ms)


def test_parse_k6_summary():
    s = parse_k6_summary(FIX / "k6_summary.json")["TOTAL"]
    assert (s.requests, s.failures) == (1450, 3)
    assert (s.p50_ms, s.p95_ms, s.p99_ms) == (118.4, 318.7, 602.5)
    assert s.rps == 26.4


def test_k6_without_p99_falls_back_to_max(tmp_path):
    data = json.loads((FIX / "k6_summary.json").read_text())
    del data["metrics"]["http_req_duration"]["p(99)"]
    f = tmp_path / "k.json"
    f.write_text(json.dumps(data))
    assert parse_k6_summary(f)["TOTAL"].p99_ms == 911.0


def test_error_rate():
    assert stats(failures=5, requests=1000)["TOTAL"].error_rate == 0.005
    assert stats(failures=0, requests=0)["TOTAL"].error_rate == 0.0


def test_budget_passes_real_run():
    checks = check_budget(parse_locust_csv(FIX / "locust_stats.csv"), BUDGET["locust"])
    assert [c for c in checks if not c.passed] == []


@pytest.mark.parametrize("kw,metric", [
    ({"p95": 450.0}, "p95_ms"),
    ({"p99": 900.0}, "p99_ms"),
    ({"failures": 20}, "error_rate"),
    ({"rps": 5.0}, "rps"),
])
def test_budget_breaches(kw, metric):
    budget = {"endpoints": {"TOTAL": {"p95_ms": 400, "p99_ms": 700, "max_error_rate": 0.01, "min_rps": 10}}}
    failed = {c.metric for c in check_budget(stats(**kw), budget) if not c.passed}
    assert failed == {metric}


def test_missing_endpoint_fails():
    checks = check_budget(stats(), {"endpoints": {"POST /v1/triage [known]": {"p95_ms": 1}}})
    assert checks[0].metric == "present" and not checks[0].passed


def test_too_few_requests_fails():
    checks = check_budget(stats(requests=10), {"endpoints": {"TOTAL": {"min_requests": 200}}})
    assert not checks[0].passed


def test_nan_latency_fails_budget():
    s = stats(p95=math.nan)
    checks = check_budget(s, {"endpoints": {"TOTAL": {"p95_ms": 400}}})
    assert not checks[0].passed


def test_regression_vs_baseline():
    baseline = {"endpoints": {"TOTAL": {"p95_ms": 100.0, "p99_ms": 150.0}}}
    ok = check_regression(stats(p95=140.0, p99=200.0), baseline, 50)
    assert all(c.passed for c in ok)
    bad = check_regression(stats(p95=160.0, p99=200.0), baseline, 50)
    assert [c.metric for c in bad if not c.passed] == ["p95_ms vs baseline"]


def test_histogram_parse_and_quantile():
    text = "\n".join([
        'lat_bucket{le="0.1"} 50', 'lat_bucket{le="0.2"} 90', 'lat_bucket{le="0.5"} 100',
        'lat_bucket{le="+Inf"} 100', "lat_count 100", 'other_bucket{le="0.1"} 7',
    ])
    b = parse_histogram(text, "lat")
    assert b == [(0.1, 50.0), (0.2, 90.0), (0.5, 100.0), (math.inf, 100.0)]
    assert histogram_quantile(0.5, b) == pytest.approx(0.1)
    # rank 95 sits halfway between 90 (le 0.2) and 100 (le 0.5) -> 0.35s
    assert histogram_quantile(0.95, b) == pytest.approx(0.35)


def test_histogram_quantile_empty():
    assert math.isnan(histogram_quantile(0.95, []))
    assert math.isnan(histogram_quantile(0.95, [(0.1, 0.0), (math.inf, 0.0)]))


def test_histogram_delta_only_counts_test_window():
    before = [(0.1, 10.0), (math.inf, 12.0)]
    after = [(0.1, 30.0), (math.inf, 40.0)]
    assert histogram_delta(before, after) == [(0.1, 20.0), (math.inf, 28.0)]


def test_server_side_matches_client_on_real_run():
    client_p95 = parse_locust_csv(FIX / "locust_stats.csv")["TOTAL"].p95_ms
    checks = check_server_side((FIX / "metrics_before.txt").read_text(), (FIX / "metrics_after.txt").read_text(),
                               "triage_latency_seconds", client_p95, max_gap_ms=150)
    server_p95 = checks[0].value
    assert 0 < server_p95 < 1000
    assert checks[1].passed


def test_large_client_server_gap_fails():
    after = 'h_bucket{le="0.05"} 100\nh_bucket{le="+Inf"} 100'
    checks = check_server_side("", after, "h", client_p95_ms=900, max_gap_ms=150)
    assert not checks[1].passed


def test_render_markdown():
    md = render(check_budget(stats(p95=999.0), {"endpoints": {"TOTAL": {"p95_ms": 400}}}), stats(p95=999.0), "Perf")
    assert md.startswith("## Perf: FAILED")
    assert "| TOTAL | p95_ms | 999.0 | <= 400 | FAIL |" in md


def test_cli_locust_pass_and_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    summary = tmp_path / "s.md"
    rc = main(["--locust-csv", str(FIX / "locust_stats.csv"), "--summary", str(summary),
               "--metrics-before", str(FIX / "metrics_before.txt"),
               "--metrics-after", str(FIX / "metrics_after.txt")])
    assert rc == 0
    assert "PASSED" in summary.read_text()


def test_cli_k6_budget_breach(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    budget = BUDGET | {"k6": {"endpoints": {"TOTAL": {"p95_ms": 100}}}}
    f = tmp_path / "b.yaml"
    f.write_text(yaml.safe_dump(budget))
    assert main(["--k6-summary", str(FIX / "k6_summary.json"), "--budget", str(f)]) == 1


def test_cli_write_baseline_then_compare(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    base = tmp_path / "base.json"
    assert main(["--locust-csv", str(FIX / "locust_stats.csv"), "--write-baseline", str(base)]) == 0
    assert json.loads(base.read_text())["tool"] == "locust"
    assert main(["--locust-csv", str(FIX / "locust_stats.csv"), "--baseline", str(base)]) == 0


def test_locust_workload_mix():
    # Locust monkey-patches the process with gevent on import, so inspect it in a subprocess.
    code = (
        "import json; from loadtests.locustfile import TriageUser, _split;"
        "k,u=_split([f'SMP-{i:03d}' for i in range(1,31)]);"
        "w={t.__name__: t.locust_task_weight for t in TriageUser.tasks};"
        "print(json.dumps({'known':k,'unknown':len(u),'weights':w}))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert data["known"] == [f"SMP-{i:03d}" for i in range(1, 12)]
    assert data["unknown"] == 19
    assert data["weights"] == {"known_sample": 70, "unknown_sample": 25, "bad_request": 5}


def test_spike_shape_stages():
    from loadtests.shapes import STAGES
    users = [u for _, u, _ in STAGES]
    assert users[2] == 3 * users[1]          # spike is 3x steady state
    assert users[-1] == users[1]             # recovers to steady state
    assert [e for e, _, _ in STAGES] == sorted(e for e, _, _ in STAGES)
