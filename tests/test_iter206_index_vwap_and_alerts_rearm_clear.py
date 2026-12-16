import asyncio

from fastapi.testclient import TestClient

from backend.engine.alerts import AlertEngine
from backend.feed.ashare_feed import AShareFeedClient
from backend.main import app, manager
from backend.models import AlertRuleCreateRequest


class _FakeResp:
    def __init__(self, payload: dict):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, payload: dict):
        self._payload = payload

    async def get(self, url: str):
        return _FakeResp(self._payload)


def test_index_intraday_avg_price_uses_index_points_not_share_price():
    """Regression for Iter 206: sh000001 cum_turn/(cum_lots*100) was ~15.08 instead of ~3620 index points!"""
    feed = AShareFeedClient()
    # Tencent minute/query format: "HHMM price cum_lots cum_turn_rmb"
    # For sh000001, cum_turn / (cum_lots * 100) is ~15.08 (constituent avg share price) while index is ~3620!
    fake_payload = {
        "data": {
            "sh000001": {
                "data": {
                    "data": [
                        "0930 3620.00 1000000 1508000000",
                        "0931 3624.00 2000000 3016000000",
                        "0932 3616.00 3000000 4524000000",
                    ]
                }
            }
        }
    }
    feed._get_client = lambda: _FakeClient(fake_payload)  # type: ignore[method-assign]
    pts = asyncio.run(feed.fetch_intraday("sh000001"))
    assert len(pts) == 3
    for pt in pts:
        # Must be in authentic index point scale (~3616..3624), NOT ~15.08!
        assert 3600.0 <= pt.avg_price <= 3640.0
    assert pts[0].avg_price == 3620.0
    assert pts[1].avg_price == 3622.0
    assert pts[2].avg_price == 3620.0


def test_alert_engine_cn_notes_rearm_and_clear_triggered(tmp_path):
    """Verify localized CN notes, rearm_rule, clear_triggered, and FastAPI static route ordering."""
    eng = AlertEngine(persist_path=tmp_path / "alerts.json")
    rec = eng.create_rule(
        "sh600519",
        "贵州茅台",
        AlertRuleCreateRequest(symbol="sh600519", metric="PRICE_GTE", threshold=1500.0, one_shot=True),
    )
    assert "PRICE_GTE" not in rec.note
    assert "现价 ≥ ¥" in rec.note

    # Simulate trigger -> rearm -> re-trigger -> clear_triggered
    rec.status = "TRIGGERED"
    rec.trigger_count = 1
    rearmed = eng.rearm_rule(rec.alert_id)
    assert rearmed is not None
    assert rearmed.status == "ACTIVE"
    assert rearmed.trigger_count == 1

    rearmed.status = "TRIGGERED"
    removed = eng.clear_triggered()
    assert removed == 1
    assert eng.list_rules() == []


def test_alerts_rearm_and_clear_triggered_http_routes():
    """Verify POST /api/v1/alerts/{id}/rearm and DELETE /api/v1/alerts/triggered route ordering."""
    # Preserve existing alert rules so test does not disturb user rules
    saved = dict(manager.alerts.rules)
    old_save = manager.alerts._save
    manager.alerts._save = lambda: None  # type: ignore[method-assign]
    try:
        client = TestClient(app)
        # Create an immediately-triggerable rule (PRICE_GTE 0.01)
        r_create = client.post(
            "/api/v1/alerts",
            json={"symbol": "sz000001", "metric": "PRICE_GTE", "threshold": 0.01, "one_shot": True},
        )
        assert r_create.status_code == 200
        aid = r_create.json()["alert_id"]
        assert r_create.json()["status"] == "TRIGGERED"

        # Rearm via HTTP
        r_rearm = client.post(f"/api/v1/alerts/{aid}/rearm")
        assert r_rearm.status_code == 200
        assert r_rearm.json()["trigger_count"] >= 2

        # Clear triggered via static DELETE route (must NOT collide with /{alert_id}!)
        r_clear = client.delete("/api/v1/alerts/triggered")
        assert r_clear.status_code == 200
        assert r_clear.json()["cleared_count"] >= 1
    finally:
        manager.alerts.rules = saved
        manager.alerts._save = old_save
