from __future__ import annotations

import json
import queue
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.grpc_clients import INSIGHTS_SERVICE, INVENTORY_SERVICE, GrpcGateway
from app.llm_agent import LlmOrchestrator, PendingActionStore
from app.policies import PolicyKnowledgeBase
from app.resilience import DownstreamDomainError, ServiceUnavailableError
from app.schemas import AdjustStockBody, ChaosToggleBody, ChatRequestBody, CreateItemBody, CreateOrderBody

gateway = GrpcGateway()
policy_kb = PolicyKnowledgeBase()
action_store = PendingActionStore()
orchestrator = LlmOrchestrator(gateway=gateway, policies=policy_kb, actions=action_store)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    gateway.close()


app = FastAPI(
    title="NovaTech Distributed Inventory & Customer Insights Gateway",
    description="REST API Gateway communicating with Spring Boot gRPC microservices with timeouts, circuit breakers, and chaos controls.",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ServiceUnavailableError)
async def service_unavailable_handler(_request: Request, exc: ServiceUnavailableError):
    return JSONResponse(
        status_code=503,
        content={
            "error": "service_unavailable",
            "service": exc.service,
            "status_tag": exc.status_tag,
            "detail": exc.reason,
            "circuit_breaker": gateway.breakers[exc.service].snapshot() if exc.service in gateway.breakers else None,
            "trace": [exc.trace.to_dict()] if exc.trace else [],
        },
    )


@app.exception_handler(DownstreamDomainError)
async def domain_error_handler(_request: Request, exc: DownstreamDomainError):
    return JSONResponse(
        status_code=exc.http_status,
        content={
            "error": exc.grpc_code.lower(),
            "service": exc.service,
            "detail": exc.detail,
            "trace": [exc.trace.to_dict()] if exc.trace else [],
        },
    )


@app.get("/health", tags=["System"])
async def health():
    return {
        "status": "ok",
        "service": "fastapi-orchestrator",
        "targets": {
            INVENTORY_SERVICE: gateway.inventory_addr,
            INSIGHTS_SERVICE: gateway.insights_addr,
        },
    }


@app.get("/api/system/status", tags=["System"])
async def system_status():
    traces = []
    kpis: dict[str, int | None] = {
        "total_skus": None,
        "low_stock_alerts": None,
        "total_customers": None,
        "vip_customers": None,
        "at_risk_customers": None,
    }
    services_health: dict[str, dict] = {}

    try:
        items, t_inv = gateway.list_items()
        traces.append(t_inv.to_dict())
        kpis["total_skus"] = len(items)
        kpis["low_stock_alerts"] = sum(1 for item in items if item["is_low_stock"])
        services_health[INVENTORY_SERVICE] = {
            "status": "UP",
            "address": gateway.inventory_addr,
            "latency_ms": t_inv.latency_ms,
            "circuit_breaker": gateway.breakers[INVENTORY_SERVICE].snapshot(),
            "chaos_outage": gateway.chaos.is_outage_enabled(INVENTORY_SERVICE),
        }
    except ServiceUnavailableError as exc:
        if exc.trace:
            traces.append(exc.trace.to_dict())
        services_health[INVENTORY_SERVICE] = {
            "status": "DOWN",
            "address": gateway.inventory_addr,
            "error": exc.reason,
            "circuit_breaker": gateway.breakers[INVENTORY_SERVICE].snapshot(),
            "chaos_outage": gateway.chaos.is_outage_enabled(INVENTORY_SERVICE),
        }

    try:
        customers, t_ins = gateway.list_customers()
        traces.append(t_ins.to_dict())
        kpis["total_customers"] = len(customers)
        kpis["vip_customers"] = sum(1 for c in customers if c["segment"] == "VIP")
        kpis["at_risk_customers"] = sum(1 for c in customers if c["segment"] == "AT_RISK")
        services_health[INSIGHTS_SERVICE] = {
            "status": "UP",
            "address": gateway.insights_addr,
            "latency_ms": t_ins.latency_ms,
            "circuit_breaker": gateway.breakers[INSIGHTS_SERVICE].snapshot(),
            "chaos_outage": gateway.chaos.is_outage_enabled(INSIGHTS_SERVICE),
        }
    except ServiceUnavailableError as exc:
        if exc.trace:
            traces.append(exc.trace.to_dict())
        services_health[INSIGHTS_SERVICE] = {
            "status": "DOWN",
            "address": gateway.insights_addr,
            "error": exc.reason,
            "circuit_breaker": gateway.breakers[INSIGHTS_SERVICE].snapshot(),
            "chaos_outage": gateway.chaos.is_outage_enabled(INSIGHTS_SERVICE),
        }

    up_count = sum(1 for s in services_health.values() if s["status"] == "UP")
    overall = "HEALTHY" if up_count == 2 else ("DEGRADED" if up_count == 1 else "DOWN")

    return {
        "overall_status": overall,
        "services": services_health,
        "llm": orchestrator.llm_config_status(),
        "chaos": gateway.chaos.snapshot(),
        "kpis": kpis,
        "trace": traces,
    }


@app.post("/api/chaos/{service}", tags=["System"])
async def toggle_chaos(service: str, body: ChaosToggleBody):
    try:
        result = gateway.chaos.set_outage(service, body.enabled)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # reset breaker when turning chaos off
    if not body.enabled and service in gateway.breakers:
        gateway.breakers[service].reset()

    return {
        **result,
        "circuit_breaker": gateway.breakers[service].snapshot() if service in gateway.breakers else None,
    }


