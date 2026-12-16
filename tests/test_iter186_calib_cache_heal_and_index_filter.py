from __future__ import annotations

import asyncio
import json

from backend.engine.manager import MarketManager
from backend.feed.ashare_feed import AShareFeedClient
from backend.models import StockVolumeProfileResponse


def _mk_prof(
    sym: str,
    name: str,
    cap_tier: str,
    adv_20d_rmb: float,
    real_l1_to_l5_rmb: float,
    real_l1_share_pct: float,
    real_spread_bps: float,
) -> StockVolumeProfileResponse:
    return StockVolumeProfileResponse(
        symbol=sym,
        code=sym[2:],
        name=name,
        source="腾讯逐笔",
        updated_at=1700000000.0,
        cap_tier=cap_tier,
        float_cap_yi=120.0,
        adv_20d_rmb=adv_20d_rmb,
        adv_5d_rmb=adv_20d_rmb,
        adv_20d_lots=500000,
        avg_turnover_rate_20d_pct=3.2,
        realized_vol_20d_pct=38.0,
        real_daily_prints=3600,
        real_trades_per_min=15.0,
        tick_lots_p25=5,
        tick_lots_median=18,
        tick_lots_p75=50,
        tick_lots_p90=120,
        avg_trade_rmb=35000.0,
        retail_trade_share_pct=52.0,
        big_trade_share_pct=18.0,
        real_l1_to_l5_rmb=real_l1_to_l5_rmb,
        real_l1_share_pct=real_l1_share_pct,
        real_spread_bps=real_spread_bps,
        real_level_weights=[1.1, 1.0, 1.0, 0.95, 0.95],
    )


def test_iter186_calib_report_excludes_indices_and_heals_poisoned_l5_cache(tmp_path):
    # 1. Default get_live_calibration_report must exclude non-tradable benchmark indices (e.g. sh000001)
    mgr = MarketManager()
    rep = mgr.get_live_calibration_report()
    syms = {x.symbol for x in rep.items}
    assert "sh000001" not in syms
    assert "sh000300" not in syms
    assert all("指数" not in x.name for x in rep.items)

    # 2. Poisoned pre-Iter-175 L5 cache (>¥50M AND >12% ADV, e.g. 电科网安 ¥2.78亿 / 13.6亿 = 20.3%)
    #    must be auto-healed to 0.0 instead of poisoning _live_l5_avg_rmb_ema,
    #    while legitimate low-priced ST stock cache (e.g. ST易购 ¥1869万) is preserved!
    client = AShareFeedClient()
    client._market_cache_dir = tmp_path

    poisoned = _mk_prof("sz002268", "电科网安", "MID", 1_365_552_000.0, 277_808_000.0, 46.3, 4.1)
    (tmp_path / "vol_profile_sz002268.json").write_text(
        json.dumps(poisoned.model_dump(), ensure_ascii=False), encoding="utf-8"
    )

    st_legit = _mk_prof("sz002024", "ST易购", "MID", 23_065_000.0, 18_692_000.0, 37.3, 98.0)
    (tmp_path / "vol_profile_sz002024.json").write_text(
        json.dumps(st_legit.model_dump(), ensure_ascii=False), encoding="utf-8"
    )

    async def _no_net(*args, **kwargs):
        return []

    async def _no_quote(*args, **kwargs):
        return {}

    client.fetch_live_ticks = _no_net  # type: ignore[method-assign]
    client.fetch_quotes_batch = _no_quote  # type: ignore[method-assign]
    client.fetch_klines = _no_net  # type: ignore[method-assign]

    res_poisoned = asyncio.run(client.fetch_stock_volume_profile("sz002268", name="电科网安"))
    assert res_poisoned.real_l1_to_l5_rmb == 0.0, f"Poisoned ¥2.78亿 L5 cache should be healed, got {res_poisoned.real_l1_to_l5_rmb}"

    res_st = asyncio.run(client.fetch_stock_volume_profile("sz002024", name="ST易购"))
    assert res_st.real_l1_to_l5_rmb == 18_692_000.0, "Legitimate ¥1869万 ST L5 cache must be preserved"
