from __future__ import annotations

import asyncio
import time

from backend.engine.manager import MarketManager
from backend.models import IntradayPoint, LiveMarketWindResponse, MarketBreadthSnapshot


def test_iter185_corr_coldboot_no_synthetic_contamination_and_partial_wind_overlay():
    mgr = MarketManager()
    syms = mgr.watchlist[:12]

    # 1. Cold-boot state: all 12 stocks have < 9 realized _sim_min_series, while 2 stocks happen to hold
    #    45 synthetic linear intraday bars -> get_correlation_fidelity_async must NOT score those 2 synthetic
    #    series as a bogus 44-minute 0.965 correlation matrix (which used to crash CROSS_STOCK_CORR to 9.8)!
    for idx, s in enumerate(syms):
        eng = mgr.sim_engines[s]
        eng._sim_min_series.clear()
        eng._prev_day_sim_min_series.clear()
        if idx < 2:
            eng.intraday = [
                IntradayPoint(
                    time_str=f"09:{30 + i:02d}" if i < 30 else f"10:{i - 30:02d}",
                    price=10.0 + i * 0.02,
                    avg_price=10.0 + i * 0.01,
                    volume_lots=100,
                    turnover=100_000.0,
                )
                for i in range(45)
            ]
        else:
            eng.intraday = []

    res = asyncio.run(mgr.get_correlation_fidelity_async(symbols=syms, refresh_live=False))
    assert res.aligned_sim_minutes == 0, f"Expected cold-boot warmup 0m, got {res.aligned_sim_minutes}m (score={res.fidelity_score})"
    assert res.sim_avg_cross_sector_corr == 0.0

    # 2. Partial live-wind snapshot (limit_up=57, limit_down=0) must independently overlay limit_down=6 from breadth cache!
    mgr._live_wind_snapshot = LiveMarketWindResponse(
        timestamp=time.time(),
        cst_time="15:00:00",
        market_phase="LIVE_CLOSED",
        mirror_live_wind=True,
        live_shadow_enabled=False,
        shadow_strength=0.35,
        index_composite_chg_pct=-1.29,
        live_limit_up_count=57,
        live_limit_down_count=0,
        live_max_streak=0,
        summary="partial",
    )
    mgr._breadth_cache = (
        time.time(),
        MarketBreadthSnapshot(
            timestamp=time.time(),
            source="test",
            limit_up_count=57,
            limit_down_count=6,
            max_streak=5,
            limit_up_pool=[],
            limit_down_pool=[],
        ),
    )
    wind = mgr.get_live_market_wind()
    assert wind.live_limit_up_count == 57
    assert wind.live_limit_down_count == 6
    assert wind.live_max_streak == 5
