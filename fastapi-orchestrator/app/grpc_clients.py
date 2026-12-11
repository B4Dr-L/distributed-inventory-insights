from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import grpc

from app.resilience import (
    ChaosController,
    CircuitBreaker,
    DownstreamDomainError,
    ServiceUnavailableError,
    TraceEntry,
)

_ROOT_DIR = Path(__file__).resolve().parent.parent
_GENERATED_DIR = _ROOT_DIR / "generated"
if str(_GENERATED_DIR) not in sys.path:
    sys.path.insert(0, str(_GENERATED_DIR))

import inventory_pb2  # type: ignore  # noqa: E402
import inventory_pb2_grpc  # type: ignore  # noqa: E402
import insights_pb2  # type: ignore  # noqa: E402
import insights_pb2_grpc  # type: ignore  # noqa: E402

INVENTORY_SERVICE = "spring-inventory"
INSIGHTS_SERVICE = "spring-insights"

_GRPC_DOMAIN_HTTP_MAP: dict[grpc.StatusCode, int] = {
    grpc.StatusCode.INVALID_ARGUMENT: 400,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.ALREADY_EXISTS: 409,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
}

_GRPC_INFRA_CODES = {
    grpc.StatusCode.UNAVAILABLE,
    grpc.StatusCode.DEADLINE_EXCEEDED,
    grpc.StatusCode.INTERNAL,
    grpc.StatusCode.RESOURCE_EXHAUSTED,
    grpc.StatusCode.UNKNOWN,
}


