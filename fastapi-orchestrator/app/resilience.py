from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Literal

CircuitState = Literal["CLOSED", "OPEN", "HALF_OPEN"]


@dataclass
class TraceEntry:
    service: str
    method: str
    protocol: str
    status: str
    latency_ms: float
    params: str | None = None
    error: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return asdict(self)


class ServiceUnavailableError(Exception):
    def __init__(self, service: str, reason: str, status_tag: str = "UNAVAILABLE", trace: TraceEntry | None = None):
        super().__init__(reason)
        self.service = service
        self.reason = reason
        self.status_tag = status_tag
        self.trace = trace


class DownstreamDomainError(Exception):
    def __init__(self, service: str, grpc_code: str, detail: str, http_status: int, trace: TraceEntry | None = None):
        super().__init__(detail)
        self.service = service
        self.grpc_code = grpc_code
        self.detail = detail
        self.http_status = http_status
        self.trace = trace


class CircuitBreaker:
    def __init__(self, service_name: str, failure_threshold: int = 3, recovery_timeout: float = 15.0):
        self.service_name = service_name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._state: CircuitState = "CLOSED"
        self._failure_count: int = 0
        self._opened_at: float | None = None
        self._last_error: str | None = None
        self._lock = threading.Lock()

    # moves CLOSED -> OPEN after N failures, then HALF_OPEN after recovery_timeout
    def allow_request(self) -> bool:
        with self._lock:
            if self._state == "CLOSED":
                return True
            if self._state == "OPEN":
                assert self._opened_at is not None
                if (time.monotonic() - self._opened_at) >= self.recovery_timeout:
                    self._state = "HALF_OPEN"
                    return True
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._state = "CLOSED"
            self._failure_count = 0
            self._opened_at = None
            self._last_error = None

    def record_failure(self, error_message: str) -> None:
        with self._lock:
            self._failure_count += 1
            self._last_error = error_message
            if self._state == "HALF_OPEN" or self._failure_count >= self.failure_threshold:
                self._state = "OPEN"
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._state = "CLOSED"
            self._failure_count = 0
            self._opened_at = None
            self._last_error = None

    def snapshot(self) -> dict:
        with self._lock:
            state = self._state
            remaining = 0.0
            if state == "OPEN" and self._opened_at is not None:
                elapsed = time.monotonic() - self._opened_at
                if elapsed >= self.recovery_timeout:
                    state = "HALF_OPEN"
                else:
                    remaining = round(self.recovery_timeout - elapsed, 1)
            return {
                "service": self.service_name,
                "state": state,
                "failure_count": self._failure_count,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout_sec": self.recovery_timeout,
                "retry_after_sec": remaining,
                "last_error": self._last_error,
            }


class ChaosController:
    def __init__(self, services: list[str]):
        self._lock = threading.Lock()
        self._outages: dict[str, bool] = {svc: False for svc in services}

    def is_outage_enabled(self, service: str) -> bool:
        with self._lock:
            return self._outages.get(service, False)

    def set_outage(self, service: str, enabled: bool) -> dict:
        with self._lock:
            if service not in self._outages:
                raise KeyError(f"Unknown chaos target: {service}")
            self._outages[service] = enabled
            return {"service": service, "chaos_outage_enabled": enabled}

    def snapshot(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._outages)
