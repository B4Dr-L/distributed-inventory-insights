<p align="center">
  <img src="frontend/public/logo.png" alt="NovaTech Logo" width="72" />
</p>

<h1 align="center">NovaTech — Distributed Inventory &amp; Customer Insights Assistant</h1>

<p align="center">
  A polyglot microservices assistant combining <strong>Java 17 (Spring Boot + gRPC)</strong>, <strong>Python (FastAPI + LLM Tool Calling + Lexical RAG)</strong>, <strong>PostgreSQL</strong>, and a <strong>React + Nginx</strong> workspace with real-time SSE tracing and two-layer fault tolerance.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Spring_Boot-0F172A?style=flat-square&logo=springboot&logoColor=6DB33F" alt="Spring Boot" />
  <img src="https://img.shields.io/badge/FastAPI-0F172A?style=flat-square&logo=fastapi&logoColor=009688" alt="FastAPI" />
  <img src="https://img.shields.io/badge/gRPC-0F172A?style=flat-square&logo=googlecloud&logoColor=3B82F6" alt="gRPC" />
  <img src="https://img.shields.io/badge/PostgreSQL_16-0F172A?style=flat-square&logo=postgresql&logoColor=60A5FA" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/React_18-0F172A?style=flat-square&logo=react&logoColor=61DAFB" alt="React 18" />
  <img src="https://img.shields.io/badge/Docker_Compose-0F172A?style=flat-square&logo=docker&logoColor=38BDF8" alt="Docker Compose" />
  <img src="https://img.shields.io/badge/Gemini_%26_Ollama-1D4ED8?style=flat-square&logo=googlegemini&logoColor=white" alt="Gemini and Ollama" />
</p>

## Table of Contents

