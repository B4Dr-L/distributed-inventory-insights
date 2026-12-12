from __future__ import annotations

import asyncio
import csv
import statistics
import subprocess
import time
from pathlib import Path

import httpx
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BASE_URL = "http://localhost:8000"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

COBALT = "#1D4ED8"
SLATE = "#475569"
AMBER = "#D97706"
RED = "#DC2626"
TEAL = "#0F766E"


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


async def _run_concurrency_level(endpoint: str, concurrency: int, total_requests: int) -> dict:
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors = 0

    async with httpx.AsyncClient(base_url=BASE_URL, timeout=15.0) as client:
        # warm up connection pool
        await client.get(endpoint)

        async def worker():
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.get(endpoint)
                    if resp.status_code != 200:
                        errors += 1
                except httpx.HTTPError:
                    errors += 1
                latencies.append((time.perf_counter() - t0) * 1000.0)

        t_start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(total_requests)))
        total_sec = time.perf_counter() - t_start

    return {
        "endpoint": endpoint,
        "concurrency": concurrency,
        "requests": total_requests,
        "mean_ms": round(statistics.mean(latencies), 2),
        "p95_ms": round(percentile(latencies, 95), 2),
        "max_ms": round(max(latencies), 2),
        "throughput_rps": round(total_requests / total_sec, 2),
        "error_rate_pct": round((errors / total_requests) * 100.0, 2),
    }


async def benchmark_concurrency() -> list[dict]:
    print("[1/3] Running concurrency scaling benchmark...")
    levels = [1, 5, 10, 25, 50]
    rows: list[dict] = []
    for ep in ("/api/inventory/items", "/api/insights/top-selling"):
        for c in levels:
            n_req = max(40, c * 4)
            row = await _run_concurrency_level(ep, c, n_req)
            rows.append(row)
            print(
                f"  {ep} | c={c:>2} | mean={row['mean_ms']:>6.2f}ms | "
                f"p95={row['p95_ms']:>6.2f}ms | rps={row['throughput_rps']:>6.1f} | err={row['error_rate_pct']}%"
            )

    csv_path = RESULTS_DIR / "concurrency_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    inv_rows = [r for r in rows if r["endpoint"] == "/api/inventory/items"]
    ins_rows = [r for r in rows if r["endpoint"] == "/api/insights/top-selling"]
    xs = [r["concurrency"] for r in inv_rows]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.4), dpi=160)
    fig.patch.set_facecolor("white")

    ax1.plot(xs, [r["mean_ms"] for r in inv_rows], marker="o", color=COBALT, linewidth=2, label="Inventory Mean")
    ax1.plot(xs, [r["p95_ms"] for r in inv_rows], marker="o", linestyle="--", color=COBALT, alpha=0.55, label="Inventory P95")
    ax1.plot(xs, [r["mean_ms"] for r in ins_rows], marker="s", color=TEAL, linewidth=2, label="Insights Mean")
    ax1.plot(xs, [r["p95_ms"] for r in ins_rows], marker="s", linestyle="--", color=TEAL, alpha=0.55, label="Insights P95")
    ax1.set_title("REST -> gRPC Latency vs. Concurrency", fontsize=11, fontweight="bold", color="#0F172A")
    ax1.set_xlabel("Concurrent Clients")
    ax1.set_ylabel("Latency (ms)")
    ax1.grid(True, linestyle=":", alpha=0.5)
    ax1.legend(fontsize=8)

    ax2.plot(xs, [r["throughput_rps"] for r in inv_rows], marker="o", color=COBALT, linewidth=2, label="Inventory (gRPC :9090)")
    ax2.plot(xs, [r["throughput_rps"] for r in ins_rows], marker="s", color=TEAL, linewidth=2, label="Insights (gRPC :9091)")
    ax2.set_title("Throughput vs. Concurrency", fontsize=11, fontweight="bold", color="#0F172A")
    ax2.set_xlabel("Concurrent Clients")
    ax2.set_ylabel("Throughput (req/s)")
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.legend(fontsize=8)

    plt.tight_layout()
    plt.savefig(RESULTS_DIR / "chart_1_concurrency.png", facecolor="white")
    plt.close(fig)
    return rows


