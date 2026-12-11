"""Performance gate: compare a load-test run to a latency/error budget and to the
last accepted baseline. Exit non-zero on a breach so CI blocks the merge."""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from .stats import (
    EndpointStats, histogram_delta, histogram_quantile, parse_histogram, parse_k6_summary, parse_locust_csv,
)


@dataclass
class Check:
    endpoint: str
    metric: str
    value: float
    limit: str
    passed: bool


def check_budget(stats: dict[str, EndpointStats], budget: dict) -> list[Check]:
    checks: list[Check] = []
    for endpoint, rules in budget.get("endpoints", {}).items():
        s = stats.get(endpoint)
        if s is None:
            checks.append(Check(endpoint, "present", 0, "endpoint must appear in results", False))
            continue
        if s.requests < rules.get("min_requests", 1):
            checks.append(Check(endpoint, "requests", s.requests, f">= {rules.get('min_requests', 1)}", False))
        for metric in ("p50_ms", "p95_ms", "p99_ms"):
            if metric in rules:
                v = getattr(s, metric)
                checks.append(Check(endpoint, metric, v, f"<= {rules[metric]}", not math.isnan(v) and v <= rules[metric]))
        if "max_error_rate" in rules:
            checks.append(Check(endpoint, "error_rate", round(s.error_rate, 5),
                                f"<= {rules['max_error_rate']}", s.error_rate <= rules["max_error_rate"]))
        if "min_rps" in rules:
            checks.append(Check(endpoint, "rps", round(s.rps, 2), f">= {rules['min_rps']}", s.rps >= rules["min_rps"]))
    return checks


def check_regression(stats: dict[str, EndpointStats], baseline: dict, max_increase_pct: float) -> list[Check]:
    checks = []
    for endpoint, prev in baseline.get("endpoints", {}).items():
        cur = stats.get(endpoint)
        if cur is None:
            continue
        for metric in ("p95_ms", "p99_ms"):
            limit = prev[metric] * (1 + max_increase_pct / 100)
            v = getattr(cur, metric)
            checks.append(Check(endpoint, f"{metric} vs baseline", v,
                                f"<= {limit:.0f} (baseline {prev[metric]:.0f} +{max_increase_pct}%)", v <= limit))
    return checks


def check_server_side(before: str, after: str, histogram: str, client_p95_ms: float, max_gap_ms: float) -> list[Check]:
    """Cross-check client latency against the service's own Prometheus histogram.
    A big gap means time is lost outside the handler (queueing, proxy, load generator saturation)."""
    delta = histogram_delta(parse_histogram(before, histogram), parse_histogram(after, histogram))
    server_p95_ms = histogram_quantile(0.95, delta) * 1000
    gap = client_p95_ms - server_p95_ms
    return [
        Check("server", "p95_ms (prometheus)", round(server_p95_ms, 1), "reported", True),
        Check("server", "client-server p95 gap ms", round(gap, 1), f"<= {max_gap_ms}", gap <= max_gap_ms),
    ]


def render(checks: list[Check], stats: dict[str, EndpointStats], title: str) -> str:
    ok = all(c.passed for c in checks)
    lines = [f"## {title}: {'PASSED' if ok else 'FAILED'}", "",
             "| Endpoint | Requests | Errors | RPS | p50 ms | p95 ms | p99 ms | max ms |",
             "|---|---|---|---|---|---|---|---|"]
    for s in stats.values():
        lines.append(f"| {s.name} | {s.requests} | {s.error_rate:.2%} | {s.rps:.1f} | {s.p50_ms:.0f} | "
                     f"{s.p95_ms:.0f} | {s.p99_ms:.0f} | {s.max_ms:.0f} |")
    lines += ["", "| Endpoint | Check | Value | Limit | Status |", "|---|---|---|---|---|"]
    for c in checks:
        lines.append(f"| {c.endpoint} | {c.metric} | {c.value} | {c.limit} | {'pass' if c.passed else 'FAIL'} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="perfgate")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--locust-csv", help="Locust <prefix>_stats.csv")
    src.add_argument("--k6-summary", help="k6 --summary-export JSON")
    p.add_argument("--budget", default="perf_budget.yaml")
    p.add_argument("--baseline", help="baseline JSON written by --write-baseline")
    p.add_argument("--metrics-before")
    p.add_argument("--metrics-after")
    p.add_argument("--summary", help="append markdown here (e.g. $GITHUB_STEP_SUMMARY)")
    p.add_argument("--write-baseline", help="write this run as the new baseline and exit")
    a = p.parse_args(argv)

    budget_all = yaml.safe_load(Path(a.budget).read_text())
    tool = "locust" if a.locust_csv else "k6"
    stats = parse_locust_csv(a.locust_csv) if a.locust_csv else parse_k6_summary(a.k6_summary)

    if a.write_baseline:
        Path(a.write_baseline).write_text(json.dumps(
            {"tool": tool, "endpoints": {k: v.to_dict() for k, v in stats.items()}}, indent=2) + "\n")
        print(f"baseline written to {a.write_baseline}")
        return 0

    budget = budget_all[tool]
    checks = check_budget(stats, budget)
    if a.baseline and Path(a.baseline).exists():
        checks += check_regression(stats, json.loads(Path(a.baseline).read_text()),
                                   budget_all["regression"]["max_p95_increase_pct"])
    if a.metrics_before and a.metrics_after and "TOTAL" in stats:
        checks += check_server_side(Path(a.metrics_before).read_text(), Path(a.metrics_after).read_text(),
                                    budget_all["server"]["histogram"], stats["TOTAL"].p95_ms,
                                    budget_all["server"]["max_client_server_gap_ms"])

    md = render(checks, stats, f"Performance gate ({tool})")
    print(md)
    if a.summary:
        with open(a.summary, "a") as fh:
            fh.write(md)
    return 0 if all(c.passed for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