- [Use Case](#use-case)
- [Screenshots](#screenshots)
- [Architecture Overview](#architecture-overview)
- [Requirements](#requirements)
- [Getting Started](#getting-started)
- [Fault Tolerance](#fault-tolerance)
- [Tests & Benchmarks](#tests--benchmarks)
- [Project Structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Acknowledgments](#acknowledgments)

---

## Use Case

**NovaTech Hardware** is a tech retail store whose operational data is split across two independent domains: a **Warehouse & Inventory** service (product catalog, live stock levels, reorder thresholds, and stock movements) and a **Customer & Orders** service (customer profiles across `VIP`/`REGULAR`/`AT_RISK` tiers, order history, and sales volume).

Instead of querying separate dashboards or writing manual SQL joins across isolated databases, store managers interact with a single AI operations assistant that coordinates live gRPC calls across both services and grounds its recommendations in company policies (`POL-01`..`POL-06`):

- **Cross-Service Prioritization:** _"Which low-stock items are also our top sellers, and what does the restock policy recommend?"_ — correlates inventory stock levels with order sales volume and restock rules.
- **Customer Retention:** _"Which customers are AT_RISK, what are their recent orders, and what retention policy applies?"_ — pulls customer tiers, per-customer order histories, and applicable retention incentives.
- **Governed Write Actions (Human-in-the-Loop):** _"Propose restocking NV-MON-4K27 by 20 units"_ or _"Create a new USB-C hub product"_ — stages a structured proposal card that requires explicit operator approval before mutating PostgreSQL.
- **Resilient Operations Under Outage:** When a microservice stops or internet access drops, the assistant degrades gracefully — serving partial answers from the remaining healthy service or switching transparently to local Ollama.

---

## Screenshots

### Chat Workspace & Live SSE Activity Trace

![Chat workspace with live SSE activity trace](assets/screenshots/chat-activity.png)

### Workflows & Fault Tolerance

| Human-in-the-Loop Approval | Data Explorer |
| :---: | :---: |
| ![Human-in-the-Loop approval card](assets/screenshots/approval-card.png) | ![Data explorer with KPIs and expandable records](assets/screenshots/data-explorer.png) |
| **Microservice Outage (`Inventory Down`)** | **Offline Failover (`No Internet · Ollama Fallback`)** |
| ![Microservice outage degraded mode](assets/screenshots/service-down.png) | ![Offline local Ollama fallback](assets/screenshots/ollama-fallback.png) |

---

## Architecture Overview

```mermaid
flowchart TB
    Browser["Browser (http://localhost:3000)"]
    Frontend["frontend :3000 (React + Vite + Nginx)"]
    Orchestrator["fastapi-orchestrator :8000 (Gateway, Circuit Breakers, RAG, LLM Agent)"]
    CloudLLM["Cloud LLM (Gemini 3.5 Flash Lite)"]
    Ollama["Local Fallback (Ollama qwen2.5:3b)"]
    InvSvc["spring-inventory :9090 (Java 17 / Spring Boot)"]
    InsSvc["spring-insights :9091 (Java 17 / Spring Boot)"]
    InvDB[("inventory-db (PostgreSQL 16)")]
    InsDB[("insights-db (PostgreSQL 16)")]

    Browser -- "REST / JSON + SSE" --> Frontend
    Frontend -- "Unbuffered Reverse Proxy" --> Orchestrator
    Orchestrator -- "HTTPS (Primary)" --> CloudLLM
    Orchestrator -. "HTTP Failover (Offline / Error)" .-> Ollama
    Orchestrator -- "gRPC / HTTP2" --> InvSvc
    Orchestrator -- "gRPC / HTTP2" --> InsSvc
    InvSvc -- "JDBC" --> InvDB
    InsSvc -- "JDBC" --> InsDB
```

### Deployment Topology (Docker Compose)

```mermaid
flowchart LR
    subgraph Host["Host Machine"]
        OllamaHost["Ollama Server (:11434)"]
        subgraph Docker["Docker Bridge Network (distributed-inventory-insights_default)"]
            FE["frontend (Nginx :3000 -> 80)"]
            API["fastapi-orchestrator (:8000)"]
            INV["spring-inventory (:9090)"]
            INS["spring-insights (:9091)"]
            INVDB[("inventory-db (:5433 -> 5432)")]
            INSDB[("insights-db (:5434 -> 5432)")]
            VOL1[/"vol: inventory_pgdata"/]
            VOL2[/"vol: insights_pgdata"/]
        end
    end
    Cloud["Google AI Studio (HTTPS :443)"]

    FE --> API
    API --> INV
    API --> INS
    API -. "host.docker.internal" .-> OllamaHost
    API --> Cloud
    INV --> INVDB --- VOL1
    INS --> INSDB --- VOL2
```

### Request & Graceful Degradation Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as React UI (Nginx)
    participant Orch as FastAPI Orchestrator
    participant LLM as Gemini / Ollama
    participant Inv as spring-inventory (gRPC)
    participant Ins as spring-insights (gRPC)

    User->>UI: Ask cross-service question
    UI->>Orch: POST /api/chat/stream (SSE)
    Orch->>LLM: Plan tool calls (Cloud -> Ollama fallback)
    LLM-->>Orch: Tool calls (ListItems, GetTopSellingSkus, SearchPolicies)
    Orch-->>UI: SSE trace (llm-cloud)
    Orch->>Inv: ListItems (2.5s timeout + Circuit Breaker)
    Inv-->>Orch: Items (or UNAVAILABLE -> CB OPEN fast-fail)
    Orch-->>UI: SSE trace (spring-inventory)
    Orch->>Ins: GetTopSellingSkus
    Ins-->>Orch: Sales summary
    Orch-->>UI: SSE trace (spring-insights)
    Orch->>LLM: Synthesize answer (or partial degraded answer)
    LLM-->>Orch: Grounded response (or Pending Approval card)
    Orch-->>UI: SSE trace (llm) + done (reply)
```

### Key Features

- **True Polyglot Microservices:** Two independent Spring Boot gRPC services with isolated PostgreSQL databases (**Database-per-Service**, zero cross-database foreign keys) orchestrated by a Python FastAPI gateway.
- **Typed gRPC Contracts:** Shared Protocol Buffers definitions (`proto/inventory.proto`, `proto/insights.proto`) compiled into Java server stubs and Python client stubs at container build time.
- **Multi-Round AI Agent & Lexical Policy RAG:** Dynamic tool-calling across inventory, customer orders, top-selling SKU aggregations, and a lightweight TF-IDF operational handbook (`POL-01`..`POL-06`).
- **Human-in-the-Loop Governance:** Write operations (`propose_create_item`, `propose_restock`, `propose_order`) are staged as pending proposals and never mutate PostgreSQL until explicitly approved by the user.
- **Two-Layer Fault Tolerance:**
  - _Microservice layer:_ Per-RPC timeouts (`2.5s`), thread-safe Circuit Breakers (`CLOSED` → `OPEN` → `HALF_OPEN`), self-healing gRPC channel recreation, domain (`4xx`) vs. infrastructure (`503`) error separation, and graceful partial AI synthesis during outages.
  - _LLM inference layer:_ Zero-quota TCP cloud reachability check (`No Internet · Ollama Fallback`) and sticky per-request failover to local Ollama (`qwen2.5:3b`).
- **Real-Time Observability:** Live Server-Sent Events (`/api/chat/stream`) stream parameterized gRPC, Policy RAG, and LLM trace bars into the UI as each call completes.

---

## Requirements

- **Docker** and **Docker Compose** (v2+)
- **Cloud LLM API key** from [Google AI Studio](https://aistudio.google.com/apikey) (Gemini) or [Groq](https://console.groq.com/keys)
- **Ollama** _(optional, for local offline fallback)_ with `qwen2.5:3b` pulled
- **Python 3.11+** _(optional, only needed to run `pytest` and benchmarks locally)_

---

## Getting Started

### 1. Clone and Configure Environment

```bash
git clone https://github.com/B4Dr-L/distributed-inventory-insights.git
cd distributed-inventory-insights
cp .env.example .env
```

Edit `.env` and add your API key:

```env
LLM_API_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=your_gemini_api_key_here
LLM_MODEL=gemini-3.5-flash-lite

OLLAMA_BASE_URL=http://host.docker.internal:11434/v1
OLLAMA_MODEL=qwen2.5:3b
```

### 2. Build and Start the Stack

```bash
docker compose up --build -d
```

On first startup, both Spring Boot services automatically seed initial NovaTech Hardware data (12 products with stock movements, 8 customers across `VIP`/`REGULAR`/`AT_RISK`, and 10 orders).

### 3. Open the Application

| Interface         | URL                        | Description                                                |
| ----------------- | -------------------------- | ---------------------------------------------------------- |
| **Web Workspace** | http://localhost:3000      | Chat workspace, live SSE activity trace, and data explorer |
| **REST API Docs** | http://localhost:8000/docs | Interactive FastAPI Swagger documentation                  |

To stop all containers and clear database volumes:

```bash
docker compose down -v
```

---

## Fault Tolerance

1. **Microservice Outage:**

   ```bash
   docker stop spring-inventory
   ```

   - The UI detects the outage (`Inventory Down`) and the Circuit Breaker trips to `OPEN` after 3 failed calls (fast-failing in ~2 ms).
   - Queries spanning both domains still return live data from `spring-insights` alongside a partial-response notice.
   - Running `docker start spring-inventory` triggers automatic `HALF_OPEN` → `CLOSED` recovery.

2. **Cloud LLM → Ollama Failover:**
   - When the cloud provider is unreachable (no internet) or returns an error, the orchestrator flags **`No Internet · Ollama Fallback`** and routes requests to local Ollama (`qwen2.5:3b`).

---

## Tests & Benchmarks

Create a virtual environment and install test/benchmark dependencies:

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\pip install -r requirements-dev.txt
# Linux / macOS:
# ./.venv/bin/pip install -r requirements-dev.txt
```

### Automated Test Suite (`pytest`)

```bash
.\.venv\Scripts\pytest -v
```

Runs 17 unit, integration, and fault-tolerance tests covering Circuit Breaker state transitions, `404` domain error isolation, outage degradation and recovery, Inventory/Insights gRPC CRUD, negative-stock protection (`409`), Policy RAG, SSE streaming, Human-in-the-Loop approvals, and Nginx proxying.

### Performance & Resilience Benchmarks

```bash
.\.venv\Scripts\python benchmarks/run_benchmarks.py
```

Generates CSV datasets, `benchmarks/results/SUMMARY.md`, and 3 charts in `benchmarks/results/`:

- **Concurrency Scaling (`1..50` clients):** 0.0% error rate, peak **148.1 req/s** (`Inventory`) and **147.5 req/s** (`Insights`), single-client latency **8.6–12.8 ms**.
- **Component Latency Breakdown:** Policy RAG **0.10 ms**, gRPC **~6.6 ms**, Cloud Gemini **1,926 ms**, Local Ollama **19,400 ms**.
- **Real Outage Circuit Breaker Fast-Fail:** Pre-breaker failure **170.7 ms** (P95 **504.3 ms**) → Circuit Breaker `OPEN` fast-fail **2.02 ms** (**84×** faster).

<details>
<summary>View benchmark charts</summary>

![Concurrency scaling benchmark](benchmarks/results/chart_1_concurrency.png)
![Component latency breakdown](benchmarks/results/chart_2_latency_breakdown.png)
![Circuit breaker fault tolerance comparison](benchmarks/results/chart_3_circuit_breaker.png)

</details>

---

## Project Structure

```text
distributed-inventory-insights/
├── proto/                         # Shared gRPC contracts (inventory.proto, insights.proto)
├── spring-inventory/              # Java 17 Spring Boot Inventory gRPC microservice
├── spring-insights/               # Java 17 Spring Boot Customer & Orders gRPC microservice
├── fastapi-orchestrator/          # Python FastAPI gateway, Circuit Breaker, RAG, LLM agent & SSE
│   └── app/
│       ├── resilience.py          # CircuitBreaker, ChaosController, TraceEntry
│       ├── grpc_clients.py        # Resilient gRPC gateway & sequential order helper
│       ├── policies.py            # Lightweight TF-IDF Policy RAG (POL-01..06)
│       ├── llm_agent.py           # Tool-calling loop, Cloud->Ollama failover, approval store
│       └── schemas.py             # Pydantic REST request schemas
├── frontend/                      # React + Vite + Tailwind workspace & Nginx reverse proxy
├── assets/screenshots/            # Application screenshots used in README
├── tests/                         # Pytest functional, integration, and fault-tolerance suites
├── benchmarks/                    # Async load/latency benchmark script + CSVs & PNG charts
├── docker-compose.yml             # Full 6-container deployment stack
├── .env.example                   # Environment template (Gemini / Groq / Ollama)
└── requirements-dev.txt           # Local test & benchmark dependencies
```

---

## Troubleshooting

| Symptom | Likely Cause & Fix |
| --- | --- |
| First `docker compose up --build` takes several minutes | Maven downloads Java dependencies and compiles `.proto` stubs once; subsequent builds use Docker layer cache. |
| Header stays on `No Internet · Ollama Fallback` | Check that `.env` contains a valid `LLM_API_KEY` and the host has internet access, then restart `fastapi-orchestrator`. |
| Local Ollama fallback returns a connection error | Ensure Ollama is running on the host (`ollama serve`) and the model is pulled (`ollama pull qwen2.5:3b`). |
| Port binding error on startup (`3000`, `8000`, `5433`, `5434`) | Stop the conflicting local process or remap the host port in `docker-compose.yml`. |

---

## Acknowledgments

Built with open-source tooling including [Spring Boot](https://spring.io/projects/spring-boot), [FastAPI](https://fastapi.tiangolo.com/), [gRPC](https://grpc.io/), [PostgreSQL](https://www.postgresql.org/), [React](https://react.dev/), [Tailwind CSS](https://tailwindcss.com/), [Nginx](https://nginx.org/), and [Ollama](https://ollama.com/), powered by Google Gemini for primary tool-calling inference.
