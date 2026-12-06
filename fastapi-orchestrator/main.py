import os
import sys
from fastapi import FastAPI

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "generated"))

app = FastAPI(title="Distributed Inventory & Customer Insights Orchestrator")

INVENTORY_GRPC_ADDR = os.getenv("INVENTORY_GRPC_ADDR", "localhost:9090")
INSIGHTS_GRPC_ADDR = os.getenv("INSIGHTS_GRPC_ADDR", "localhost:9091")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "fastapi-orchestrator",
        "targets": {
            "inventory": INVENTORY_GRPC_ADDR,
            "insights": INSIGHTS_GRPC_ADDR,
        },
    }