def benchmark_latency_breakdown() -> list[dict]:
    print("[2/3] Running end-to-end latency breakdown (RAG vs gRPC vs Gemini vs Ollama)...")
    samples: dict[str, list[float]] = {
        "Policy RAG (local TF-IDF)": [],
        "Inventory gRPC (:9090)": [],
        "Insights gRPC (:9091)": [],
        "Cloud LLM (Gemini 3.5 Flash Lite)": [],
        "Local Fallback (Ollama qwen2.5:3b)": [],
    }

    with httpx.Client(base_url=BASE_URL, timeout=120.0) as client:
        # 2 live multi-service Cloud Gemini runs
        prompts = [
            "Which items are low on stock, which are top sellers, and what is our VIP stockout policy?",
            "List our AT_RISK customers and what retention policy applies.",
        ]
        for p in prompts:
            r = client.post("/api/chat", json={"message": p})
            if r.status_code == 200:
                for t in r.json().get("trace", []):
                    if t["status"] != "OK":
                        continue
                    ms = float(t["latency_ms"])
                    if t["service"] == "policy-rag":
                        samples["Policy RAG (local TF-IDF)"].append(ms)
                    elif t["service"] == "spring-inventory":
                        samples["Inventory gRPC (:9090)"].append(ms)
                    elif t["service"] == "spring-insights":
                        samples["Insights gRPC (:9091)"].append(ms)
                    elif t["service"] == "llm-cloud":
                        samples["Cloud LLM (Gemini 3.5 Flash Lite)"].append(ms)

        # 1 live Ollama failover run via llm-cloud chaos toggle
        client.post("/api/chaos/llm-cloud", json={"enabled": True})
        try:
            r_ol = client.post("/api/chat", json={"message": "List our VIP customers briefly."})
            if r_ol.status_code == 200:
                for t in r_ol.json().get("trace", []):
                    if t["service"] == "llm-ollama" and t["status"] == "OK":
                        samples["Local Fallback (Ollama qwen2.5:3b)"].append(float(t["latency_ms"]))
        finally:
            client.post("/api/chaos/llm-cloud", json={"enabled": False})

    rows = []
    for comp, vals in samples.items():
        if not vals:
            continue
        rows.append(
            {
                "component": comp,
                "samples": len(vals),
                "mean_ms": round(statistics.mean(vals), 2),
                "min_ms": round(min(vals), 2),
                "max_ms": round(max(vals), 2),
            }
        )
        print(f"  {comp:<36} | n={len(vals)} | mean={rows[-1]['mean_ms']:>8.2f}ms")

    csv_path = RESULTS_DIR / "latency_breakdown.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["component", "samples", "mean_ms", "min_ms", "max_ms"])
        writer.writeheader()
        writer.writerows(rows)

    fig, ax = plt.subplots(figsize=(9.5, 4.2), dpi=160)
    fig.patch.set_facecolor("white")

    labels = [r["component"] for r in rows]
    means = [max(r["mean_ms"], 0.05) for r in rows]
    colors = [TEAL, COBALT, COBALT, SLATE, AMBER][: len(rows)]

    bars = ax.barh(labels, means, color=colors, height=0.55)
    ax.set_xscale("log")
    ax.set_xlabel("Mean Latency per Call (ms, log scale)")
    ax.set_title("Per-Component Latency Breakdown (RAG vs. gRPC vs. Cloud LLM vs. Ollama)", fontsize=11, fontweight="bold", color="#0F172A")
    ax.grid(True, axis="x", linestyle=":", alpha=0.5)
    ax.invert_yaxis()

    for bar, val in zip(bars, [r["mean_ms"] for r in rows]):
        ax.text(bar.get_width() * 1.18, bar.get_y() + bar.get_height() / 2, f"{val:.2f} ms", va="center", fontsize=9, color="#0F172A")

    ax.set_xlim(right=max(means) * 14)
    plt.tight_layout()
    plt.savefig(RESULTS_DIR / "chart_2_latency_breakdown.png", facecolor="white")
    plt.close(fig)
    return rows