@app.post("/api/system/circuit-breaker/{service}/reset", tags=["System"])
async def reset_circuit_breaker(service: str):
    if service not in gateway.breakers:
        raise HTTPException(status_code=404, detail=f"Unknown service: {service}")
    gateway.breakers[service].reset()
    return {"service": service, "circuit_breaker": gateway.breakers[service].snapshot()}


@app.get("/api/inventory/items", tags=["Inventory"])
async def list_inventory_items(
    low_stock_only: bool = Query(default=False, description="Only return items at or below reorder_threshold"),
    category: str = Query(default="", description="Optional category filter (e.g. Monitors, Accessories)"),
):
    items, trace = gateway.list_items(low_stock_only=low_stock_only, category=category)
    return {"data": items, "count": len(items), "trace": [trace.to_dict()]}


@app.get("/api/inventory/items/{sku}", tags=["Inventory"])
async def get_inventory_item(sku: str):
    item, trace = gateway.get_item_by_sku(sku)
    return {"data": item, "trace": [trace.to_dict()]}


@app.post("/api/inventory/items", status_code=201, tags=["Inventory"])
async def create_inventory_item(body: CreateItemBody):
    item, trace = gateway.create_item(
        sku=body.sku,
        name=body.name,
        category=body.category,
        unit_price=body.unit_price,
        stock_quantity=body.stock_quantity,
        reorder_threshold=body.reorder_threshold,
    )
    return {"data": item, "trace": [trace.to_dict()]}


@app.post("/api/inventory/items/{sku}/adjust", tags=["Inventory"])
async def adjust_inventory_stock(sku: str, body: AdjustStockBody):
    item, trace = gateway.adjust_stock(sku=sku, delta=body.delta, reason=body.reason)
    return {"data": item, "trace": [trace.to_dict()]}


@app.get("/api/inventory/items/{sku}/movements", tags=["Inventory"])
async def get_inventory_movements(sku: str):
    movements, trace = gateway.get_stock_movements(sku)
    return {"data": movements, "count": len(movements), "trace": [trace.to_dict()]}


@app.get("/api/insights/customers", tags=["Customer Insights"])
async def list_customers(
    segment: str = Query(default="", description="Optional segment filter: VIP, REGULAR, or AT_RISK"),
):
    customers, trace = gateway.list_customers(segment=segment)
    return {"data": customers, "count": len(customers), "trace": [trace.to_dict()]}


@app.get("/api/insights/customers/{customer_id}", tags=["Customer Insights"])
async def get_customer(customer_id: int):
    customer, trace = gateway.get_customer(customer_id)
    return {"data": customer, "trace": [trace.to_dict()]}


@app.get("/api/insights/customers/{customer_id}/orders", tags=["Customer Insights"])
async def get_customer_orders(customer_id: int):
    orders, trace = gateway.get_customer_orders(customer_id)
    return {"data": orders, "count": len(orders), "trace": [trace.to_dict()]}


@app.post("/api/insights/orders", status_code=201, tags=["Customer Insights"])
async def create_order(
    body: CreateOrderBody,
    deduct_stock: bool = Query(
        default=True,
        description="If true, sequentially deducts stock in spring-inventory before creating the order in spring-insights.",
    ),
):
    items_payload = [item.model_dump() for item in body.items]
    order, traces = gateway.place_order_sequential(
        customer_id=body.customer_id,
        items=items_payload,
        deduct_stock=deduct_stock,
    )
    return {"data": order, "trace": [t.to_dict() for t in traces]}


@app.get("/api/insights/top-selling", tags=["Customer Insights"])
async def get_top_selling_skus(
    limit: int = Query(default=5, ge=1, le=50, description="Number of top-selling SKUs to return"),
):
    skus, trace = gateway.get_top_selling_skus(limit=limit)
    return {"data": skus, "count": len(skus), "trace": [trace.to_dict()]}


@app.get("/api/policies/search", tags=["AI Assistant"])
async def search_policies(
    q: str = Query(..., min_length=1, description="Search NovaTech operational policies"),
    top_k: int = Query(default=3, ge=1, le=6),
):
    docs, trace = policy_kb.search(query=q, top_k=top_k)
    return {"data": docs, "count": len(docs), "trace": [trace.to_dict()]}


@app.post("/api/chat", tags=["AI Assistant"])
async def chat_with_assistant(body: ChatRequestBody):
    history = [m.model_dump() for m in body.history]
    return orchestrator.chat(user_message=body.message, history=history)


@app.post("/api/chat/stream", tags=["AI Assistant"])
async def chat_with_assistant_stream(body: ChatRequestBody):
    history = [m.model_dump() for m in body.history]
    events: queue.Queue[dict | None] = queue.Queue()

    def worker():
        try:
            result = orchestrator.chat(user_message=body.message, history=history, on_event=events.put)
            events.put({"type": "done", "payload": result})
        except ServiceUnavailableError as exc:
            events.put(
                {
                    "type": "error",
                    "detail": exc.reason,
                    "trace": [exc.trace.to_dict()] if exc.trace else [],
                }
            )
        except Exception as exc:
            events.put({"type": "error", "detail": str(exc), "trace": []})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def event_generator():
        while True:
            try:
                item = events.get(timeout=10.0)
            except queue.Empty:
                # SSE comment keeps Nginx/browser streams alive during slow local Ollama inference
                yield ": keep-alive\n\n"
                continue
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/actions/pending", tags=["AI Assistant"])
async def list_pending_actions():
    pending = action_store.list_pending()
    return {"data": pending, "count": len(pending)}


@app.post("/api/actions/{action_id}/approve", tags=["AI Assistant"])
async def approve_action(action_id: str):
    return orchestrator.approve_action(action_id)


@app.post("/api/actions/{action_id}/reject", tags=["AI Assistant"])
async def reject_action(action_id: str):
    return orchestrator.reject_action(action_id)
