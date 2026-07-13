"""Reporter: Rich terminal tables + HTML dashboard."""
from __future__ import annotations

import json
from pathlib import Path
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from src.benchmarks.metrics import BenchmarkResult, ConcurrencyProfile
from src.benchmarks.regression import RegressionEntry

console = Console()


def print_benchmark_report(result: BenchmarkResult):
    console.print()
    console.print(Panel(
        f"[bold cyan]LLM Performance Lab[/bold cyan]  "
        f"Model: [yellow]{result.model_version}[/yellow]  "
        f"[dim]{result.timestamp}[/dim]",
        border_style="blue",
    ))

    # Latency table
    if result.latency:
        t = Table(title="Latency Profile", box=box.ROUNDED, header_style="bold blue")
        for col in ["P50", "P90", "P95", "P99", "Mean", "Min", "Max", "StdDev", "Samples"]:
            t.add_column(col, justify="right")
        l = result.latency
        t.add_row(
            f"{l.p50_ms:.0f}ms", f"{l.p90_ms:.0f}ms", f"{l.p95_ms:.0f}ms",
            f"{l.p99_ms:.0f}ms", f"{l.mean_ms:.0f}ms", f"{l.min_ms:.0f}ms",
            f"{l.max_ms:.0f}ms", f"{l.std_ms:.0f}ms", str(l.samples),
        )
        console.print(t)

    # Throughput
    console.print(f"  [green]Tokens/sec:[/green] {result.tokens_per_second:.1f}")

    # Concurrency table
    if result.concurrency_profiles:
        t = Table(title="Concurrency Scaling", box=box.ROUNDED, header_style="bold blue")
        for col in ["Users", "RPS", "Mean Lat", "P99 Lat", "Tok/s", "Errors"]:
            t.add_column(col, justify="right")
        for p in result.concurrency_profiles:
            err_style = "red" if p.error_rate > 0.05 else "green"
            t.add_row(
                str(p.concurrent_users), f"{p.rps:.2f}",
                f"{p.mean_latency_ms:.0f}ms", f"{p.p99_latency_ms:.0f}ms",
                f"{p.tokens_per_second:.1f}",
                f"[{err_style}]{p.error_rate*100:.1f}%[/{err_style}]",
            )
        console.print(t)

    # Resource usage
    if result.resource_samples:
        t = Table(title="Resource Usage (Peak)", box=box.ROUNDED, header_style="bold blue")
        for col in ["CPU%", "RAM Used", "RAM%", "GPU Util%", "GPU Mem", "GPU Simulated"]:
            t.add_column(col, justify="right")
        t.add_row(
            f"{result.peak_gpu_util:.1f}%",
            f"{result.peak_ram_mb:.0f} MB",
            f"{max(s.ram_pct for s in result.resource_samples):.1f}%",
            f"{result.peak_gpu_util:.1f}%",
            f"{result.peak_gpu_mem_mb:.0f} MB",
            "[dim]Yes[/dim]",
        )
        console.print(t)


def print_regression_report(entries: list[RegressionEntry], v1: str, v2: str):
    if not entries:
        console.print("[dim]No regression data to compare.[/dim]")
        return
    t = Table(
        title=f"Regression: {v1} → {v2}",
        box=box.ROUNDED, header_style="bold magenta",
    )
    for col in ["Metric", "Baseline", "Current", "Δ%", "Threshold", "Status"]:
        t.add_column(col, justify="right" if col not in ("Metric", "Status") else "left")

    for e in entries:
        delta_style = "red" if e.delta_pct > 0 else "green"
        status = "[bold red]❌ REGRESSED[/bold red]" if e.regressed else "[bold green]✅ OK[/bold green]"
        t.add_row(
            e.metric, f"{e.baseline_val:.2f}", f"{e.current_val:.2f}",
            f"[{delta_style}]{e.delta_pct:+.1f}%[/{delta_style}]",
            f"±{e.threshold_pct:.0f}%", status,
        )
    console.print(t)
    regressions = sum(1 for e in entries if e.regressed)
    color = "red" if regressions else "green"
    console.print(f"[{color}]{regressions} regression(s) detected[/{color}]")