def benchmark_circuit_breaker_real_outage() -> list[dict]:
    print("[3/3] Running real outage & Circuit Breaker fast-fail benchmark (docker stop/start spring-inventory)...")
    rows = []

    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        # 1. Healthy baseline (20 calls)
        healthy_ms = []
        for _ in range(20):
            t0 = time.perf_counter()
            r = client.get("/api/inventory/items")
            assert r.status_code == 200
            healthy_ms.append((time.perf_counter() - t0) * 1000.0)

        rows.append(
            {
                "scenario": "Healthy gRPC (CB CLOSED)",
                "samples": len(healthy_ms),
                "mean_ms": round(statistics.mean(healthy_ms), 2),
                "p95_ms": round(percentile(healthy_ms, 95), 2),
                "http_status": 200,
            }
        )

        # 2. Stop real spring-inventory container and measure pre-breaker failures vs OPEN fast-fail
        subprocess.run(["docker", "stop", "spring-inventory"], check=True, capture_output=True)
        try:
            pre_open_ms = []
            for _ in range(3):
                t0 = time.perf_counter()
                r = client.get("/api/inventory/items")
                assert r.status_code == 503
                pre_open_ms.append((time.perf_counter() - t0) * 1000.0)

            rows.append(
                {
                    "scenario": "Real Outage (Pre-Breaker Trips)",
                    "samples": len(pre_open_ms),
                    "mean_ms": round(statistics.mean(pre_open_ms), 2),
                    "p95_ms": round(percentile(pre_open_ms, 95), 2),
                    "http_status": 503,
                }
            )

            fast_fail_ms = []
            for _ in range(20):
                t0 = time.perf_counter()
                r = client.get("/api/inventory/items")
                assert r.status_code == 503
                assert r.json().get("status_tag") == "CIRCUIT_OPEN"
                fast_fail_ms.append((time.perf_counter() - t0) * 1000.0)

            rows.append(
                {
                    "scenario": "Real Outage (CB OPEN Fast-Fail)",
                    "samples": len(fast_fail_ms),
                    "mean_ms": round(statistics.mean(fast_fail_ms), 2),
                    "p95_ms": round(percentile(fast_fail_ms, 95), 2),
                    "http_status": 503,
                }
            )
        finally:
            # always restart spring-inventory and wait until healthy again
            subprocess.run(["docker", "start", "spring-inventory"], check=True, capture_output=True)
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                client.post("/api/system/circuit-breaker/spring-inventory/reset")
                r = client.get("/api/inventory/items")
                if r.status_code == 200:
                    break
                time.sleep(1.5)

    for row in rows:
        print(f"  {row['scenario']:<34} | mean={row['mean_ms']:>7.2f}ms | p95={row['p95_ms']:>7.2f}ms")

    csv_path = RESULTS_DIR / "fault_tolerance_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["scenario", "samples", "mean_ms", "p95_ms", "http_status"])
        writer.writeheader()
        writer.writerows(rows)

    fig, ax = plt.subplots(figsize=(8.5, 4.0), dpi=160)
    fig.patch.set_facecolor("white")

    labels = [r["scenario"] for r in rows]
    means = [r["mean_ms"] for r in rows]
    colors = [COBALT, RED, AMBER]

    bars = ax.bar(labels, means, color=colors, width=0.5)
    ax.set_ylabel("Mean Response Time (ms)")
    ax.set_title("Real Container Outage: Pre-Breaker Failure vs. Circuit Breaker Fast-Fail", fontsize=11, fontweight="bold", color="#0F172A")
    ax.grid(True, axis="y", linestyle=":", alpha=0.5)

    for bar, val in zip(bars, means):
        ax.text(bar.get_x() + bar.get_width() / 2, val + max(means) * 0.03, f"{val:.2f} ms", ha="center", fontsize=9.5, fontweight="bold", color="#0F172A")

    ax.set_ylim(top=max(means) * 1.18)
    plt.tight_layout()
    plt.savefig(RESULTS_DIR / "chart_3_circuit_breaker.png", facecolor="white")
    plt.close(fig)
    return rows


def write_summary(conc_rows: list[dict], breakdown_rows: list[dict], fault_rows: list[dict]) -> None:
    lines = [
        "# Benchmark Results Summary",
        "",
        "## 1. Concurrency & Throughput Scaling (`REST -> gRPC -> PostgreSQL`)",
        "",
        "| Endpoint | Concurrency | Requests | Mean (ms) | P95 (ms) | Throughput (req/s) | Errors (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in conc_rows:
        lines.append(
            f"| `{r['endpoint']}` | {r['concurrency']} | {r['requests']} | {r['mean_ms']} | {r['p95_ms']} | {r['throughput_rps']} | {r['error_rate_pct']}% |"
        )

    lines += [
        "",
        "## 2. End-to-End Component Latency Breakdown",
        "",
        "| Component | Samples | Mean (ms) | Min (ms) | Max (ms) |",
        "|---|---:|---:|---:|---:|",
    ]
    for r in breakdown_rows:
        lines.append(f"| {r['component']} | {r['samples']} | {r['mean_ms']} | {r['min_ms']} | {r['max_ms']} |")

    lines += [
        "",
        "## 3. Real Container Outage (`docker stop spring-inventory`) & Circuit Breaker Fast-Fail",
        "",
        "| Scenario | Samples | Mean (ms) | P95 (ms) | HTTP Status |",
        "|---|---:|---:|---:|---:|",
    ]
    for r in fault_rows:
        lines.append(f"| {r['scenario']} | {r['samples']} | {r['mean_ms']} | {r['p95_ms']} | {r['http_status']} |")

    (RESULTS_DIR / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    conc = asyncio.run(benchmark_concurrency())
    breakdown = benchmark_latency_breakdown()
    fault = benchmark_circuit_breaker_real_outage()
    write_summary(conc, breakdown, fault)
    print(f"\nAll benchmarks complete! Charts & CSVs saved to: {RESULTS_DIR}")


if __name__ == "__main__":
    main()
