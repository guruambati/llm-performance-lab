# Resume Bullets — LLM Performance Lab

## Senior level
- Engineered LLM performance benchmarking framework measuring P50–P99 latency, tokens/sec, and concurrency scaling curves; persistent regression tracking detects >15% latency or >10% throughput regressions across model versions
- Built resource monitoring subsystem sampling CPU/RAM at 500ms intervals during sustained load; architecture supports real GPU metrics via pynvml with single-import change
- Generated self-contained Chart.js HTML dashboards from benchmark runs enabling asynchronous performance review without server infrastructure

## Mid level
- Developed Python performance lab benchmarking LLM latency percentiles, throughput, and concurrency scaling with version-over-version regression detection and HTML dashboard generation
- Implemented async concurrency scaling benchmarks across 1–16 simulated users; captures RPS, tokens/sec, and P99 latency at each concurrency level

## Technical summary line
**LLM Performance Lab:** Python · asyncio · numpy · psutil · Rich · Chart.js · pytest · GitHub Actions
