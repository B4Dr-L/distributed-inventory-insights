from __future__ import annotations

import json
import os

import httpx

FRONTEND_URL = os.getenv("TEST_FRONTEND_URL", "http://localhost:3000")


def test_health_endpoint(api_client: httpx.Client):
    res = api_client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "spring-inventory" in body["targets"]
    assert "spring-insights" in body["targets"]


def test_system_status_healthy_and_kpis(api_client: httpx.Client):
    res = api_client.get("/api/system/status")
    assert res.status_code == 200
    body = res.json()
    assert body["overall_status"] == "HEALTHY"
    assert body["services"]["spring-inventory"]["status"] == "UP"
    assert body["services"]["spring-insights"]["status"] == "UP"

    # cross-check KPIs against live service counts instead of hardcoding seed numbers
    items = api_client.get("/api/inventory/items").json()["data"]
    vips = api_client.get("/api/insights/customers", params={"segment": "VIP"}).json()["data"]
    at_risk = api_client.get("/api/insights/customers", params={"segment": "AT_RISK"}).json()["data"]

    assert body["kpis"]["total_skus"] == len(items) > 0
    assert body["kpis"]["vip_customers"] == len(vips) >= 1
    assert body["kpis"]["at_risk_customers"] == len(at_risk) >= 1
    assert len(body["trace"]) == 2


def test_inventory_list_and_filters(api_client: httpx.Client):
    all_res = api_client.get("/api/inventory/items")
    assert all_res.status_code == 200
    all_body = all_res.json()
    assert all_body["count"] > 0
    assert all_body["trace"][0]["protocol"] == "gRPC"

    low_res = api_client.get("/api/inventory/items", params={"low_stock_only": "true"})
    assert low_res.status_code == 200
    low_items = low_res.json()["data"]
    assert all(item["is_low_stock"] is True for item in low_items)

    sample_category = all_body["data"][0]["category"]
    cat_res = api_client.get("/api/inventory/items", params={"category": sample_category})
    assert cat_res.status_code == 200
    filtered = cat_res.json()["data"]
    assert len(filtered) >= 1
    assert all(item["category"] == sample_category for item in filtered)


def test_inventory_get_sku_and_movements(api_client: httpx.Client):
    first = api_client.get("/api/inventory/items").json()["data"][0]
    sku = first["sku"]

    item_res = api_client.get(f"/api/inventory/items/{sku}")
    assert item_res.status_code == 200
    item = item_res.json()["data"]
    assert item["sku"] == sku
    assert item["unit_price"] == first["unit_price"]

    mov_res = api_client.get(f"/api/inventory/items/{sku}/movements")
    assert mov_res.status_code == 200
    assert isinstance(mov_res.json()["data"], list)


def test_inventory_unknown_sku_returns_404(api_client: httpx.Client):
    res = api_client.get("/api/inventory/items/NO-SUCH-SKU-999")
    assert res.status_code == 404
    assert res.json()["error"] == "not_found"


def test_inventory_adjust_stock_roundtrip_and_negative_guard(api_client: httpx.Client):
    first = api_client.get("/api/inventory/items").json()["data"][0]
    sku = first["sku"]
    before = first["stock_quantity"]

    # insufficient stock should be rejected with 409 FAILED_PRECONDITION
    bad = api_client.post(f"/api/inventory/items/{sku}/adjust", json={"delta": -(before + 500), "reason": "SALE"})
    assert bad.status_code == 409
    assert bad.json()["error"] == "failed_precondition"

    # adjust +5 then revert -5 so stock remains unchanged
    inc = api_client.post(f"/api/inventory/items/{sku}/adjust", json={"delta": 5, "reason": "ADJUSTMENT"})
    assert inc.status_code == 200
    assert inc.json()["data"]["stock_quantity"] == before + 5

    dec = api_client.post(f"/api/inventory/items/{sku}/adjust", json={"delta": -5, "reason": "ADJUSTMENT"})
    assert dec.status_code == 200
    assert dec.json()["data"]["stock_quantity"] == before


def test_insights_customers_orders_and_top_selling(api_client: httpx.Client):
    vips = api_client.get("/api/insights/customers", params={"segment": "VIP"})
    assert vips.status_code == 200
    vip_list = vips.json()["data"]
    assert len(vip_list) >= 1
    assert all(c["segment"] == "VIP" for c in vip_list)

    first_id = vip_list[0]["id"]
    orders = api_client.get(f"/api/insights/customers/{first_id}/orders")
    assert orders.status_code == 200
    assert isinstance(orders.json()["data"], list)

    top = api_client.get("/api/insights/top-selling", params={"limit": 3})
    assert top.status_code == 200
    top_skus = top.json()["data"]
    assert 1 <= len(top_skus) <= 3
    if len(top_skus) >= 2:
        assert top_skus[0]["total_units_sold"] >= top_skus[1]["total_units_sold"]


def test_policy_rag_search(api_client: httpx.Client):
    res = api_client.get("/api/policies/search", params={"q": "VIP stockout express shipping credit", "top_k": 2})
    assert res.status_code == 200
    body = res.json()
    assert body["data"][0]["id"] == "POL-01"
    assert body["trace"][0]["protocol"] == "Local-RAG"


def test_ai_chat_multi_service_and_policy_rag(api_client: httpx.Client):
    res = api_client.post(
        "/api/chat",
        json={"message": "Which items are low on stock, which are top sellers, and what is our VIP stockout policy?"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["degraded"] is False
    assert len(body["reply"]) > 50

    services_called = {t["service"] for t in body["trace"]}
    assert "spring-inventory" in services_called
    assert "policy-rag" in services_called
    assert body["llm"]["provider"] in ("cloud", "ollama")


def test_ai_chat_sse_stream_emits_live_events(api_client: httpx.Client):
    first_vip_name = api_client.get("/api/insights/customers", params={"segment": "VIP"}).json()["data"][0]["full_name"].split()[0]

    events = []
    with api_client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "List our VIP customers."},
    ) as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    event_types = [e["type"] for e in events]
    assert "status" in event_types
    assert "trace" in event_types
    assert event_types[-1] == "done"
    done_payload = events[-1]["payload"]
    assert first_vip_name in done_payload["reply"]


def test_human_in_the_loop_proposal_and_reject(api_client: httpx.Client):
    first = api_client.get("/api/inventory/items").json()["data"][0]
    sku = first["sku"]
    before = first["stock_quantity"]

    res = api_client.post("/api/chat", json={"message": f"Please propose restocking {sku} by 10 units."})
    assert res.status_code == 200
    pending = res.json()["pending_actions"]
    assert len(pending) >= 1
    action_id = pending[0]["action_id"]
    assert pending[0]["status"] == "PENDING"

    # database must remain untouched before approval
    mid = api_client.get(f"/api/inventory/items/{sku}").json()["data"]["stock_quantity"]
    assert mid == before

    rej = api_client.post(f"/api/actions/{action_id}/reject")
    assert rej.status_code == 200
    assert rej.json()["action"]["status"] == "REJECTED"

    # rejecting or approving a resolved action must return 409
    again = api_client.post(f"/api/actions/{action_id}/approve")
    assert again.status_code == 409


def test_frontend_nginx_proxy_reachable():
    with httpx.Client(timeout=10.0) as client:
        page = client.get(FRONTEND_URL)
        assert page.status_code == 200
        assert "NovaTech" in page.text

        proxied = client.get(f"{FRONTEND_URL}/api/system/status")
        assert proxied.status_code == 200
        assert "overall_status" in proxied.json()
