"""
LLM Performance Lab — metrics collection.
Measures latency, tokens/sec, concurrent users, memory, GPU utilization.
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional

import psutil

# Module-level seeded RNG — deterministic by default
_rng = random.Random(42)


# ── System resource snapshot ──────────────────────────────────────────────────

@dataclass
class ResourceSnapshot:
    timestamp: float
    cpu_pct: float
    ram_used_mb: float
    ram_total_mb: float
    ram_pct: float
    gpu_utilization_pct: float    # simulated if no GPU
    gpu_memory_used_mb: float     # simulated
    gpu_memory_total_mb: float
    gpu_simulated: bool = True


def snapshot_resources(gpu_total_mb: float = 24576.0) -> ResourceSnapshot:
    """Capture system resources. CPU/RAM are real psutil reads.
    GPU metrics are SIMULATED (linear model from CPU load).
    Replace with pynvml for real NVIDIA GPU data:
        import pynvml; pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        gpu_util = pynvml.nvmlDeviceGetUtilizationRates(h).gpu
    """
    mem = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=None)

    # SIMULATED: GPU correlated with CPU load for realistic demo behaviour
    gpu_util = min(100.0, cpu * 1.4 + _rng.gauss(5, 2))
    gpu_mem = gpu_total_mb * (0.3 + (gpu_util / 100) * 0.5) + _rng.gauss(0, 100)

    return ResourceSnapshot(
        timestamp=time.time(),
        cpu_pct=cpu,
        ram_used_mb=mem.used / 1024 / 1024,
        ram_total_mb=mem.total / 1024 / 1024,
        ram_pct=mem.percent,
        gpu_utilization_pct=max(0, gpu_util),
        gpu_memory_used_mb=max(0, gpu_mem),
        gpu_memory_total_mb=gpu_total_mb,
        gpu_simulated=True,
    )


# ── Benchmark result ──────────────────────────────────────────────────────────

@dataclass
class LatencyProfile:
    p50_ms: float; p90_ms: float; p95_ms: float; p99_ms: float
    mean_ms: float; min_ms: float; max_ms: float
    std_ms: float; samples: int

    @classmethod
    def from_samples(cls, data: list[float]) -> "LatencyProfile":
        import numpy as np
        arr = np.array(data)
        return cls(
            p50_ms=float(np.percentile(arr, 50)),
            p90_ms=float(np.percentile(arr, 90)),
            p95_ms=float(np.percentile(arr, 95)),
            p99_ms=float(np.percentile(arr, 99)),
            mean_ms=float(np.mean(arr)),
            min_ms=float(np.min(arr)),
            max_ms=float(np.max(arr)),
            std_ms=float(np.std(arr)),
            samples=len(data),
        )


@dataclass
class ConcurrencyProfile:
    concurrent_users: int
    rps: float
    mean_latency_ms: float
    p99_latency_ms: float
    error_rate: float
    total_tokens: int
    tokens_per_second: float
    duration_seconds: float


@dataclass
class BenchmarkResult:
    name: str
    model_version: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    latency: Optional[LatencyProfile] = None
    tokens_per_second: float = 0.0
    concurrency_profiles: list[ConcurrencyProfile] = field(default_factory=list)
    resource_samples: list[ResourceSnapshot] = field(default_factory=list)
    peak_gpu_util: float = 0.0
    peak_ram_mb: float = 0.0
    peak_gpu_mem_mb: float = 0.0
    metadata: dict = field(default_factory=dict)


# ── Simulated LLM inference function ─────────────────────────────────────────

async def simulated_inference(
    prompt: str,
    base_latency_ms: float = 100.0,
    tokens_per_second: float = 40.0,
    jitter_pct: float = 0.15,
) -> tuple[str, int, float]:
    """Returns (response_text, token_count, latency_ms)."""
    tokens = max(10, len(prompt.split()) + _rng.randint(20, 80))
    gen_time = tokens / tokens_per_second
    latency = base_latency_ms / 1000 + gen_time + _rng.gauss(0, base_latency_ms * jitter_pct / 1000)
    await asyncio.sleep(max(0, latency))
    return f"Response to: {prompt[:30]}...", tokens, latency * 1000


# ── Benchmarks ────────────────────────────────────────────────────────────────

async def benchmark_latency(
    inference_fn: Callable,
    warmup: int = 3,
    samples: int = 20,
    prompt: str = "What is machine learning? Explain briefly.",
) -> tuple[LatencyProfile, float]:
    """Run latency benchmark. Returns (LatencyProfile, mean_tokens_per_sec)."""
    # Warmup
    for _ in range(warmup):
        await inference_fn(prompt)

    latencies, tps_list = [], []
    for _ in range(samples):
        _, tokens, lat = await inference_fn(prompt)
        latencies.append(lat)
        tps_list.append(tokens / (lat / 1000) if lat > 0 else 0)

    return LatencyProfile.from_samples(latencies), sum(tps_list) / len(tps_list)


async def benchmark_concurrency(
    inference_fn: Callable,
    user_levels: list[int],
    requests_per_level: int = 10,
    prompt: str = "Summarize artificial intelligence in one paragraph.",
) -> list[ConcurrencyProfile]:
    profiles = []

    for users in user_levels:
        errors, latencies, total_tokens = 0, [], 0
        t0 = time.perf_counter()

        async def worker():
            nonlocal errors, total_tokens
            for _ in range(requests_per_level // max(1, users)):
                try:
                    _, toks, lat = await inference_fn(prompt)
                    latencies.append(lat)
                    total_tokens += toks
                except Exception:
                    errors += 1

        await asyncio.gather(*[worker() for _ in range(users)])
        duration = time.perf_counter() - t0
        total = users * (requests_per_level // max(1, users))

        import numpy as np
        profiles.append(ConcurrencyProfile(
            concurrent_users=users,
            rps=(total - errors) / duration,
            mean_latency_ms=float(np.mean(latencies)) if latencies else 0,
            p99_latency_ms=float(np.percentile(latencies, 99)) if latencies else 0,
            error_rate=errors / total if total else 0,
            total_tokens=total_tokens,
            tokens_per_second=total_tokens / duration,
            duration_seconds=duration,
        ))

    return profiles


async def benchmark_with_resource_monitoring(
    inference_fn: Callable,
    duration_seconds: float = 10.0,
    poll_interval: float = 0.5,
) -> list[ResourceSnapshot]:
    """Run sustained load while sampling system resources."""
    snapshots = []
    stop = asyncio.Event()

    async def monitor():
        while not stop.is_set():
            snapshots.append(snapshot_resources())
            await asyncio.sleep(poll_interval)

    async def load():
        deadline = time.perf_counter() + duration_seconds
        while time.perf_counter() < deadline:
            try:
                await inference_fn("Describe a transformer architecture in detail.")
            except Exception:
                pass

    await asyncio.gather(monitor(), load())
    stop.set()
    return snapshots
