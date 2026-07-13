#!/usr/bin/env python3
"""LLM Performance Lab — CLI runner."""
import asyncio
from typing import Optional
import typer
from src.benchmarks.metrics import (
    BenchmarkResult, benchmark_concurrency, benchmark_latency,
    benchmark_with_resource_monitoring, simulated_inference, snapshot_resources,
)
from src.benchmarks.regression import RegressionTracker
from src.reporters.report import export_html_dashboard, print_benchmark_report, print_regression_report

app = typer.Typer(help="LLM Performance Lab", add_completion=False)


@app.command()
def run(
    model: str = typer.Option("llm-v1.0", "--model", "-m"),
    latency_samples: int = typer.Option(20, "--samples"),
    warmup: int = typer.Option(3, "--warmup"),
    base_latency_ms: float = typer.Option(100.0, "--latency"),
    tokens_per_second: float = typer.Option(40.0, "--tps"),
    user_levels: str = typer.Option("1,2,4,8,16", "--users", help="Comma-separated concurrency levels"),
    resource_duration: float = typer.Option(8.0, "--resource-secs"),
    compare: Optional[str] = typer.Option(None, "--compare", help="Compare against this model version"),
    html: Optional[str] = typer.Option("dashboard.html", "--html"),
    history: str = typer.Option("perf_history.json", "--history"),
):
    """Run a full LLM performance benchmark and optionally compare versions."""

    async def _run():
        infer = lambda p: simulated_inference(p, base_latency_ms, tokens_per_second)
        levels = [int(x) for x in user_levels.split(",")]

        typer.echo(f"⏱  Benchmarking latency ({latency_samples} samples, {warmup} warmup)...")
        lat_profile, tps = await benchmark_latency(infer, warmup, latency_samples)

        typer.echo(f"👥  Concurrency scaling across {levels} users...")
        conc_profiles = await benchmark_concurrency(infer, levels)

        typer.echo(f"📊  Resource monitoring for {resource_duration}s...")
        res_samples = await benchmark_with_resource_monitoring(infer, resource_duration)

        result = BenchmarkResult(
            name="LLM Perf Lab",
            model_version=model,
            latency=lat_profile,
            tokens_per_second=tps,
            concurrency_profiles=conc_profiles,
            resource_samples=res_samples,
            peak_gpu_util=max(s.gpu_utilization_pct for s in res_samples),
            peak_ram_mb=max(s.ram_used_mb for s in res_samples),
            peak_gpu_mem_mb=max(s.gpu_memory_used_mb for s in res_samples),
        )

        print_benchmark_report(result)

        tracker = RegressionTracker(history)
        tracker.record(result)

        if compare:
            entries = tracker.compare(compare, model)
            print_regression_report(entries, compare, model)

        if html:
            export_html_dashboard(result, html)

    asyncio.run(_run())


if __name__ == "__main__":
    app()