class GrpcGateway:
    def __init__(
        self,
        inventory_addr: str | None = None,
        insights_addr: str | None = None,
        rpc_timeout_sec: float = 2.5,
        failure_threshold: int = 3,
        recovery_timeout_sec: float = 15.0,
    ):
        self.inventory_addr = inventory_addr or os.getenv("INVENTORY_GRPC_ADDR", "localhost:9090")
        self.insights_addr = insights_addr or os.getenv("INSIGHTS_GRPC_ADDR", "localhost:9091")
        self.rpc_timeout_sec = rpc_timeout_sec

        self._channel_lock = threading.Lock()
        self._channel_options = [
            ("grpc.initial_reconnect_backoff_ms", 500),
            ("grpc.max_reconnect_backoff_ms", 2000),
            ("grpc.min_reconnect_backoff_ms", 500),
        ]
        self._inventory_channel = grpc.insecure_channel(self.inventory_addr, options=self._channel_options)
        self._insights_channel = grpc.insecure_channel(self.insights_addr, options=self._channel_options)
        self._inventory_stub = inventory_pb2_grpc.InventoryServiceStub(self._inventory_channel)
        self._insights_stub = insights_pb2_grpc.InsightsServiceStub(self._insights_channel)

        self.breakers: dict[str, CircuitBreaker] = {
            INVENTORY_SERVICE: CircuitBreaker(INVENTORY_SERVICE, failure_threshold, recovery_timeout_sec),
            INSIGHTS_SERVICE: CircuitBreaker(INSIGHTS_SERVICE, failure_threshold, recovery_timeout_sec),
        }
        self.chaos = ChaosController([INVENTORY_SERVICE, INSIGHTS_SERVICE, "llm-cloud"])

    def close(self) -> None:
        self._inventory_channel.close()
        self._insights_channel.close()

    def _recreate_channel(self, service: str) -> None:
        # rebuild channel on recovery so Docker DNS / backoff state resets immediately
        with self._channel_lock:
            if service == INVENTORY_SERVICE:
                self._inventory_channel.close()
                self._inventory_channel = grpc.insecure_channel(self.inventory_addr, options=self._channel_options)
                self._inventory_stub = inventory_pb2_grpc.InventoryServiceStub(self._inventory_channel)
            elif service == INSIGHTS_SERVICE:
                self._insights_channel.close()
                self._insights_channel = grpc.insecure_channel(self.insights_addr, options=self._channel_options)
                self._insights_stub = insights_pb2_grpc.InsightsServiceStub(self._insights_channel)

    def _execute_rpc(
        self,
        service: str,
        method: str,
        call_fn: Callable[[], Any],
        params: str | None = None,
    ) -> tuple[Any, TraceEntry]:
        breaker = self.breakers[service]
        start = time.perf_counter()

        # short-circuit if simulated outage is active
        if self.chaos.is_outage_enabled(service):
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            reason = f"Simulated chaos outage active for {service}"
            breaker.record_failure(reason)
            trace = TraceEntry(service=service, method=method, protocol="gRPC", status="CHAOS_OUTAGE", latency_ms=latency_ms, params=params, error=reason)
            raise ServiceUnavailableError(service=service, reason=reason, status_tag="CHAOS_OUTAGE", trace=trace)

        prev_state = breaker.snapshot()["state"]

        # fast-fail when circuit breaker is open
        if not breaker.allow_request():
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            snap = breaker.snapshot()
            reason = f"Circuit breaker OPEN for {service} (retry in {snap['retry_after_sec']}s)"
            trace = TraceEntry(service=service, method=method, protocol="gRPC", status="CIRCUIT_OPEN", latency_ms=latency_ms, params=params, error=reason)
            raise ServiceUnavailableError(service=service, reason=reason, status_tag="CIRCUIT_OPEN", trace=trace)

        if prev_state == "HALF_OPEN":
            self._recreate_channel(service)

        try:
            response = call_fn()
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            breaker.record_success()
            trace = TraceEntry(service=service, method=method, protocol="gRPC", status="OK", latency_ms=latency_ms, params=params)
            return response, trace
        except grpc.RpcError as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            code = exc.code()
            details = exc.details() or str(code)

            # domain errors shouldn't trip the breaker
            if code in _GRPC_DOMAIN_HTTP_MAP:
                breaker.record_success()
                trace = TraceEntry(
                    service=service,
                    method=method,
                    protocol="gRPC",
                    status=code.name,
                    latency_ms=latency_ms,
                    params=params,
                    error=details,
                )
                raise DownstreamDomainError(
                    service=service,
                    grpc_code=code.name,
                    detail=details,
                    http_status=_GRPC_DOMAIN_HTTP_MAP[code],
                    trace=trace,
                ) from exc

            breaker.record_failure(f"{code.name}: {details}")
            trace = TraceEntry(
                service=service,
                method=method,
                protocol="gRPC",
                status=code.name if code in _GRPC_INFRA_CODES else "ERROR",
                latency_ms=latency_ms,
                params=params,
                error=details,
            )
            raise ServiceUnavailableError(
                service=service,
                reason=f"{service} unreachable ({code.name}): {details}",
                status_tag=code.name,
                trace=trace,
            ) from exc

    def list_items(self, low_stock_only: bool = False, category: str = "") -> tuple[list[dict], TraceEntry]:
        parts = []
        if low_stock_only:
            parts.append("low_stock_only=true")
        if category:
            parts.append(f'category="{category}"')
        req = inventory_pb2.ListItemsRequest(low_stock_only=low_stock_only, category=category)
        resp, trace = self._execute_rpc(
            INVENTORY_SERVICE,
            "InventoryService/ListItems",
            lambda: self._inventory_stub.ListItems(req, timeout=self.rpc_timeout_sec),
            params=", ".join(parts) or None,
        )
        return [self._item_to_dict(i) for i in resp.items], trace

    def get_item_by_sku(self, sku: str) -> tuple[dict, TraceEntry]:
        req = inventory_pb2.SkuRequest(sku=sku)
        resp, trace = self._execute_rpc(
            INVENTORY_SERVICE,
            "InventoryService/GetItemBySku",
            lambda: self._inventory_stub.GetItemBySku(req, timeout=self.rpc_timeout_sec),
            params=f'sku="{sku}"',
        )
        return self._item_to_dict(resp), trace

    def create_item(
        self,
        sku: str,
        name: str,
        category: str,
        unit_price: float,
        stock_quantity: int,
        reorder_threshold: int,
    ) -> tuple[dict, TraceEntry]:
        req = inventory_pb2.CreateItemRequest(
            sku=sku,
            name=name,
            category=category,
            unit_price=unit_price,
            stock_quantity=stock_quantity,
            reorder_threshold=reorder_threshold,
        )
        resp, trace = self._execute_rpc(
            INVENTORY_SERVICE,
            "InventoryService/CreateItem",
            lambda: self._inventory_stub.CreateItem(req, timeout=self.rpc_timeout_sec),
            params=f'sku="{sku}", qty={stock_quantity}',
        )
        return self._item_to_dict(resp), trace

    def adjust_stock(self, sku: str, delta: int, reason: str = "ADJUSTMENT") -> tuple[dict, TraceEntry]:
        sign = "+" if delta > 0 else ""
        req = inventory_pb2.AdjustStockRequest(sku=sku, delta=delta, reason=reason)
        resp, trace = self._execute_rpc(
            INVENTORY_SERVICE,
            "InventoryService/AdjustStock",
            lambda: self._inventory_stub.AdjustStock(req, timeout=self.rpc_timeout_sec),
            params=f'sku="{sku}", delta={sign}{delta}, reason="{reason}"',
        )
        return self._item_to_dict(resp), trace

    def get_stock_movements(self, sku: str) -> tuple[list[dict], TraceEntry]:
        req = inventory_pb2.SkuRequest(sku=sku)
        resp, trace = self._execute_rpc(
            INVENTORY_SERVICE,
            "InventoryService/GetStockMovements",
            lambda: self._inventory_stub.GetStockMovements(req, timeout=self.rpc_timeout_sec),
            params=f'sku="{sku}"',
        )
        movements = [
            {
                "id": m.id,
                "sku": m.sku,
                "delta": m.delta,
                "reason": m.reason,
                "created_at": m.created_at,
            }
            for m in resp.movements
        ]
        return movements, trace

    def list_customers(self, segment: str = "") -> tuple[list[dict], TraceEntry]:
        req = insights_pb2.ListCustomersRequest(segment=segment)
        resp, trace = self._execute_rpc(
            INSIGHTS_SERVICE,
            "InsightsService/ListCustomers",
            lambda: self._insights_stub.ListCustomers(req, timeout=self.rpc_timeout_sec),
            params=f'segment="{segment}"' if segment else None,
        )
        return [self._customer_to_dict(c) for c in resp.customers], trace

    def get_customer(self, customer_id: int) -> tuple[dict, TraceEntry]:
        req = insights_pb2.CustomerRequest(customer_id=customer_id)
        resp, trace = self._execute_rpc(
            INSIGHTS_SERVICE,
            "InsightsService/GetCustomer",
            lambda: self._insights_stub.GetCustomer(req, timeout=self.rpc_timeout_sec),
            params=f"customer_id={customer_id}",
        )
        return self._customer_to_dict(resp), trace

    def get_customer_orders(self, customer_id: int) -> tuple[list[dict], TraceEntry]:
        req = insights_pb2.CustomerRequest(customer_id=customer_id)
        resp, trace = self._execute_rpc(
            INSIGHTS_SERVICE,
            "InsightsService/GetCustomerOrders",
            lambda: self._insights_stub.GetCustomerOrders(req, timeout=self.rpc_timeout_sec),
            params=f"customer_id={customer_id}",
        )
        return [self._order_to_dict(o) for o in resp.orders], trace

    def create_order(self, customer_id: int, items: list[dict]) -> tuple[dict, TraceEntry]:
        pb_items = [
            insights_pb2.OrderItemInput(
                item_sku=item["item_sku"],
                quantity=item["quantity"],
                unit_price=item["unit_price"],
            )
            for item in items
        ]
        req = insights_pb2.CreateOrderRequest(customer_id=customer_id, items=pb_items)
        resp, trace = self._execute_rpc(
            INSIGHTS_SERVICE,
            "InsightsService/CreateOrder",
            lambda: self._insights_stub.CreateOrder(req, timeout=self.rpc_timeout_sec),
            params=f"customer_id={customer_id}, items={len(items)}",
        )
        return self._order_to_dict(resp), trace

    def get_top_selling_skus(self, limit: int = 5) -> tuple[list[dict], TraceEntry]:
        req = insights_pb2.TopSkusRequest(limit=limit)
        resp, trace = self._execute_rpc(
            INSIGHTS_SERVICE,
            "InsightsService/GetTopSellingSkus",
            lambda: self._insights_stub.GetTopSellingSkus(req, timeout=self.rpc_timeout_sec),
            params=f"limit={limit}",
        )
        skus = [
            {
                "item_sku": s.item_sku,
                "total_units_sold": s.total_units_sold,
                "total_revenue": round(s.total_revenue, 2),
            }
            for s in resp.skus
        ]
        return skus, trace

    def place_order_sequential(self, customer_id: int, items: list[dict], deduct_stock: bool = True) -> tuple[dict, list[TraceEntry]]:
        traces: list[TraceEntry] = []
        resolved_items: list[dict] = []

        # verify customer exists before touching inventory stock
        _, t_cust = self.get_customer(customer_id)
        traces.append(t_cust)

        if deduct_stock:
            for item in items:
                updated_item, t_adj = self.adjust_stock(
                    sku=item["item_sku"],
                    delta=-int(item["quantity"]),
                    reason="SALE",
                )
                traces.append(t_adj)
                resolved_items.append(
                    {
                        "item_sku": updated_item["sku"],
                        "quantity": int(item["quantity"]),
                        "unit_price": float(item["unit_price"])
                        if item.get("unit_price") is not None
                        else updated_item["unit_price"],
                    }
                )
        else:
            for item in items:
                if item.get("unit_price") is None:
                    raise DownstreamDomainError(
                        service=INSIGHTS_SERVICE,
                        grpc_code="INVALID_ARGUMENT",
                        detail="unit_price is required when deduct_stock=false",
                        http_status=400,
                    )
                resolved_items.append(
                    {
                        "item_sku": item["item_sku"],
                        "quantity": int(item["quantity"]),
                        "unit_price": float(item["unit_price"]),
                    }
                )

        order, t_order = self.create_order(customer_id=customer_id, items=resolved_items)
        traces.append(t_order)
        return order, traces

    @staticmethod
    def _item_to_dict(item: Any) -> dict:
        return {
            "id": item.id,
            "sku": item.sku,
            "name": item.name,
            "category": item.category,
            "unit_price": round(item.unit_price, 2),
            "stock_quantity": item.stock_quantity,
            "reorder_threshold": item.reorder_threshold,
            "is_low_stock": item.is_low_stock,
        }

    @staticmethod
    def _customer_to_dict(customer: Any) -> dict:
        return {
            "id": customer.id,
            "full_name": customer.full_name,
            "email": customer.email,
            "segment": customer.segment,
            "city": customer.city,
        }

    @staticmethod
    def _order_to_dict(order: Any) -> dict:
        return {
            "id": order.id,
            "customer_id": order.customer_id,
            "status": order.status,
            "total_amount": round(order.total_amount, 2),
            "created_at": order.created_at,
            "items": [
                {
                    "item_sku": oi.item_sku,
                    "quantity": oi.quantity,
                    "unit_price": round(oi.unit_price, 2),
                }
                for oi in order.items
            ],
        }
