from __future__ import annotations

import time

import httpx

from app.resilience import CircuitBreaker


def test_circuit_breaker_unit_lifecycle():
    cb = CircuitBreaker("test-service", failure_threshold=3, recovery_timeout=0.15)
    assert cb.snapshot()["state"] == "CLOSED"
    assert cb.allow_request() is True

    cb.record_failure("err 1")
    cb.record_failure("err 2")
    assert cb.snapshot()["state"] == "CLOSED"

    cb.record_failure("err 3")
    assert cb.snapshot()["state"] == "OPEN"
    assert cb.allow_request() is False

    # after recovery_timeout, breaker transitions to HALF_OPEN for a probe
    time.sleep(0.2)
    assert cb.allow_request() is True
    assert cb.snapshot()["state"] == "HALF_OPEN"

    cb.record_success()
    assert cb.snapshot()["state"] == "CLOSED"
    assert cb.snapshot()["failure_count"] == 0


def test_circuit_breaker_reopens_if_half_open_probe_fails():
    cb = CircuitBreaker("test-service", failure_threshold=2, recovery_timeout=0.1)
    cb.record_failure("e1")
    cb.record_failure("e2")
    assert cb.snapshot()["state"] == "OPEN"

    time.sleep(0.15)
    assert cb.allow_request() is True
    assert cb.snapshot()["state"] == "HALF_OPEN"

    cb.record_failure("probe failed")
    assert cb.snapshot()["state"] == "OPEN"
    assert cb.allow_request() is False


def test_domain_404_does_not_trip_circuit_breaker(api_client: httpx.Client, reset_chaos):
    for _ in range(4):
        res = api_client.get("/api/inventory/items/UNKNOWN-SKU-404")
        assert res.status_code == 404

    status = api_client.get("/api/system/status").json()
    inv_cb = status["services"]["spring-inventory"]["circuit_breaker"]
    assert inv_cb["state"] == "CLOSED"
    assert inv_cb["failure_count"] == 0


def test_chaos_outage_trips_circuit_breaker_and_recovers(api_client: httpx.Client, reset_chaos):
    toggle = api_client.post("/api/chaos/spring-inventory", json={"enabled": True})
    assert toggle.status_code == 200

    # 3 consecutive failures should trip the circuit breaker to OPEN
    for _ in range(3):
        r = api_client.get("/api/inventory/items")
        assert r.status_code == 503

    degraded = api_client.get("/api/system/status").json()
    assert degraded["overall_status"] == "DEGRADED"
    assert degraded["services"]["spring-inventory"]["status"] == "DOWN"
    assert degraded["services"]["spring-inventory"]["circuit_breaker"]["state"] == "OPEN"
    assert degraded["services"]["spring-insights"]["status"] == "UP"

    # disabling chaos resets the breaker and restores HEALTHY state
    restore = api_client.post("/api/chaos/spring-inventory", json={"enabled": False})
    assert restore.status_code == 200
    recovered = api_client.get("/api/system/status").json()
    assert recovered["overall_status"] == "HEALTHY"
    assert recovered["services"]["spring-inventory"]["circuit_breaker"]["state"] == "CLOSED"


def test_ai_chat_graceful_degradation_during_inventory_outage(api_client: httpx.Client, reset_chaos):
    first_vip_name = api_client.get("/api/insights/customers", params={"segment": "VIP"}).json()["data"][0]["full_name"].split()[0]
    api_client.post("/api/chaos/spring-inventory", json={"enabled": True})

    res = api_client.post(
        "/api/chat",
        json={"message": "Summarize our VIP customers and list any current low-stock items."},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["degraded"] is True
    assert "spring-inventory" in body["degraded_services"]
    assert first_vip_name in body["reply"]
    assert any(
        t["service"] == "spring-inventory" and t["status"] in ("CHAOS_OUTAGE", "CIRCUIT_OPEN")
        for t in body["trace"]
    )
