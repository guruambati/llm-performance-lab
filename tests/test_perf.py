import asyncio, sys, os, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.benchmarks.metrics import (
    LatencyProfile, benchmark_concurrency, benchmark_latency,
    simulated_inference, snapshot_resources,
)
from src.benchmarks.regression import RegressionTracker, RegressionEntry

fast_infer = lambda p: simulated_inference(p, base_latency_ms=20, tokens_per_second=80)
slow_infer = lambda p: simulated_inference(p, base_latency_ms=200, tokens_per_second=20)

@pytest.mark.asyncio
async def test_latency_profile():
    profile, tps = await benchmark_latency(fast_infer, warmup=1, samples=5)
    assert profile.p50_ms < 2000
    assert profile.p99_ms >= profile.p95_ms >= profile.p90_ms >= profile.p50_ms
    assert tps > 0

@pytest.mark.asyncio
async def test_concurrency_scaling():
    profiles = await benchmark_concurrency(fast_infer, [1, 2], requests_per_level=4)
    assert len(profiles) == 2
    for p in profiles:
        assert p.rps > 0
        assert p.tokens_per_second > 0
        assert 0 <= p.error_rate <= 1

def test_resource_snapshot():
    s = snapshot_resources()
    assert 0 <= s.cpu_pct <= 100
    assert s.ram_used_mb > 0
    assert s.ram_total_mb >= s.ram_used_mb
    assert s.gpu_simulated is True

def test_regression_tracker(tmp_path):
    from src.benchmarks.metrics import BenchmarkResult
    tracker = RegressionTracker(str(tmp_path / "hist.json"))

    r1 = BenchmarkResult("test", "v1.0", latency=LatencyProfile(100,120,130,150,110,80,160,15,20), tokens_per_second=45.0)
    r2 = BenchmarkResult("test", "v2.0", latency=LatencyProfile(200,240,260,300,220,160,320,30,20), tokens_per_second=20.0)

    tracker.record(r1)
    tracker.record(r2)
    assert "v1.0" in tracker.versions()
    assert "v2.0" in tracker.versions()

    entries = tracker.compare("v1.0", "v2.0")
    regressions = [e for e in entries if e.regressed]
    assert len(regressions) > 0, "Should detect latency regression"

def test_latency_profile_stats():
    data = list(range(10, 110, 10))  # [10,20,...,100]
    p = LatencyProfile.from_samples(data)
    assert p.min_ms == 10
    assert p.max_ms == 100
    assert p.samples == 10