def export_html_dashboard(result: BenchmarkResult, path: str = "dashboard.html"):
    """Generate a self-contained HTML performance dashboard."""
    conc = result.concurrency_profiles
    users = [p.concurrent_users for p in conc]
    rps   = [p.rps for p in conc]
    lat   = [p.mean_latency_ms for p in conc]
    tps   = [p.tokens_per_second for p in conc]

    res = result.resource_samples
    gpu_data = [s.gpu_utilization_pct for s in res] if res else [0]
    ram_data = [s.ram_pct for s in res] if res else [0]
    time_data = list(range(len(gpu_data)))

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>LLM Perf Lab — {result.model_version}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet"/>
<style>
  :root{{--bg:#080c14;--s:#0e1420;--s2:#151d2e;--b:#1f2d45;--a:#3b82f6;--g:#22c55e;--r:#ef4444;--y:#f59e0b;--t:#e2eaf8;--m:#5a6a8a;}}
  *{{box-sizing:border-box;margin:0;padding:0;}}
  body{{background:var(--bg);color:var(--t);font-family:'DM Sans',sans-serif;padding:2rem;}}
  h1{{font-size:1.6rem;margin-bottom:.25rem;}}
  .sub{{color:var(--m);font-size:.9rem;margin-bottom:2rem;font-family:'JetBrains Mono',monospace;}}
  .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:1rem;margin-bottom:2rem;}}
  .stat{{background:var(--s);border:1px solid var(--b);border-radius:10px;padding:1.1rem 1.25rem;}}
  .stat-val{{font-size:2rem;font-weight:600;font-family:'JetBrains Mono',monospace;}}
  .stat-lbl{{font-size:.7rem;color:var(--m);text-transform:uppercase;letter-spacing:.8px;margin-top:4px;}}
  .charts{{display:grid;grid-template-columns:1fr 1fr;gap:1.5rem;margin-bottom:2rem;}}
  .card{{background:var(--s);border:1px solid var(--b);border-radius:12px;padding:1.5rem;}}
  .card h3{{font-size:.8rem;color:var(--m);text-transform:uppercase;letter-spacing:.8px;margin-bottom:1rem;}}
  canvas{{width:100%!important;}}
  @media(max-width:700px){{.grid,.charts{{grid-template-columns:1fr;}}}}
</style>
</head>
<body>
<h1>🧪 LLM Performance Lab</h1>
<div class="sub">Model: {result.model_version} · {result.timestamp}</div>

<div class="grid">
  <div class="stat"><div class="stat-val" style="color:var(--a)">{result.latency.p50_ms if result.latency else 0:.0f}ms</div><div class="stat-lbl">P50 Latency</div></div>
  <div class="stat"><div class="stat-val" style="color:var(--y)">{result.latency.p99_ms if result.latency else 0:.0f}ms</div><div class="stat-lbl">P99 Latency</div></div>
  <div class="stat"><div class="stat-val" style="color:var(--g)">{result.tokens_per_second:.1f}</div><div class="stat-lbl">Tokens / sec</div></div>
  <div class="stat"><div class="stat-val" style="color:var(--r)">{result.peak_gpu_util:.1f}%</div><div class="stat-lbl">Peak GPU Util (sim)</div></div>
</div>

<div class="charts">
  <div class="card"><h3>Concurrency: RPS & Latency</h3><canvas id="c1"></canvas></div>
  <div class="card"><h3>Tokens/sec vs Users</h3><canvas id="c2"></canvas></div>
  <div class="card"><h3>GPU & RAM Over Time</h3><canvas id="c3"></canvas></div>
  <div class="card"><h3>Latency Distribution</h3><canvas id="c4"></canvas></div>
</div>

<script>
const cfg = (labels, datasets) => ({{
  type:'line', data:{{labels, datasets}},
  options:{{responsive:true, plugins:{{legend:{{labels:{{color:'#e2eaf8',font:{{size:11}}}}}}}},
    scales:{{x:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}},
              y:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}}}}}}
}});
const bar = (labels, datasets) => ({{
  type:'bar', data:{{labels, datasets}},
  options:{{responsive:true, plugins:{{legend:{{labels:{{color:'#e2eaf8',font:{{size:11}}}}}}}},
    scales:{{x:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}},
              y:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}}}}}}
}});
const mk = (color,label,data,yAxisID='y') => ({{
  label,data,borderColor:color,backgroundColor:color+'33',
  tension:.3,fill:true,yAxisID,pointRadius:3,borderWidth:2
}});

new Chart('c1', cfg({json.dumps(users)},
  [mk('#3b82f6','RPS',{json.dumps(rps)}),mk('#f59e0b','Mean Lat (ms)',{json.dumps(lat)})]
));
new Chart('c2', cfg({json.dumps(users)}, [mk('#22c55e','Tokens/sec',{json.dumps(tps)})]));
new Chart('c3', cfg({json.dumps(time_data)},
  [mk('#a78bfa','GPU Util%',{json.dumps(gpu_data)}),mk('#60a5fa','RAM%',{json.dumps(ram_data)})]
));
{'latData = [' + ','.join([f'{result.latency.p50_ms:.1f}',f'{result.latency.p90_ms:.1f}',f'{result.latency.p95_ms:.1f}',f'{result.latency.p99_ms:.1f}']) + ']' if result.latency else 'latData=[0,0,0,0]'}
new Chart('c4', {{type:'bar', data:{{labels:['P50','P90','P95','P99'],
  datasets:[{{label:'Latency ms',data:latData,backgroundColor:['#22c55e','#3b82f6','#f59e0b','#ef4444']}}]}},
  options:{{responsive:true,plugins:{{legend:{{display:false}}}},
    scales:{{x:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}},
              y:{{ticks:{{color:'#5a6a8a'}},grid:{{color:'#1f2d45'}}}}}}}}
}});
</script>
</body></html>"""

    Path(path).write_text(html)
    console.print(f"[dim]HTML dashboard → {path}[/dim]")
