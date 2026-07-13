"""
Regression tracker: stores benchmark results per model version,
computes deltas, flags regressions.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from src.benchmarks.metrics import BenchmarkResult


@dataclass
class RegressionEntry:
    metric: str
    v_baseline: str
    v_current: str
    baseline_val: float
    current_val: float
    delta_pct: float
    threshold_pct: float
    regressed: bool


THRESHOLDS = {
    "p50_latency_ms": 15.0,
    "p95_latency_ms": 20.0,
    "p99_latency_ms": 25.0,
    "tokens_per_second": 10.0,   # regression = drop >10%
    "peak_gpu_util": 30.0,
    "peak_ram_mb": 20.0,
}


class RegressionTracker:
    def __init__(self, store_path: str = "perf_history.json"):
        self.store_path = Path(store_path)
        self._history: dict[str, dict] = self._load()

    def _load(self) -> dict:
        if self.store_path.exists():
            return json.loads(self.store_path.read_text())
        return {}

    def _save(self):
        self.store_path.write_text(json.dumps(self._history, indent=2, default=str))

    def record(self, result: BenchmarkResult):
        self._history[result.model_version] = {
            "timestamp": result.timestamp,
            "p50_latency_ms": result.latency.p50_ms if result.latency else None,
            "p95_latency_ms": result.latency.p95_ms if result.latency else None,
            "p99_latency_ms": result.latency.p99_ms if result.latency else None,
            "tokens_per_second": result.tokens_per_second,
            "peak_gpu_util": result.peak_gpu_util,
            "peak_ram_mb": result.peak_ram_mb,
        }
        self._save()

    def compare(self, baseline_version: str, current_version: str) -> list[RegressionEntry]:
        base = self._history.get(baseline_version)
        curr = self._history.get(current_version)
        if not base or not curr:
            return []

        entries = []
        for metric, threshold in THRESHOLDS.items():
            bv = base.get(metric)
            cv = curr.get(metric)
            if bv is None or cv is None or bv == 0:
                continue
            delta = ((cv - bv) / abs(bv)) * 100
            # Latency: increase is bad. Throughput/GPU: decrease is bad.
            higher_is_worse = "latency" in metric or "ram" in metric
            regressed = (delta > threshold) if higher_is_worse else (delta < -threshold)
            entries.append(RegressionEntry(
                metric=metric, v_baseline=baseline_version, v_current=current_version,
                baseline_val=bv, current_val=cv, delta_pct=delta,
                threshold_pct=threshold, regressed=regressed,
            ))
        return entries

    def versions(self) -> list[str]:
        return list(self._history.keys())
