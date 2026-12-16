import math
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import calc_price_limits
from backend.models import IntradayPoint, StockMeta


def _make_penny_st() -> SimStockEngine:
    pc = 1.02
    ld, lu = calc_price_limits(pc, 0.05)
    meta = StockMeta(
        symbol="sz002024",
        code="002024",
        market="sz",
        name="ST易购",
        board="ST",
        limit_pct=0.05,
        prev_close=pc,
        limit_down=ld,
        limit_up=lu,
        lot_size=100,
        float_cap_yi=80.0,
        market_cap_yi=80.0,
    )
    return SimStockEngine(meta, initial_price=pc, seed=212)


def test_uvol_full_rms_exact_and_fallback():
    sim = _make_penny_st()
    # Fallback when empirical buckets not yet loaded
    assert abs(sim._uvol_full_rms() - 1.08) < 1e-6

    # Flat empirical buckets = [1.0]*16 -> blended with prior yields well-defined RMS ~1.02..1.10
    sim._empirical_vol_buckets = [1.0] * 16
    rms_flat = sim._uvol_full_rms()
    assert 0.95 <= rms_flat <= 1.15

    # Steep empirical U-curve -> RMS strictly exceeds flat RMS
    sim._empirical_vol_buckets = [3.0, 2.0] + [0.6] * 12 + [1.5, 2.5]
    rms_steep = sim._uvol_full_rms()
    assert rms_steep > rms_flat + 0.15


def test_coarse_tick_penny_stock_roll_bounce_prevents_sigma_blowup():
    """
    Iter 212 Regression:
    On a ¥1.02 penny stock (1 tick = 98bp) whose real intraday 1m returns have 67% zero returns
    and ~55bp realized sigma solely from 1-tick bounce, latent fair_value volatility must subtract
    Roll (1984) bounce variance so SIM does NOT blow up to 120-206 bp/min!
    """
    sim = _make_penny_st()
    sim.sim_clock = datetime(2026, 12, 11, 9, 30, 0)

    # Construct 240 realistic 1-minute ¥1.02/¥1.03 penny-stock bars (~67% zero returns, ~55bp sigma)
    pts: list[IntradayPoint] = []
    px = 1.02
    for i in range(240):
        tot = (9 * 60 + 30 + i) if i < 120 else (13 * 60 + (i - 120))
        t_str = f"{tot // 60:02d}:{tot % 60:02d}"
        if i % 3 == 1:
            px = 1.03 if px == 1.02 else 1.02
        vol = 1200 if (i % 17 == 0) else 250
        pts.append(IntradayPoint(time_str=t_str, price=px, avg_price=px, volume_lots=vol, turnover=vol * 100 * px))

    sim._calibrate_empirical_intraday_curve(pts)
    live_f = sim.apply_live_stylized_facts(pts)
    assert 40.0 <= live_f["sigma_1m_bps"] <= 70.0
    # Initial calibration mult must stay controlled (not pegged at 4.2x ceiling!)
    assert sim._vol_calib_mult < 3.5, f"Expected Roll-adjusted cal < 3.5, got {sim._vol_calib_mult}"

    guard = 0
    while len(sim._sim_min_returns) < 60 and guard < 8000:
        sim.step(dt_sec=1.5)
        guard += 1
    sim_f = sim.get_sim_return_facts()
    assert sim_f["n_minutes"] >= 60
    assert 25.0 <= sim_f["sigma_1m_bps"] <= 95.0, (
        f"Coarse-tick penny stock sigma blew up: sim={sim_f['sigma_1m_bps']:.1f}bp vs live={live_f['sigma_1m_bps']:.1f}bp"
    )


def test_normal_bluechip_uvol_rms_keeps_full_session_sigma_on_target():
    """
    Verify RMS normalization keeps a liquid blue-chip stock's realized 120m 1m sigma closely aligned
    with its empirical target without +25-35% systematic U-curve overshoot.
    """
    pc = 100.0
    ld, lu = calc_price_limits(pc, 0.10)
    meta = StockMeta(
        symbol="sh600036",
        code="600036",
        market="sh",
        name="招商银行",
        board="MAIN",
        limit_pct=0.10,
        prev_close=pc,
        limit_down=ld,
        limit_up=lu,
        lot_size=100,
        float_cap_yi=9000.0,
        market_cap_yi=9000.0,
    )
    sim = SimStockEngine(meta, initial_price=pc, seed=2120)
    sim.sim_clock = datetime(2026, 12, 11, 9, 30, 0)

    # Synthetic 240-bar intraday series with ~14bp 1m sigma & realistic U-curve
    import random
    rng = random.Random(42)
    pts: list[IntradayPoint] = []
    px = pc
    for i in range(240):
        tot = (9 * 60 + 30 + i) if i < 120 else (13 * 60 + (i - 120))
        t_str = f"{tot // 60:02d}:{tot % 60:02d}"
        u = 2.0 if i < 15 else (0.75 if 60 <= i < 180 else 1.35)
        px = round(max(ld, min(lu, px * math.exp(rng.gauss(0.0, 0.0012 * u)))), 2)
        vol = max(100, int(600 * u * math.exp(rng.gauss(0.0, 0.55))))
        pts.append(IntradayPoint(time_str=t_str, price=px, avg_price=px, volume_lots=vol, turnover=vol * 100 * px))

    sim._calibrate_empirical_intraday_curve(pts)
    live_f = sim.apply_live_stylized_facts(pts)

    guard = 0
    while len(sim._sim_min_returns) < 120 and guard < 15000:
        sim.step(dt_sec=1.5)
        guard += 1
    sim_f = sim.get_sim_return_facts()
    ratio = sim_f["sigma_1m_bps"] / max(1.0, live_f["sigma_1m_bps"])
    assert 0.65 <= ratio <= 1.45, (
        f"Expected blue-chip 120m sigma ratio in [0.65, 1.45], got {ratio:.2f} "
        f"(sim={sim_f['sigma_1m_bps']:.1f} vs live={live_f['sigma_1m_bps']:.1f})"
    )
