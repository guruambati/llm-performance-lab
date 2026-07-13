# ⚡ LLM Performance Lab

Rigorous performance benchmarking for LLMs — latency percentiles, tokens/sec, concurrency scaling, memory utilization, and version-over-version regression tracking.

![Python](https://img.shields.io/badge/Python-3.10%2B-yellow) ![pytest](https://img.shields.io/badge/5%20tests-passing-green)

---

## What's Measured

| Metric | How | Notes |
|--------|-----|-------|
| **Latency P50/P90/P95/P99** | `numpy.percentile` over N real timed runs | Real timing |
| **Tokens/sec** | Output tokens ÷ wall-clock time | Real computation |
| **Concurrency scaling** | `asyncio.gather` across 1/2/4/8/16 users | Real async |
| **RAM utilization** | `psutil.virtual_memory()` | Real system call |
| **GPU utilization** | Correlated with CPU load via linear model | **Simulated** — no real GPU required |
| **Regression tracking** | JSON history file, delta thresholds | Real persistence |

> **GPU note:** `gpu_utilization_pct` and `gpu_memory_used_mb` are **simulated** by correlating with CPU load. This demonstrates the metric collection architecture. On a machine with NVIDIA GPUs, replace `snapshot_resources()` with `pynvml` calls — one import change.

---

## Quickstart

```bash
pip install -r requirements.txt

# Benchmark with simulated LLM (no API key needed)
python perf_lab.py --model llm-v1.0 --samples 20 --users 1,2,4,8

# Establish a baseline, then compare
python perf_lab.py --model llm-v1.0 --samples 20
python perf_lab.py --model llm-v2.0 --samples 20 --compare llm-v1.0

# Generate HTML dashboard
python perf_lab.py --model llm-v1.0 --html dashboard.html
```

---

## Connecting a Real LLM

Replace the `simulated_inference` lambda in `perf_lab.py` with any async function:

```python
import openai

client = openai.AsyncOpenAI(api_key="sk-...")

async def real_inference(prompt: str) -> tuple[str, int, float]:
    t0 = time.perf_counter()
    resp = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=256,
    )
    latency_ms = (time.perf_counter() - t0) * 1000
    return resp.choices[0].message.content, resp.usage.completion_tokens, latency_ms
```

---

## Regression Thresholds

| Metric | Flag if | Rationale |
|--------|---------|-----------|
| P50 latency | increases >15% | User-perceptible degradation |
| P95 latency | increases >20% | Tail latency SLA |
| P99 latency | increases >25% | Worst-case budget |
| Tokens/sec | drops >10% | Throughput regression |
| GPU utilization | increases >30% | Cost/efficiency regression |

---

## HTML Dashboard

Self-contained `dashboard.html` with Chart.js — no server needed, open directly in browser:

- Concurrency RPS vs latency
- Tokens/sec vs users  
- GPU & RAM over time (sampled every 500ms during load)
- P50/P90/P95/P99 latency bar chart
