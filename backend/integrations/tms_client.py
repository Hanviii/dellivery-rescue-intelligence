"""Reliable client for the Dellivery mock TMS API.

All write retries reuse the same Idempotency-Key. This is essential when the
server commits a write but the response is lost in transit.
"""
from __future__ import annotations

import hashlib
import json
import random
import threading
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Iterator

import requests


class TMSAPIError(RuntimeError):
    """Raised when the TMS returns a non-retryable or exhausted error."""

    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class SlidingWindowRateLimiter:
    """Thread-safe per-process limit of N requests in a rolling time window."""

    def __init__(self, max_calls: int = 30, period_seconds: float = 60.0):
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._calls and now - self._calls[0] >= self.period_seconds:
                    self._calls.popleft()
                if len(self._calls) < self.max_calls:
                    self._calls.append(now)
                    return
                wait_for = self.period_seconds - (now - self._calls[0])
            time.sleep(max(wait_for, 0.01))


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def make_idempotency_key(awb: str, operation: str, payload: dict[str, Any]) -> str:
    """Stable key for the same logical write; safe to reuse after a lost response."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(f"{awb}|{operation}|{canonical}".encode("utf-8")).hexdigest()
    return f"dellivery-{operation}-{digest[:40]}"


class TMSClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net",
        *,
        timeout: float = 15.0,
        max_retries: int = 4,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        session: requests.Session | None = None,
    ):
        if not api_key:
            raise ValueError("TMS_API_KEY is required")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        self.rate_limiter = rate_limiter or SlidingWindowRateLimiter(30, 60)

    @staticmethod
    def create_tenant(name: str, base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net") -> dict[str, Any]:
        """Create a sandbox tenant. The response contains the generated API key."""
        response = requests.post(
            f"{base_url.rstrip('/')}/v1/sandbox/tenants",
            json={"name": name},
            headers={"Accept": "application/json"},
            timeout=15,
        )
        if not response.ok:
            raise TMSAPIError("Could not create sandbox tenant", status_code=response.status_code, body=response.text)
        return response.json()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers = {}
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            if not idempotency_key:
                raise ValueError(f"{method.upper()} {path} requires an idempotency key")
            headers["Idempotency-Key"] = idempotency_key

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self.rate_limiter.acquire()
            try:
                response = self.session.request(
                    method.upper(), url, params=params, json=json_body,
                    headers=headers, timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                time.sleep(min(2 ** attempt, 16) + random.uniform(0, 0.25))
                continue

            if response.status_code == 429 or 500 <= response.status_code <= 599:
                if attempt >= self.max_retries:
                    raise TMSAPIError(
                        f"TMS request exhausted retries ({response.status_code})",
                        status_code=response.status_code,
                        body=response.text,
                    )
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
                delay = retry_after if retry_after is not None else min(2 ** attempt, 16) + random.uniform(0, 0.25)
                time.sleep(delay)
                continue

            if not response.ok:
                raise TMSAPIError(
                    f"TMS request failed ({response.status_code})",
                    status_code=response.status_code,
                    body=response.text,
                )
            if response.status_code == 204 or not response.content:
                return {}
            try:
                data = response.json()
            except ValueError as exc:
                raise TMSAPIError("TMS returned invalid JSON", status_code=response.status_code, body=response.text) from exc
            if not isinstance(data, dict):
                raise TMSAPIError("TMS returned an unexpected JSON shape", status_code=response.status_code, body=data)
            return data

        raise TMSAPIError(f"TMS request failed after retries: {last_error}") from last_error

    def get_ndrs(self, *, status: str = "open", page: int = 1, per_page: int = 50) -> dict[str, Any]:
        if per_page < 1 or per_page > 50:
            raise ValueError("per_page must be between 1 and 50")
        return self._request("GET", "/v1/ndr", params={"status": status, "page": page, "per_page": per_page})

    def iter_ndrs(self, *, status: str = "open", per_page: int = 50) -> Iterator[dict[str, Any]]:
        """Yield NDR records until the API's next_page is null."""
        page: int | None = 1
        seen_pages: set[int] = set()
        while page is not None:
            if page in seen_pages:
                raise TMSAPIError(f"TMS pagination loop detected at page {page}")
            seen_pages.add(page)
            result = self.get_ndrs(status=status, page=page, per_page=per_page)
            # The Dellivery sandbox returns records under the top-level `data` key.
            # Keep legacy aliases for mocked responses, but fail loudly if the API
            # changes shape instead of silently reporting zero records.
            records = result.get(
                "data",
                result.get("ndr_events", result.get("ndrs", result.get("items"))),
            )
            if not isinstance(records, list):
                raise TMSAPIError(
                    "Unexpected NDR response: expected a list under data",
                    body={"keys": list(result.keys())},
                )
            yield from records
            page = result.get("next_page")

    def get_shipment(self, awb: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/shipments/{awb}")

    def check_pincode(self, pincode: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/pincodes/{pincode}")

    def _write(self, awb: str, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = make_idempotency_key(awb, operation, payload)
        return self._request(
            "POST", f"/v1/shipments/{awb}/{operation}",
            json_body=payload, idempotency_key=key,
        )

    def schedule_reattempt(self, awb: str, date: str, slot: str, note: str = "Customer confirmed via Dellivery AI") -> dict[str, Any]:
        if slot not in {"morning", "afternoon", "evening"}:
            raise ValueError("slot must be morning, afternoon, or evening")
        return self._write(awb, "reattempt", {"date": date, "slot": slot, "note": note})

    def update_address(self, awb: str, *, line1: str, landmark: str, city: str, pincode: str) -> dict[str, Any]:
        return self._write(awb, "address", {
            "line1": line1, "landmark": landmark, "city": city, "pincode": pincode,
        })

    def switch_to_prepaid(self, awb: str) -> dict[str, Any]:
        return self._write(awb, "payment-mode", {"mode": "prepaid"})

    def confirm_rto(self, awb: str, reason: str) -> dict[str, Any]:
        return self._write(awb, "rto", {"reason": reason})

    def opt_out(self, awb: str) -> dict[str, Any]:
        return self._write(awb, "opt-out", {})
