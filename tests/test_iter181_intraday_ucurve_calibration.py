from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import intraday_volatility_profile_mult, intraday_volume_profile_mult
from backend.models import IntradayPoint, StockMeta


def test_iter181_empirical_intraday_ucurve_priors_and_clamps():
    # 1. Volume U-curve matches authentic A-share opening surge and closing rebound
    v_open = intraday_volume_profile_mult(9, 35)
    v_am = intraday_volume_profile_mult(10, 0)
    v_mid = intraday_volume_profile_mult(10, 45)
    v_lull = intraday_volume_profile_mult(13, 45)
    v_close = intraday_volume_profile_mult(14, 50)
    assert v_open > v_am * 2.0 and v_am > v_mid
    assert v_close > v_lull * 1.5

    # 2. Decoupled Volatility U-curve has authentic opening discovery burst while staying compressed at close
    s_open = intraday_volatility_profile_mult(9, 35)
    s_am = intraday_volatility_profile_mult(10, 0)
    s_close = intraday_volatility_profile_mult(14, 50)
    assert s_open > s_am * 1.35
    assert s_close < s_am and s_close < 0.72

    # 3. Empirical per-stock curve calibration preserves strong opening bursts up to 4.4x volume / 3.6x volatility
    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0,
    )
    eng = SimStockEngine(meta=meta, seed=181)
    pts: list[IntradayPoint] = []
    px = 1500.0
    for m_off in range(120):
        tot = 9 * 60 + 30 + m_off
        hh, mm = tot // 60, tot % 60
        is_open = m_off < 15
        px *= 1.0 + (0.0045 if (m_off % 2 == 0) else -0.0045) * (3.2 if is_open else 0.7)
        vol = 4200 if is_open else 800
        pts.append(IntradayPoint(time_str=f"{hh:02d}:{mm:02d}", price=round(px, 2), avg_price=1500.0, volume_lots=vol, turnover=round(px * vol * 100.0, 2)))
    eng._calibrate_empirical_intraday_curve(pts)
    assert len(eng._empirical_intraday_buckets) == 16
    assert eng._empirical_intraday_buckets[0] > 3.2, f"Opening empirical volume bucket should exceed old 3.2 cap, got {eng._empirical_intraday_buckets[0]}"
    assert eng._stock_intraday_mult(9, 35) > 3.1
    assert eng._stock_intraday_vol_mult(9, 35) > 2.2
