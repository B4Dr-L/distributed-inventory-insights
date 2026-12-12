# Benchmark Results Summary

## 1. Concurrency & Throughput Scaling (`REST -> gRPC -> PostgreSQL`)

| Endpoint | Concurrency | Requests | Mean (ms) | P95 (ms) | Throughput (req/s) | Errors (%) |
|---|---:|---:|---:|---:|---:|---:|
| `/api/inventory/items` | 1 | 40 | 8.62 | 9.26 | 115.62 | 0.0% |
| `/api/inventory/items` | 5 | 40 | 32.06 | 50.57 | 148.06 | 0.0% |
| `/api/inventory/items` | 10 | 40 | 60.8 | 149.07 | 145.62 | 0.0% |
| `/api/inventory/items` | 25 | 100 | 148.79 | 300.13 | 144.99 | 0.0% |
| `/api/inventory/items` | 50 | 200 | 346.15 | 920.85 | 126.34 | 0.0% |
| `/api/insights/top-selling` | 1 | 40 | 12.84 | 16.24 | 77.61 | 0.0% |
| `/api/insights/top-selling` | 5 | 40 | 31.84 | 52.64 | 147.5 | 0.0% |
| `/api/insights/top-selling` | 10 | 40 | 68.24 | 115.06 | 124.95 | 0.0% |
| `/api/insights/top-selling` | 25 | 100 | 179.14 | 469.5 | 122.85 | 0.0% |
| `/api/insights/top-selling` | 50 | 200 | 439.78 | 1226.66 | 101.78 | 0.0% |

## 2. End-to-End Component Latency Breakdown

| Component | Samples | Mean (ms) | Min (ms) | Max (ms) |
|---|---:|---:|---:|---:|
| Policy RAG (local TF-IDF) | 2 | 0.1 | 0.04 | 0.16 |
| Inventory gRPC (:9090) | 1 | 6.73 | 6.73 | 6.73 |
| Insights gRPC (:9091) | 2 | 6.45 | 4.19 | 8.71 |
| Cloud LLM (Gemini 3.5 Flash Lite) | 4 | 1926.45 | 955.99 | 2297.77 |
| Local Fallback (Ollama qwen2.5:3b) | 2 | 19400.18 | 7541.33 | 31259.03 |

## 3. Real Container Outage (`docker stop spring-inventory`) & Circuit Breaker Fast-Fail

| Scenario | Samples | Mean (ms) | P95 (ms) | HTTP Status |
|---|---:|---:|---:|---:|
| Healthy gRPC (CB CLOSED) | 20 | 7.79 | 7.85 | 200 |
| Real Outage (Pre-Breaker Trips) | 3 | 170.66 | 504.32 | 503 |
| Real Outage (CB OPEN Fast-Fail) | 20 | 2.02 | 2.4 | 503 |
