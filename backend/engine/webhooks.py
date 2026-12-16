from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
import uuid
from typing import Any, Awaitable, Callable, Optional
import httpx

from backend.models import (
    AuditEventRecord,
    WebhookCreateRequest,
    WebhookDeliveryRecord,
    WebhookRecord,
)

WebhookTransport = Callable[[str, dict[str, str], bytes], Awaitable[tuple[int, str]]]


class AuditAndWebhookHub:
    """
    Institutional-grade execution audit trail + non-blocking HMAC-SHA256 webhook dispatcher.
    Records structured execution/risk/algo/STP/margin events into an in-memory ring buffer
    and asynchronously fans out signed JSON payloads to matching subscriber webhooks.
    """

    def __init__(
        self,
        persist_path: Optional[Path] = None,
        transport: Optional[WebhookTransport] = None,
    ) -> None:
        self.persist_path = persist_path
        self._transport = transport
        self._webhooks: dict[str, tuple[WebhookRecord, str]] = {}  # id -> (public_record, secret)
        self._audit_events: deque[AuditEventRecord] = deque(maxlen=500)
        self._deliveries: deque[WebhookDeliveryRecord] = deque(maxlen=200)
        self.deliveries_ok: int = 0
        self.deliveries_failed: int = 0
        self._load_webhooks()

    def _load_webhooks(self) -> None:
        if self.persist_path is None or not self.persist_path.exists():
            return
        try:
            raw = json.loads(self.persist_path.read_text(encoding="utf-8"))
            for item in raw.get("webhooks") or []:
                rec = WebhookRecord(
                    webhook_id=item["webhook_id"],
                    url=item["url"],
                    events=list(item.get("events") or ["*"]),
                    enabled=bool(item.get("enabled", True)),
                    has_secret=bool(item.get("secret")),
                    created_at=float(item.get("created_at", time.time())),
                    note=str(item.get("note", "")),
                    deliveries_ok=int(item.get("deliveries_ok", 0)),
                    deliveries_failed=int(item.get("deliveries_failed", 0)),
                )
                self._webhooks[rec.webhook_id] = (rec, str(item.get("secret") or ""))
        except Exception:
            pass

    def _save_webhooks(self) -> None:
        if self.persist_path is None:
            return
        try:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "webhooks": [
                    {
                        **rec.model_dump(),
                        "secret": secret,
                    }
                    for rec, secret in self._webhooks.values()
                ]
            }
            tmp = self.persist_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.persist_path)
        except Exception:
            pass

    def register_webhook(self, req: WebhookCreateRequest) -> WebhookRecord:
        wid = f"WH-{uuid.uuid4().hex[:8].upper()}"
        events = [e.upper().strip() for e in (req.events or ["*"]) if e.strip()] or ["*"]
        secret = (req.secret or "").strip()
        rec = WebhookRecord(
            webhook_id=wid,
            url=req.url.strip(),
            events=events,
            enabled=req.enabled,
            has_secret=bool(secret),
            created_at=time.time(),
            note=req.note,
        )
        self._webhooks[wid] = (rec, secret)
        self._save_webhooks()
        return rec

    def delete_webhook(self, webhook_id: str) -> bool:
        existed = self._webhooks.pop(webhook_id, None) is not None
        if existed:
            self._save_webhooks()
        return existed

    def list_webhooks(self) -> list[WebhookRecord]:
        return [rec for rec, _ in self._webhooks.values()]

    def list_deliveries(self, limit: int = 50) -> list[WebhookDeliveryRecord]:
        return list(self._deliveries)[:limit]

    def list_audit_events(
        self,
        event_type: Optional[str] = None,
        symbol: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 60,
    ) -> list[AuditEventRecord]:
        out: list[AuditEventRecord] = []
        et_u = event_type.upper() if event_type else None
        sev_u = severity.upper() if severity else None
        for ev in self._audit_events:
            if et_u and ev.event_type != et_u:
                continue
            if symbol and ev.symbol != symbol:
                continue
            if sev_u and ev.severity != sev_u:
                continue
            out.append(ev)
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def sign_payload(secret: str, body: bytes) -> str:
        digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        return f"sha256={digest}"

    def emit(
        self,
        event_type: str,
        summary: str,
        *,
        symbol: str = "",
        source: str = "SYSTEM",
        severity: str = "INFO",
        payload: Optional[dict[str, Any]] = None,
        time_str: Optional[str] = None,
    ) -> AuditEventRecord:
        now = time.time()
        ev = AuditEventRecord(
            event_id=f"EV-{uuid.uuid4().hex[:10].upper()}",
            timestamp=now,
            time_str=time_str or datetime.now().strftime("%H:%M:%S"),
            event_type=event_type.upper(),
            severity=severity.upper() if severity.upper() in ("INFO", "WARN", "CRITICAL") else "INFO",  # type: ignore[arg-type]
            symbol=symbol,
            source=source,
            summary=summary,
            payload=payload or {},
        )
        self._audit_events.appendleft(ev)

        # Schedule async webhook fan-out if any webhook matches
        targets = [
            (rec, secret)
            for rec, secret in self._webhooks.values()
            if rec.enabled and ("*" in rec.events or ev.event_type in rec.events)
        ]
        if targets:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._dispatch_all(ev, targets))
            except RuntimeError:
                pass
        return ev

    async def _dispatch_all(
        self,
        ev: AuditEventRecord,
        targets: list[tuple[WebhookRecord, str]],
    ) -> None:
        body = json.dumps(ev.model_dump(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        await asyncio.gather(*(self._deliver_one(rec, secret, ev, body) for rec, secret in targets))

    async def _deliver_one(
        self,
        rec: WebhookRecord,
        secret: str,
        ev: AuditEventRecord,
        body: bytes,
    ) -> None:
        delivery_id = f"DLV-{uuid.uuid4().hex[:8].upper()}"
        headers = {
            "Content-Type": "application/json",
            "X-THS-Event": ev.event_type,
            "X-THS-Delivery-Id": delivery_id,
            "X-THS-Timestamp": str(int(ev.timestamp)),
        }
        if secret:
            headers["X-THS-Signature"] = self.sign_payload(secret, body)

        status_code = 0
        ok = False
        err_msg = ""
        t0 = time.perf_counter()
        try:
            if self._transport is not None:
                status_code, err_msg = await self._transport(rec.url, headers, body)
                ok = 200 <= status_code < 300
            else:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.post(rec.url, content=body, headers=headers)
                    status_code = resp.status_code
                    ok = 200 <= status_code < 300
                    if not ok:
                        err_msg = resp.text[:160]
        except Exception as exc:
            err_msg = str(exc)[:160]

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if ok:
            rec.deliveries_ok += 1
            self.deliveries_ok += 1
        else:
            rec.deliveries_failed += 1
            self.deliveries_failed += 1

        self._deliveries.appendleft(
            WebhookDeliveryRecord(
                delivery_id=delivery_id,
                webhook_id=rec.webhook_id,
                event_id=ev.event_id,
                event_type=ev.event_type,
                url=rec.url,
                status_code=status_code,
                success=ok,
                latency_ms=latency_ms,
                timestamp=time.time(),
                error=err_msg,
            )
        )
