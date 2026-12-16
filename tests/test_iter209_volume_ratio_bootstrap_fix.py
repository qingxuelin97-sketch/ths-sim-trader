from datetime import datetime

from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import CST
from backend.models import IntradayPoint, OrderBookLevel, StockMeta


def test_morning_volume_ratio_excludes_prior_session_bootstrap_offset():
    """
    Regression for Iter 209:
    When seeding from a completed 15:00 prior-day live snapshot into a fresh 09:30 morning SIM session,
    `_bootstrap_turnover_offset` holds prior-day full-day turnover so `volume_ratio` MUST NOT clamp at 18.0!
    """
    meta = StockMeta(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        market="SH",
        board="MAIN",
        limit_pct=0.10,
        prev_close=1525.0,
        limit_up=1677.5,
        limit_down=1372.5,
        base_liquidity_lots=40,
        float_cap_yi=19000.0,
        daily_turnover_yi=65.0,
    )
    sim = SimStockEngine(meta, initial_price=1525.0)
    asks = [OrderBookLevel(price=1526.0 + i * 0.1, volume=5000, lots=50) for i in range(5)]
    bids = [OrderBookLevel(price=1525.0 - i * 0.1, volume=5000, lots=50) for i in range(5)]
    intraday = [
        IntradayPoint(time_str="09:30", price=1525.0, avg_price=1525.0, volume_lots=400, turnover=61_000_000.0),
        IntradayPoint(time_str="14:57", price=1530.0, avg_price=1527.0, volume_lots=300, turnover=45_900_000.0),
        IntradayPoint(time_str="15:00", price=1531.0, avg_price=1528.0, volume_lots=500, turnover=76_550_000.0),
    ]
    sim.seed_from_live_data(
        last_price=1531.0,
        prev_close=1525.0,
        open_price=1525.0,
        high_price=1535.0,
        low_price=1520.0,
        asks=asks,
        bids=bids,
        intraday=intraday,
        total_vol_shares=4_500_000,
        total_turnover=6_880_000_000.0,  # ¥68.8亿 full prior-day closed turnover!
        float_cap_yi=19000.0,
    )
    assert sim._bootstrap_turnover_offset == 6_880_000_000.0
    assert sim.sim_clock.hour == 9 and sim.sim_clock.minute == 30

    snap_open = sim.snapshot()
    # Before Iter 209 this falsely clamped at 18.0! Now it stays in authentic opening range (~0.5..4.0)!
    assert 0.3 <= snap_open.volume_ratio <= 5.0, f"Expected realistic morning volume_ratio, got {snap_open.volume_ratio}"

    # Advance 5 minutes with heavy real simulated volume surge -> volume_ratio genuinely climbs above opening baseline
    sim.sim_clock = datetime(2026, 12, 11, 10, 15, 0, tzinfo=CST)
    sim.total_turnover = sim._bootstrap_turnover_offset + sim._effective_daily_turnover_rmb() * 1.4
    snap_surge = sim.snapshot()
    assert snap_surge.volume_ratio > snap_open.volume_ratio * 1.5
    assert snap_surge.volume_ratio > 2.5
