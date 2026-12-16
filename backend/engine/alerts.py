from __future__ import annotations

import json
import os
from pathlib import Path
import time
import uuid
from typing import Any, Optional

from backend.models import (
    AlertRuleCreateRequest,
    AlertRuleRecord,
    MicrostructureAnalyticsResponse,
    OrderBookSnapshot,
)


ALERT_METRIC_CN: dict[str, str] = {
    "PRICE_GTE": "现价 ≥ ¥",
    "PRICE_LTE": "现价 ≤ ¥",
    "CHANGE_PCT_GTE": "涨幅 ≥ ",
    "CHANGE_PCT_LTE": "跌幅 ≤ ",
    "OBI_L5_GTE": "L5买压失衡 ≥ ",
    "OBI_L5_LTE": "L5卖压失衡 ≤ ",
    "VPIN_GTE": "毒性流VPIN ≥ ",
    "LIMIT_UP_SEAL": "触及涨停封板",
    "LIMIT_DOWN_SEAL": "触及跌停封板",
}


class AlertEngine:
    """
    Server-Side Real-Time Price, Microstructure (OBI/VPIN) & Limit-Seal Alert Rules Engine.
    Evaluated continuously on every SIM/LIVE tick and emits structured Audit Trail + HMAC-SHA256 Webhooks.
    """

    def __init__(self, persist_path: Optional[Path] = None) -> None:
        self.persist_path = persist_path
        self.rules: dict[str, AlertRuleRecord] = {}
        self._load()

    def _load(self) -> None:
        if self.persist_path is None or not self.persist_path.exists():
            return
        try:
            raw = json.loads(self.persist_path.read_text(encoding="utf-8"))
            for item in raw.get("rules") or []:
                rec = AlertRuleRecord(**item)
                self.rules[rec.alert_id] = rec
        except Exception:
            pass

    def _save(self) -> None:
        if self.persist_path is None:
            return
        try:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.persist_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"rules": [r.model_dump() for r in self.rules.values()]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.persist_path)
        except Exception:
            pass

    def create_rule(self, symbol: str, name: str, req: AlertRuleCreateRequest) -> AlertRuleRecord:
        aid = f"ALR-{uuid.uuid4().hex[:8].upper()}"
        metric_lbl = ALERT_METRIC_CN.get(req.metric, req.metric)
        if req.metric in ("LIMIT_UP_SEAL", "LIMIT_DOWN_SEAL"):
            default_note = f"{name}({symbol}) {metric_lbl}"
        elif req.metric in ("CHANGE_PCT_GTE", "CHANGE_PCT_LTE"):
            default_note = f"{name}({symbol}) {metric_lbl}{float(req.threshold):.2f}%"
        else:
            default_note = f"{name}({symbol}) {metric_lbl}{float(req.threshold):.2f}"
        rec = AlertRuleRecord(
            alert_id=aid,
            symbol=symbol,
            name=name,
            metric=req.metric,
            threshold=float(req.threshold),
            one_shot=req.one_shot,
            cooldown_sec=req.cooldown_sec,
            status="ACTIVE",
            created_at=time.time(),
            note=req.note or default_note,
        )
        self.rules[aid] = rec
        self._save()
        return rec

    def delete_rule(self, alert_id: str) -> bool:
        existed = self.rules.pop(alert_id, None) is not None
        if existed:
            self._save()
        return existed

    def rearm_rule(self, alert_id: str) -> Optional[AlertRuleRecord]:
        rec = self.rules.get(alert_id)
        if rec is None:
            return None
        rec.status = "ACTIVE"
        rec.last_triggered_at = None
        self._save()
        return rec

    def clear_triggered(self) -> int:
        to_del = [aid for aid, r in self.rules.items() if r.status == "TRIGGERED"]
        for aid in to_del:
            self.rules.pop(aid, None)
        if to_del:
            self._save()
        return len(to_del)

    def list_rules(self, symbol: Optional[str] = None, active_only: bool = False) -> list[AlertRuleRecord]:
        out: list[AlertRuleRecord] = []
        for r in self.rules.values():
            if symbol and r.symbol != symbol:
                continue
            if active_only and r.status != "ACTIVE":
                continue
            out.append(r)
        out.sort(key=lambda x: x.created_at, reverse=True)
        return out

    def evaluate_symbol(
        self,
        snap: OrderBookSnapshot,
        ms: Optional[MicrostructureAnalyticsResponse] = None,
    ) -> list[tuple[AlertRuleRecord, float, str]]:
        """Evaluate all ACTIVE rules for `snap.symbol`; returns list of (rule, observed_val, message)."""
        now = time.time()
        fired: list[tuple[AlertRuleRecord, float, str]] = []
        changed = False

        for r in self.rules.values():
            if r.status != "ACTIVE" or r.symbol != snap.symbol:
                continue
            if not r.one_shot and r.last_triggered_at and (now - r.last_triggered_at) < r.cooldown_sec:
                continue

            hit = False
            obs_val = 0.0
            msg = ""

            if r.metric == "PRICE_GTE":
                obs_val = snap.last_price
                hit = obs_val >= r.threshold
                msg = f"现价 ¥{obs_val:.2f} 突破上限 ¥{r.threshold:.2f}"
            elif r.metric == "PRICE_LTE":
                obs_val = snap.last_price
                hit = obs_val > 0 and obs_val <= r.threshold
                msg = f"现价 ¥{obs_val:.2f} 跌破下限 ¥{r.threshold:.2f}"
            elif r.metric == "CHANGE_PCT_GTE":
                obs_val = snap.change_pct
                hit = obs_val >= r.threshold
                msg = f"涨幅 {obs_val:+.2f}% 触及 +{r.threshold:.2f}% 预警线"
            elif r.metric == "CHANGE_PCT_LTE":
                obs_val = snap.change_pct
                hit = obs_val <= r.threshold
                msg = f"跌幅 {obs_val:+.2f}% 触及 {r.threshold:.2f}% 预警线"
            elif r.metric == "OBI_L5_GTE" and ms is not None:
                obs_val = ms.obi_l5
                hit = obs_val >= r.threshold
                msg = f"五档盘口买压失衡 OBI={obs_val:+.3f} ≥ {r.threshold:+.3f}"
            elif r.metric == "OBI_L5_LTE" and ms is not None:
                obs_val = ms.obi_l5
                hit = obs_val <= r.threshold
                msg = f"五档盘口抛压失衡 OBI={obs_val:+.3f} ≤ {r.threshold:+.3f}"
            elif r.metric == "VPIN_GTE" and ms is not None:
                obs_val = ms.vpin_toxicity
                hit = obs_val >= r.threshold
                msg = f"订单流毒性 VPIN={obs_val:.3f} ≥ {r.threshold:.3f}"
            elif r.metric == "LIMIT_UP_SEAL":
                obs_val = snap.seal_amount_yuan
                hit = snap.is_limit_up
                msg = f"涨停封板触发（封单额 ¥{obs_val / 1e4:,.1f}万）"
            elif r.metric == "LIMIT_DOWN_SEAL":
                obs_val = snap.seal_amount_yuan
                hit = snap.is_limit_down
                msg = f"跌停封死触发（压单额 ¥{obs_val / 1e4:,.1f}万）"

            if hit:
                r.trigger_count += 1
                r.last_triggered_at = now
                r.last_value = round(obs_val, 4)
                if r.one_shot:
                    r.status = "TRIGGERED"
                changed = True
                fired.append((r, obs_val, f"🔔 [{r.name}] {msg}"))

        if changed:
            self._save()
        return fired
