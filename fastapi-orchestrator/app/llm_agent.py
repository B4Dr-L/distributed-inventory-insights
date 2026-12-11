from __future__ import annotations

import json
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse

from openai import OpenAI

from app.grpc_clients import GrpcGateway
from app.policies import PolicyKnowledgeBase
from app.resilience import DownstreamDomainError, ServiceUnavailableError, TraceEntry

SYSTEM_PROMPT = """You are the NovaTech Hardware Distributed Inventory & Customer Insights Assistant.
You have tools connected to two independent gRPC microservices (spring-inventory and spring-insights) plus a NovaTech Policy Knowledge Base.

Rules:
1. Always call the relevant tools to fetch live numbers before answering; never invent SKUs, stock counts, customer names, or revenue.
2. When a question combines stock, customers/sales, and company rules, call multiple tools and synthesize a clear, concise answer (bullet points or compact tables work well).
3. For any write request (creating a new product, restocking/adjusting inventory, or creating an order), call propose_create_item, propose_restock, or propose_order — never claim the database has already changed before the user clicks Approve.
4. DEGRADED MODE: If any tool returns {"error": "service_unavailable", ...}, do NOT fabricate data from that service. Answer using the healthy services and policies, and explicitly state which service is currently unavailable.
"""

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_inventory_items",
            "description": "List hardware products from spring-inventory. Can filter to low-stock items only or by category (Monitors, Laptops, Accessories, Storage, Peripherals).",
            "parameters": {
                "type": "object",
                "properties": {
                    "low_stock_only": {"type": "boolean", "description": "Set true to return only items at or below their reorder threshold."},
                    "category": {"type": "string", "description": "Optional category filter."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_item_by_sku",
            "description": "Fetch full details and current stock level for a single SKU from spring-inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sku": {"type": "string", "description": "Product SKU, e.g. NV-HUB-USBC9."},
                },
                "required": ["sku"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_movements",
            "description": "Fetch recent stock restock, sale, and adjustment history for a SKU from spring-inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sku": {"type": "string", "description": "Product SKU, e.g. NV-MON-4K27."},
                },
                "required": ["sku"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_customers",
            "description": "List customers from spring-insights. Optionally filter by segment: VIP, REGULAR, or AT_RISK.",
            "parameters": {
                "type": "object",
                "properties": {
                    "segment": {"type": "string", "description": "Optional segment filter: VIP, REGULAR, or AT_RISK."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_orders",
            "description": "Fetch order history (statuses, totals, and SKUs bought) for a specific customer_id from spring-insights.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "integer", "description": "Numeric customer ID."},
                },
                "required": ["customer_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_selling_skus",
            "description": "Get the top-selling SKUs ranked by total units sold and revenue from spring-insights.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max number of SKUs to return (default 5)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_policies",
            "description": "Search NovaTech's operational handbook (VIP stockout SLA, restock rules, AT_RISK retention vouchers, bulk discounts, warranty/RMA).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Natural-language search query, e.g. 'VIP stockout policy' or 'restock threshold'."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_restock",
            "description": "Create a human-in-the-loop approval proposal to adjust stock for a SKU. Does not mutate the database until approved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sku": {"type": "string", "description": "Product SKU to restock or adjust."},
                    "delta": {"type": "integer", "description": "Quantity change (positive to restock, negative to deduct)."},
                    "reason": {"type": "string", "description": "Reason such as RESTOCK or ADJUSTMENT."},
                },
                "required": ["sku", "delta"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_create_item",
            "description": "Create a human-in-the-loop approval proposal to add a new product SKU to spring-inventory. Does not mutate the database until approved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sku": {"type": "string", "description": "Unique product SKU, e.g. NV-DOCK-TB4."},
                    "name": {"type": "string", "description": "Product display name."},
                    "category": {"type": "string", "description": "Category such as Monitors, Laptops, Accessories, Storage, or Peripherals."},
                    "unit_price": {"type": "number", "description": "Unit price in USD."},
                    "stock_quantity": {"type": "integer", "description": "Initial stock quantity."},
                    "reorder_threshold": {"type": "integer", "description": "Low-stock alert threshold (default 5)."},
                },
                "required": ["sku", "name", "category", "unit_price", "stock_quantity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_order",
            "description": "Create a human-in-the-loop approval proposal to place a new customer order (deducts stock then records order once approved).",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "integer", "description": "Customer ID placing the order."},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "item_sku": {"type": "string"},
                                "quantity": {"type": "integer"},
                            },
                            "required": ["item_sku", "quantity"],
                        },
                        "description": "List of SKUs and quantities to order.",
                    },
                },
                "required": ["customer_id", "items"],
            },
        },
    },
]


class PendingActionStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._actions: dict[str, dict] = {}

    def create(self, action_type: str, summary: str, payload: dict) -> dict:
        action_id = f"act_{uuid.uuid4().hex[:8]}"
        record = {
            "action_id": action_id,
            "action_type": action_type,
            "status": "PENDING",
            "summary": summary,
            "payload": payload,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._actions[action_id] = record
        return dict(record)

    def get(self, action_id: str) -> dict | None:
        with self._lock:
            item = self._actions.get(action_id)
            return dict(item) if item else None

    def update_status(self, action_id: str, status: str, result: Any = None) -> dict | None:
        with self._lock:
            item = self._actions.get(action_id)
            if not item:
                return None
            item["status"] = status
            if result is not None:
                item["result"] = result
            return dict(item)

    def list_pending(self) -> list[dict]:
        with self._lock:
            return [dict(a) for a in self._actions.values() if a["status"] == "PENDING"]


class LlmOrchestrator:
    def __init__(self, gateway: GrpcGateway, policies: PolicyKnowledgeBase, actions: PendingActionStore):
        self.gateway = gateway
        self.policies = policies
        self.actions = actions

        self.cloud_base_url = os.getenv("LLM_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
        self.cloud_api_key = os.getenv("LLM_API_KEY", "").strip()
        self.cloud_model = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")

        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434/v1")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

        self._reachability_cache: tuple[float, bool] | None = None

    def _is_cloud_reachable(self) -> bool:
        now = time.monotonic()
        if self._reachability_cache and (now - self._reachability_cache[0]) < 10.0:
            return self._reachability_cache[1]

        # quick TCP probe against the cloud host (uses zero API quota)
        parsed = urlparse(self.cloud_base_url)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            with socket.create_connection((host, port), timeout=1.5):
                reachable = True
        except OSError:
            reachable = False

        self._reachability_cache = (now, reachable)
        return reachable

    def llm_config_status(self) -> dict:
        cloud_configured = bool(self.cloud_api_key) and self.cloud_api_key != "your_gemini_api_key_here"
        cloud_reachable = self._is_cloud_reachable() if cloud_configured else False
        return {
            "cloud_configured": cloud_configured,
            "cloud_reachable": cloud_reachable,
            "cloud_model": self.cloud_model,
            "cloud_chaos_outage": self.gateway.chaos.is_outage_enabled("llm-cloud"),
            "ollama_model": self.ollama_model,
            "ollama_base_url": self.ollama_base_url,
        }

    def _call_completion(
        self,
        messages: list[dict],
        traces: list[TraceEntry],
        force_ollama: bool = False,
        prior_failover_reason: str | None = None,
        on_event: Callable[[dict], None] | None = None,
    ) -> tuple[Any, dict]:
        def emit(event: dict) -> None:
            if on_event:
                on_event(event)

        cloud_configured = bool(self.cloud_api_key) and self.cloud_api_key != "your_gemini_api_key_here"
        cloud_blocked = self.gateway.chaos.is_outage_enabled("llm-cloud")
        failover_reason: str | None = prior_failover_reason

        # try primary cloud provider unless already failed over, chaos is active, or key is missing
        if not force_ollama and cloud_configured and not cloud_blocked:
            emit({"type": "status", "label": f"Calling {self.cloud_model}..."})
            start = time.perf_counter()
            try:
                client = OpenAI(
                    base_url=self.cloud_base_url,
                    api_key=self.cloud_api_key,
                    timeout=20.0,
                    max_retries=0,
                )
                completion = client.chat.completions.create(
                    model=self.cloud_model,
                    messages=messages,
                    tools=TOOLS_SCHEMA,
                    tool_choice="auto",
                    temperature=0.2,
                )
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                trace = TraceEntry(
                    service="llm-cloud",
                    method=f"ChatCompletion/{self.cloud_model}",
                    protocol="HTTPS",
                    status="OK",
                    latency_ms=latency_ms,
                )
                traces.append(trace)
                emit({"type": "trace", "entry": trace.to_dict()})
                return completion, {
                    "provider": "cloud",
                    "model": self.cloud_model,
                    "failover_used": False,
                    "failover_reason": None,
                }
            except Exception as exc:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                failover_reason = f"Cloud LLM error: {type(exc).__name__}: {str(exc)[:140]}"
                trace = TraceEntry(
                    service="llm-cloud",
                    method=f"ChatCompletion/{self.cloud_model}",
                    protocol="HTTPS",
                    status="FAILOVER",
                    latency_ms=latency_ms,
                    error=failover_reason,
                )
                traces.append(trace)
                emit({"type": "trace", "entry": trace.to_dict()})
        elif not force_ollama:
            failover_reason = (
                "Simulated chaos outage active for llm-cloud"
                if cloud_blocked
                else "Cloud LLM_API_KEY not configured"
            )
            trace = TraceEntry(
                service="llm-cloud",
                method=f"ChatCompletion/{self.cloud_model}",
                protocol="HTTPS",
                status="CHAOS_OUTAGE" if cloud_blocked else "SKIPPED",
                latency_ms=0.0,
                error=failover_reason,
            )
            traces.append(trace)
            emit({"type": "trace", "entry": trace.to_dict()})

        # automatic failover to local Ollama
        emit({"type": "status", "label": f"Failing over to local Ollama ({self.ollama_model})..."})
        start = time.perf_counter()
        try:
            ollama_messages = []
            for m in messages:
                if m.get("role") == "assistant" and m.get("tool_calls"):
                    ollama_messages.append(
                        {
                            "role": "assistant",
                            "content": m.get("content") or "",
                            "tool_calls": [
                                {"id": tc["id"], "type": "function", "function": tc["function"]}
                                for tc in m["tool_calls"]
                            ],
                        }
                    )
                else:
                    ollama_messages.append(m)

            ollama_client = OpenAI(
                base_url=self.ollama_base_url,
                api_key="ollama",
                timeout=90.0,
                max_retries=0,
            )
            completion = ollama_client.chat.completions.create(
                model=self.ollama_model,
                messages=ollama_messages,
                tools=TOOLS_SCHEMA,
                tool_choice="auto",
                temperature=0.2,
            )
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            trace = TraceEntry(
                service="llm-ollama",
                method=f"ChatCompletion/{self.ollama_model}",
                protocol="HTTP",
                status="OK",
                latency_ms=latency_ms,
            )
            traces.append(trace)
            emit({"type": "trace", "entry": trace.to_dict()})
            return completion, {
                "provider": "ollama",
                "model": self.ollama_model,
                "failover_used": True,
                "failover_reason": failover_reason,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            err = f"Ollama fallback failed: {type(exc).__name__}: {str(exc)[:140]}"
            trace = TraceEntry(
                service="llm-ollama",
                method=f"ChatCompletion/{self.ollama_model}",
                protocol="HTTP",
                status="UNAVAILABLE",
                latency_ms=latency_ms,
                error=err,
            )
            traces.append(trace)
            emit({"type": "trace", "entry": trace.to_dict()})
            raise ServiceUnavailableError(
                service="llm",
                reason=f"Both Cloud LLM ({failover_reason}) and Ollama fallback failed ({err})",
                status_tag="LLM_UNAVAILABLE",
                trace=trace,
            ) from exc

    def _run_tool(
        self,
        name: str,
        args: dict[str, Any],
        traces: list[TraceEntry],
        degraded_services: set[str],
        pending_actions: list[dict],
        on_event: Callable[[dict], None] | None = None,
    ) -> Any:
        def record_trace(trace: TraceEntry) -> None:
            traces.append(trace)
            if on_event:
                on_event({"type": "trace", "entry": trace.to_dict()})

        if on_event:
            on_event({"type": "status", "label": f"Running {name}..."})

        try:
            if name == "list_inventory_items":
                data, trace = self.gateway.list_items(
                    low_stock_only=bool(args.get("low_stock_only", False)),
                    category=str(args.get("category", "") or ""),
                )
                record_trace(trace)
                return {"items": data, "count": len(data)}

            if name == "get_item_by_sku":
                data, trace = self.gateway.get_item_by_sku(str(args["sku"]))
                record_trace(trace)
                return data

            if name == "get_stock_movements":
                data, trace = self.gateway.get_stock_movements(str(args["sku"]))
                record_trace(trace)
                return {"movements": data, "count": len(data)}

            if name == "list_customers":
                data, trace = self.gateway.list_customers(segment=str(args.get("segment", "") or ""))
                record_trace(trace)
                return {"customers": data, "count": len(data)}

            if name == "get_customer_orders":
                data, trace = self.gateway.get_customer_orders(int(args["customer_id"]))
                record_trace(trace)
                return {"orders": data, "count": len(data)}

            if name == "get_top_selling_skus":
                data, trace = self.gateway.get_top_selling_skus(limit=int(args.get("limit", 5)))
                record_trace(trace)
                return {"top_selling_skus": data}

            if name == "search_policies":
                data, trace = self.policies.search(str(args.get("query", "")))
                record_trace(trace)
                return {"policies": data}

            if name == "propose_restock":
                sku = str(args["sku"]).strip().upper()
                delta = int(args["delta"])
                reason = str(args.get("reason", "RESTOCK") or "RESTOCK").upper()
                current_stock = None
                item_name = sku
                try:
                    item, t_item = self.gateway.get_item_by_sku(sku)
                    record_trace(t_item)
                    current_stock = item["stock_quantity"]
                    item_name = item["name"]
                except ServiceUnavailableError as exc:
                    if exc.trace:
                        record_trace(exc.trace)
                    degraded_services.add(exc.service)

                sign = "+" if delta > 0 else ""
                stock_note = (
                    f" ({current_stock} -> {current_stock + delta} units)"
                    if current_stock is not None
                    else ""
                )
                summary = f"Adjust stock for {sku} ({item_name}) by {sign}{delta} units [{reason}]{stock_note}"
                action = self.actions.create(
                    action_type="RESTOCK",
                    summary=summary,
                    payload={"sku": sku, "delta": delta, "reason": reason, "current_stock": current_stock},
                )
                pending_actions.append(action)
                return {"proposed_action": action, "status": "AWAITING_USER_APPROVAL"}

            if name == "propose_create_item":
                sku = str(args["sku"]).strip().upper()
                item_name = str(args["name"]).strip()
                category = str(args["category"]).strip()
                unit_price = round(float(args["unit_price"]), 2)
                stock_quantity = int(args["stock_quantity"])
                reorder_threshold = int(args.get("reorder_threshold", 5))

                summary = (
                    f"Create item {sku} ({item_name}) · {category} · "
                    f"${unit_price:.2f} · initial stock {stock_quantity} (threshold {reorder_threshold})"
                )
                action = self.actions.create(
                    action_type="CREATE_ITEM",
                    summary=summary,
                    payload={
                        "sku": sku,
                        "name": item_name,
                        "category": category,
                        "unit_price": unit_price,
                        "stock_quantity": stock_quantity,
                        "reorder_threshold": reorder_threshold,
                    },
                )
                pending_actions.append(action)
                return {"proposed_action": action, "status": "AWAITING_USER_APPROVAL"}

            if name == "propose_order":
                customer_id = int(args["customer_id"])
                items = [
                    {"item_sku": str(i["item_sku"]).strip().upper(), "quantity": int(i["quantity"])}
                    for i in args.get("items", [])
                ]
                customer_name = f"Customer #{customer_id}"
                try:
                    cust, t_cust = self.gateway.get_customer(customer_id)
                    record_trace(t_cust)
                    customer_name = cust["full_name"]
                except ServiceUnavailableError as exc:
                    if exc.trace:
                        record_trace(exc.trace)
                    degraded_services.add(exc.service)

                items_text = ", ".join(f"{i['quantity']}x {i['item_sku']}" for i in items)
                summary = f"Place order for {customer_name} (ID {customer_id}): {items_text}"
                action = self.actions.create(
                    action_type="CREATE_ORDER",
                    summary=summary,
                    payload={"customer_id": customer_id, "items": items, "customer_name": customer_name},
                )
                pending_actions.append(action)
                return {"proposed_action": action, "status": "AWAITING_USER_APPROVAL"}

            return {"error": f"Unknown tool: {name}"}

        except ServiceUnavailableError as exc:
            if exc.trace:
                record_trace(exc.trace)
            degraded_services.add(exc.service)
            return {
                "error": "service_unavailable",
                "service": exc.service,
                "status_tag": exc.status_tag,
                "detail": exc.reason,
            }
        except DownstreamDomainError as exc:
            if exc.trace:
                record_trace(exc.trace)
            return {"error": exc.grpc_code.lower(), "service": exc.service, "detail": exc.detail}
        except (KeyError, ValueError, TypeError) as exc:
            return {"error": "invalid_tool_arguments", "detail": str(exc)}

    def chat(
        self,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        on_event: Callable[[dict], None] | None = None,
    ) -> dict:
        traces: list[TraceEntry] = []
        degraded_services: set[str] = set()
        pending_actions: list[dict] = []

        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in (history or [])[-6:]:
            role = turn.get("role")
            content = turn.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_message})

        llm_meta: dict[str, Any] = {}
        final_reply = ""
        force_ollama = False
        failover_reason: str | None = None

        # allow up to 4 tool-calling rounds before forcing a final answer
        for _ in range(4):
            completion, llm_meta = self._call_completion(
                messages,
                traces,
                force_ollama=force_ollama,
                prior_failover_reason=failover_reason,
                on_event=on_event,
            )
            # stay on Ollama for the remaining rounds of this request once failover happens
            if llm_meta.get("provider") == "ollama":
                force_ollama = True
                failover_reason = llm_meta.get("failover_reason")

            msg = completion.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None) or []

            if not tool_calls:
                final_reply = (msg.content or "").strip()
                break

            # preserve provider fields (e.g. Gemini thought_signature) on tool_calls
            messages.append(msg.model_dump(exclude_none=True))

            for tc in tool_calls:
                try:
                    parsed_args = json.loads(tc.function.arguments or "{}")
                    if not isinstance(parsed_args, dict):
                        parsed_args = {}
                except json.JSONDecodeError:
                    parsed_args = {}

                result = self._run_tool(
                    tc.function.name,
                    parsed_args,
                    traces,
                    degraded_services,
                    pending_actions,
                    on_event=on_event,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result),
                    }
                )

        if not final_reply:
            final_reply = "I gathered the requested service data but could not format a final summary. Please try rephrasing."

        return {
            "reply": final_reply,
            "llm": llm_meta,
            "degraded": bool(degraded_services),
            "degraded_services": sorted(degraded_services),
            "pending_actions": pending_actions,
            "trace": [t.to_dict() for t in traces],
        }

    def approve_action(self, action_id: str) -> dict:
        action = self.actions.get(action_id)
        if not action:
            raise DownstreamDomainError("fastapi-orchestrator", "NOT_FOUND", f"Action not found: {action_id}", 404)
        if action["status"] != "PENDING":
            raise DownstreamDomainError(
                "fastapi-orchestrator",
                "FAILED_PRECONDITION",
                f"Action {action_id} is already {action['status']}",
                409,
            )

        payload = action["payload"]
        if action["action_type"] == "RESTOCK":
            item, trace = self.gateway.adjust_stock(
                sku=payload["sku"],
                delta=int(payload["delta"]),
                reason=payload.get("reason", "RESTOCK"),
            )
            updated = self.actions.update_status(action_id, "APPROVED", result=item)
            return {"action": updated, "data": item, "trace": [trace.to_dict()]}

        if action["action_type"] == "CREATE_ITEM":
            item, trace = self.gateway.create_item(
                sku=payload["sku"],
                name=payload["name"],
                category=payload["category"],
                unit_price=float(payload["unit_price"]),
                stock_quantity=int(payload["stock_quantity"]),
                reorder_threshold=int(payload["reorder_threshold"]),
            )
            updated = self.actions.update_status(action_id, "APPROVED", result=item)
            return {"action": updated, "data": item, "trace": [trace.to_dict()]}

        if action["action_type"] == "CREATE_ORDER":
            order, traces = self.gateway.place_order_sequential(
                customer_id=int(payload["customer_id"]),
                items=payload["items"],
                deduct_stock=True,
            )
            updated = self.actions.update_status(action_id, "APPROVED", result=order)
            return {"action": updated, "data": order, "trace": [t.to_dict() for t in traces]}

        raise DownstreamDomainError(
            "fastapi-orchestrator",
            "INVALID_ARGUMENT",
            f"Unsupported action_type: {action['action_type']}",
            400,
        )

    def reject_action(self, action_id: str) -> dict:
        action = self.actions.get(action_id)
        if not action:
            raise DownstreamDomainError("fastapi-orchestrator", "NOT_FOUND", f"Action not found: {action_id}", 404)
        if action["status"] != "PENDING":
            raise DownstreamDomainError(
                "fastapi-orchestrator",
                "FAILED_PRECONDITION",
                f"Action {action_id} is already {action['status']}",
                409,
            )
        updated = self.actions.update_status(action_id, "REJECTED")
        return {"action": updated}
