from __future__ import annotations

import os
import time
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


class SecurityGate:
    """
    Production-Grade Opt-In API Key Auth & Per-Client Token-Bucket Rate-Limiter.
    - Completely transparent/open by default (zero friction for local desktop browser UI).
    - Activate via env `THS_SIM_API_KEYS=key1,key2` and/or `THS_SIM_RATE_LIMIT_RPS=20` (or runtime `.configure()`).
    - Always exempts `/healthz`, `/readyz`, static frontend assets, and OpenAPI docs.
    """

    def __init__(self) -> None:
        raw_keys = os.environ.get("THS_SIM_API_KEYS", "")
        self.api_keys: set[str] = {k.strip() for k in raw_keys.split(",") if k.strip()}
        try:
            self.rate_limit_rps: float = max(0.0, float(os.environ.get("THS_SIM_RATE_LIMIT_RPS", "0") or 0.0))
        except Exception:
            self.rate_limit_rps = 0.0
        try:
            default_burst = max(10.0, self.rate_limit_rps * 2.0) if self.rate_limit_rps > 0 else 0.0
            self.rate_limit_burst: float = max(
                1.0,
                float(os.environ.get("THS_SIM_RATE_LIMIT_BURST", str(default_burst)) or default_burst or 1.0),
            )
        except Exception:
            self.rate_limit_burst = 10.0

        # client_id -> [tokens_remaining, last_refill_ts]
        self._buckets: dict[str, list[float]] = {}
        self.blocked_auth_count: int = 0
        self.blocked_rate_count: int = 0

    def configure(
        self,
        api_keys: Optional[list[str]] = None,
        rate_limit_rps: Optional[float] = None,
        rate_limit_burst: Optional[float] = None,
    ) -> None:
        if api_keys is not None:
            self.api_keys = {k.strip() for k in api_keys if k and k.strip()}
        if rate_limit_rps is not None:
            self.rate_limit_rps = max(0.0, float(rate_limit_rps))
            self._buckets.clear()
        if rate_limit_burst is not None:
            self.rate_limit_burst = max(1.0, float(rate_limit_burst))
            self._buckets.clear()

    def status(self) -> dict[str, object]:
        return {
            "auth_enabled": bool(self.api_keys),
            "configured_keys_count": len(self.api_keys),
            "rate_limit_enabled": self.rate_limit_rps > 0.0,
            "rate_limit_rps": self.rate_limit_rps,
            "rate_limit_burst": self.rate_limit_burst,
            "blocked_auth_count": self.blocked_auth_count,
            "blocked_rate_count": self.blocked_rate_count,
        }

    @staticmethod
    def extract_api_key(request: Request) -> str:
        key = request.headers.get("x-api-key") or ""
        if not key:
            auth = request.headers.get("authorization") or ""
            if auth.lower().startswith("bearer "):
                key = auth[7:].strip()
        return key

    def check_auth(self, request: Request) -> Optional[str]:
        if not self.api_keys:
            return None
        key = self.extract_api_key(request)
        if key not in self.api_keys:
            self.blocked_auth_count += 1
            return "Invalid or missing API key (provide X-API-Key or Authorization: Bearer <key>)"
        return None

    def consume_token(self, client_id: str) -> tuple[bool, float, float]:
        """Returns (allowed, remaining_tokens, retry_after_sec)."""
        if self.rate_limit_rps <= 0.0:
            return True, 9999.0, 0.0
        now = time.monotonic()
        cap = max(1.0, self.rate_limit_burst)
        bucket = self._buckets.get(client_id)
        if bucket is None:
            bucket = [cap, now]
            self._buckets[client_id] = bucket
        else:
            elapsed = max(0.0, now - bucket[1])
            bucket[0] = min(cap, bucket[0] + elapsed * self.rate_limit_rps)
            bucket[1] = now

        if bucket[0] >= 1.0:
            bucket[0] -= 1.0
            return True, bucket[0], 0.0
        self.blocked_rate_count += 1
        need = 1.0 - bucket[0]
        retry_after = max(0.05, need / self.rate_limit_rps)
        return False, 0.0, retry_after


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, gate: SecurityGate) -> None:
        super().__init__(app)
        self.gate = gate

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        # Only guard /api/ endpoints; never block health probes, static SPA frontend, or OpenAPI docs
        if not path.startswith("/api/"):
            return await call_next(request)

        auth_err = self.gate.check_auth(request)
        if auth_err is not None:
            return JSONResponse(status_code=401, content={"detail": auth_err})

        client_key = self.gate.extract_api_key(request) or (request.client.host if request.client else "unknown")
        allowed, rem, retry_sec = self.gate.consume_token(client_key)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": f"Rate limit exceeded ({self.gate.rate_limit_rps:.1f} req/s). Retry after {retry_sec:.2f}s."},
                headers={"Retry-After": f"{retry_sec:.2f}", "X-RateLimit-Remaining": "0"},
            )

        resp = await call_next(request)
        if self.gate.rate_limit_rps > 0.0:
            resp.headers["X-RateLimit-Remaining"] = str(int(rem))
        return resp
