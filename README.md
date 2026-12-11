# LLM Performance Lab

Load and performance testing for an AI agent service: realistic workloads in Locust and
k6, latency and error budgets enforced in CI, and a Prometheus/Grafana stack to watch
the service under load.

The system under test is the detonation triage agent from
[agent-evaluation-platform](https://github.com/guruambati/agent-evaluation-platform),
served over HTTP with Prometheus metrics.

[![load-test](https://github.com/guruambati/llm-performance-lab/actions/workflows/load-test.yml/badge.svg)](https://github.com/guruambati/llm-performance-lab/actions/workflows/load-test.yml)

## Workloads

| Tool | Profile | Why |
|---|---|---|
| Locust `loadtests/locustfile.py` | 20 users, 60 s; mix of 70% known samples, 25% unknown, 5% bad IDs | mirrors a triage queue; bad IDs must fail fast with 404 and are not counted as errors |
| Locust `loadtests/shapes.py` | warm-up, steady, 3x spike, recovery | checks latency comes back down after the spike; if it does not, work is queueing |
| k6 `loadtests/k6/triage.js` | open-model constant arrival rate, then a ramping burst | requests keep arriving whether or not the service keeps up, like real alerts; k6 thresholds fail the run |

## Performance gate

`python -m perfgate` reads Locust CSV or k6 summary output and fails CI when:

- p95 / p99 latency, error rate, throughput or request count miss the budget in `perf_budget.yaml` (per endpoint)
- p95 / p99 grow more than 50% over the last accepted baseline (`baselines/locust_main.json`)
- client-side p95 and the service's own Prometheus histogram p95 drift more than 150 ms apart.
  The server number is computed from histogram buckets the same way PromQL `histogram_quantile` does,
  using only the requests made during the test window

Results from the GitHub Actions run (ubuntu-latest, `MODEL_LATENCY_MS=20` per agent step).
This run is also the committed baseline in `baselines/locust_main.json`:

| Run | Requests | Errors | RPS | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| Locust steady, 20 users, 60 s | 1,704 | 0% | 28.5 | 98 ms | 150 ms | 180 ms |
| Locust spike profile, up to 60 users | 3,041 | 0% | 38.0 | 97 ms | 150 ms | 180 ms |
| k6 arrival rate, 20/s then burst to 60/s | 1,776 | 0% | 32.3 | 102 ms | 157 ms | 183 ms |
| Server-side p95 from Prometheus (steady run) | | | | | 159 ms | |

The first version of this check exposed two real issues: histogram buckets too coarse to
estimate p95 (server p95 read 234 ms against 160 ms on the client), and multiple uvicorn
workers each keeping their own metrics registry. Finer buckets and a single worker fixed both.

## Observability stack

```bash
docker compose -f observability/docker-compose.yml up -d --build
locust -f loadtests/locustfile.py --host http://localhost:8080
# Grafana: http://localhost:3000  Prometheus: http://localhost:9090
```

- Grafana dashboard: latency p50/p95/p99, throughput by status, verdict mix, tool calls per triage, tokens/s, error ratio
- Prometheus alert rules: p95 over budget, error ratio over 1%, and a verdict-mix shift alert
  (a jump in benign verdicts can mean the agent stopped calling its intel tools)
- CI validates the compose file, the alert rules (`promtool`) and the dashboard JSON

## Quick start

```bash
pip install -r requirements.txt
git clone https://github.com/guruambati/agent-evaluation-platform agent && pip install -e ./agent
(cd agent && MODEL_LATENCY_MS=20 uvicorn service.app:app --port 8080 &)

locust -f loadtests/locustfile.py --host http://localhost:8080 --headless -u 20 -r 5 -t 60s --csv results/locust
python -m perfgate --locust-csv results/locust_stats.csv

k6 run --summary-export results/k6-summary.json loadtests/k6/triage.js
python -m perfgate --k6-summary results/k6-summary.json
```

---

## In-process LLM benchmark

The original part of this repo benchmarks an inference function in-process
(`perf_lab.py`): latency percentiles, tokens/sec and concurrency scaling.

## What's Measured

| Metric | How | Notes |
|--------|-----|-------|
| **Latency P50/P90/P95/P99** | `numpy.percentile` over N real timed runs | Real timing |
| **Tokens/sec** | Output tokens ÷ wall-clock time | Real computation |
| **Concurrency scaling** | `asyncio.gather` across 1/2/4/8/16 users | Real async |
| **RAM utilization** | `psutil.virtual_memory()` | Real system call |
| **GPU utilization** | Correlated with CPU load via linear model | **Simulated**, no real GPU required |
| **Regression tracking** | JSON history file, delta thresholds | Real persistence |

> **GPU note:** `gpu_utilization_pct` and `gpu_memory_used_mb` are **simulated** by correlating with CPU load. This demonstrates the metric collection architecture. On a machine with NVIDIA GPUs, replace `snapshot_resources()` with `pynvml` calls, one import change.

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

Self-contained `dashboard.html` with Chart.js, no server needed, open directly in browser:

- Concurrency RPS vs latency
- Tokens/sec vs users  
- GPU & RAM over time (sampled every 500ms during load)
- P50/P90/P95/P99 latency bar chart
