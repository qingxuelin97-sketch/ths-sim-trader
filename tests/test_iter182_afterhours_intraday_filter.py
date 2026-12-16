import asyncio
from types import SimpleNamespace

from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.feed.ashare_feed import AShareFeedClient
from backend.models import IntradayPoint, LiveMarketWindResponse, MarketBreadthSnapshot, StockMeta


def test_iter182_afterhours_flat_tail_filtered_and_live_wind_breadth_overlay():
    # 1. Tencent minute/query feed with 15:01-15:30 after-hours fixed-price flat prints MUST be stripped
    client = AShareFeedClient()
    raw_rows = []
    px = 1530.0
    cum_v = 0
    for i in range(60):
        tot = 9 * 60 + 30 + i
        hh, mm = tot // 60, tot % 60
        px = round(px + (0.65 if i % 2 == 0 else -0.55), 2)
        cum_v += 500
        raw_rows.append(f"{hh:02d}{mm:02d} {px:.2f} {cum_v} {cum_v * px * 100:.2f}")
    # Add 30 after-hours 15:01-15:30 flat fixed-price prints (zero price change!)
    for m in range(1, 31):
        raw_rows.append(f"15{m:02d} {px:.2f} {cum_v} {cum_v * px * 100:.2f}")

    class FakeResp:
        status_code = 200
        def json(self):
            return {"data": {"sh600519": {"data": {"data": raw_rows}}}}

    class FakeClient:
        async def get(self, url: str):
            return FakeResp()

    client._get_client = lambda: FakeClient()  # type: ignore[method-assign]
    pts = asyncio.run(client.fetch_intraday("sh600519"))
    assert len(pts) == 60, f"Expected 60 regular-session bars (15:01-15:30 stripped), got {len(pts)}"
    assert all(p.time_str <= "15:00" for p in pts)

    # 2. SimStockEngine.apply_live_stylized_facts also strips after-hours flat prints so zero_ret_pct isn't inflated
    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1530.0, limit_up=1683.0, limit_down=1377.0,
    )
    eng = SimStockEngine(meta=meta, seed=182)
    dirty_pts = list(pts) + [
        IntradayPoint(time_str=f"15:{m:02d}", price=px, avg_price=px, volume_lots=0, turnover=0.0)
        for m in range(1, 31)
    ]
    facts = eng.apply_live_stylized_facts(dirty_pts)
    assert facts["n_minutes"] == 59, f"Expected 59 continuous returns, got {facts['n_minutes']}"
    assert facts["zero_ret_pct"] == 0.0, f"After-hours flat tail leaked into zero_ret_pct={facts['zero_ret_pct']}"

    # 3. get_live_market_wind overlays cached breadth counts when wind snapshot had 0/0
    mgr = MarketManager.__new__(MarketManager)
    mgr.mirror_live_wind = True
    mgr.live_shadow_enabled = False
    mgr.live_shadow_strength = 0.25
    mgr.indices = {}
    mgr._live_market_drift_bias = 0.0
    mgr._live_hot_concepts = []
    mgr._streak_ladder_cache = (0.0, None)
    mgr._breadth_cache = (
        1.0,
        MarketBreadthSnapshot(
            trade_date="2026-12-11", limit_up_count=65, limit_down_count=12, max_streak=5,
            limit_up_pool=[], limit_down_pool=[], updated_at=1.0, source="tencent",
        ),
    )
    mgr._live_wind_snapshot = LiveMarketWindResponse(
        timestamp=1.0, cst_time="15:00:00", market_phase="LIVE_CLOSED",
        mirror_live_wind=True, live_shadow_enabled=False, shadow_strength=0.25,
        index_composite_chg_pct=-1.2, live_limit_up_count=0, live_limit_down_count=0,
        live_max_streak=0, market_wind_regime="ROTATION", market_drift_bias_bps=0.0,
        hot_concepts=[], top_bull_sectors=[], top_bear_sectors=[], summary="ok",
    )
    wind = mgr.get_live_market_wind()
    assert wind.live_limit_up_count == 65
    assert wind.live_limit_down_count == 12
    assert wind.live_max_streak == 5
