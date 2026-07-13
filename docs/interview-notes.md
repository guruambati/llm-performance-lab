# Interview Notes — LLM Performance Lab

## What this project demonstrates
Performance engineering mindset applied to LLMs: systematic measurement, profiling, and regression detection.

## Key talking points

### "What does this measure that standard benchmarks don't?"
"Most benchmarks measure average latency. This captures the full percentile distribution — P50 through P99 — plus concurrent scaling behaviour. A model might have 200ms P50 but 2000ms P99 under 8 concurrent users. That's what breaks SLAs in production."

### On GPU simulation
"GPU metrics are simulated via a linear model from CPU load because I don't have GPU hardware available here. In production I'd use pynvml — it's literally one import change. The metric collection architecture, the sampling loop, and the dashboard are real."

### On the regression tracker
"Results are persisted to a JSON file keyed by model version. When you run `--compare v1.0`, it loads the baseline and computes signed percentage deltas for each metric. The thresholds are tuned to industry norms: 25% P99 regression is significant, 10% throughput drop is significant."

## Questions they might ask

**Q: How would you make this production-grade?**
Replace JSON with PostgreSQL or InfluxDB for the history store. Add Grafana dashboard connected to the DB. Add alerting when regression thresholds breach. Containerize with Docker so it runs identically in CI.

**Q: What's the difference between latency and throughput? Why measure both?**
Latency is per-request delay (affects UX). Throughput is requests/tokens per second (affects cost/capacity). They can trade off — batching increases throughput but raises latency. You need both to characterize the system.

**Q: How would you benchmark across multiple model sizes?**
Parameterize the model config (7B, 13B, 70B). Run each through the same benchmark suite. Plot scaling laws: latency vs parameters, throughput vs parameters. This tells you the cost/quality curve.

## Technical depth questions

**Q: Why asyncio.gather instead of ThreadPoolExecutor for concurrency?**
LLM inference is I/O-bound (network call to inference server). asyncio avoids thread overhead and GIL contention. gather runs all coroutines on one thread via the event loop.

**Q: How do you prevent warmup effects from polluting results?**
The `benchmark_latency` function runs N warmup iterations that are discarded before the timed runs. This ensures the model's KV cache and any just-in-time compilation are complete before measurement.
