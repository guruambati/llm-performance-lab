"""Parse load-test output into one common shape: per-endpoint request counts,
error rate, throughput and latency percentiles."""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class EndpointStats:
    name: str
    requests: int
    failures: int
    rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float

    @property
    def error_rate(self) -> float:
        return self.failures / self.requests if self.requests else 0.0

    def to_dict(self) -> dict:
        return asdict(self) | {"error_rate": round(self.error_rate, 5)}


def parse_locust_csv(path: str | Path) -> dict[str, EndpointStats]:
    """Read Locust's <prefix>_stats.csv (written with --csv <prefix>)."""
    out: dict[str, EndpointStats] = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            name = row["Name"] if row["Name"] != "Aggregated" else "TOTAL"
            label = f"{row['Type']} {name}".strip() if name != "TOTAL" else "TOTAL"
            out[label] = EndpointStats(
                name=label,
                requests=int(row["Request Count"]),
                failures=int(row["Failure Count"]),
                rps=float(row["Requests/s"]),
                p50_ms=_num(row["50%"]),
                p95_ms=_num(row["95%"]),
                p99_ms=_num(row["99%"]),
                max_ms=_num(row["Max Response Time"]),
            )
    return out


def parse_k6_summary(path: str | Path) -> dict[str, EndpointStats]:
    """Read the JSON written by `k6 run --summary-export`."""
    data = json.loads(Path(path).read_text())
    m = data["metrics"]
    dur = m["http_req_duration"]
    reqs = m["http_reqs"]
    failed = m.get("http_req_failed", {})
    count = int(reqs["count"])
    fail_rate = failed.get("value", failed.get("rate", 0.0))
    return {"TOTAL": EndpointStats(
        name="TOTAL",
        requests=count,
        failures=round(count * fail_rate),
        rps=float(reqs["rate"]),
        p50_ms=float(dur.get("med", dur.get("p(50)", 0.0))),
        p95_ms=float(dur["p(95)"]),
        p99_ms=float(dur.get("p(99)", dur["max"])),
        max_ms=float(dur["max"]),
    )}


def _num(v: str) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


# ── Prometheus histogram (server-side view) ────────────────────────────────────

_BUCKET_RE = re.compile(r'^(\w+)_bucket\{(?:[^}]*,)?le="([^"]+)"(?:,[^}]*)?\}\s+([0-9.eE+-]+)$')


def parse_histogram(metrics_text: str, name: str) -> list[tuple[float, float]]:
    """Return cumulative (upper_bound_seconds, count) pairs for one histogram."""
    buckets = []
    for line in metrics_text.splitlines():
        m = _BUCKET_RE.match(line.strip())
        if m and m.group(1) == name:
            le = math.inf if m.group(2) == "+Inf" else float(m.group(2))
            buckets.append((le, float(m.group(3))))
    return sorted(buckets)


def histogram_delta(before: list[tuple[float, float]], after: list[tuple[float, float]]) -> list[tuple[float, float]]:
    prev = dict(before)
    return [(le, count - prev.get(le, 0.0)) for le, count in after]


def histogram_quantile(q: float, buckets: list[tuple[float, float]]) -> float:
    """Same linear interpolation Prometheus uses in histogram_quantile(). Returns seconds."""
    if not buckets or buckets[-1][1] == 0:
        return math.nan
    total = buckets[-1][1]
    rank = q * total
    lower_bound, lower_count = 0.0, 0.0
    for le, count in buckets:
        if count >= rank:
            if math.isinf(le):
                return lower_bound
            span = count - lower_count
            return lower_bound + (le - lower_bound) * ((rank - lower_count) / span if span else 0)
        lower_bound, lower_count = le, count
    return lower_bound
