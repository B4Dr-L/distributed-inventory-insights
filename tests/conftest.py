from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
import pytest

BASE_URL = os.getenv("TEST_BASE_URL", "http://localhost:8000")
FRONTEND_URL = os.getenv("TEST_FRONTEND_URL", "http://localhost:3000")

# allow direct unit-test imports from fastapi-orchestrator/app
ORCHESTRATOR_DIR = Path(__file__).resolve().parent.parent / "fastapi-orchestrator"
if str(ORCHESTRATOR_DIR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR_DIR))


@pytest.fixture(scope="session")
def api_client():
    with httpx.Client(base_url=BASE_URL, timeout=60.0) as client:
        # wait briefly for Spring Boot services to finish booting if stack just started
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                res = client.get("/api/system/status")
                if res.status_code == 200 and res.json().get("overall_status") == "HEALTHY":
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1.5)
        yield client


@pytest.fixture
def reset_chaos(api_client: httpx.Client):
    yield
    for svc in ("spring-inventory", "spring-insights", "llm-cloud"):
        api_client.post(f"/api/chaos/{svc}", json={"enabled": False})
    for svc in ("spring-inventory", "spring-insights"):
        api_client.post(f"/api/system/circuit-breaker/{svc}/reset")
