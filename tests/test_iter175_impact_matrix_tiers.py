import asyncio
from types import SimpleNamespace

from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import validate_continuous_orderbook
from backend.models import ImpactMatrixRequest, StockMeta


def test_iter175_validate_orderbook_rejects_one_sided_wall_and_tier_impact_matrix():
    # 1. Extreme 48:1 one-sided ask wall (e.g., 002268 电科网安 real closing block) MUST be rejected
    bids_normal = [(24.57, 161900), (24.56, 137100), (24.55, 131000), (24.54, 24000), (24.53, 5500)]
    asks_wall = [(24.58, 10301500), (24.59, 6355700), (24.60, 3891200), (24.61, 1286900), (24.62, 302200)]
    ok_wall, avg_wall, _l1p, _spr, _w = validate_continuous_orderbook(
        asks=asks_wall,
        bids=bids_normal,
        last_price=24.58,
        limit_down=22.12,
        limit_up=27.04,
    )
    assert ok_wall is False, "48:1 one-sided sell wall must NOT pollute symmetric L5 depth calibration"

    # 2. Moderate 6:1 imbalance is still accepted, but avg_l5 is winsorized (capped at 3.5x lighter side)
    asks_mod = [(10.01, 60000), (10.02, 60000), (10.03, 60000), (10.04, 60000), (10.05, 60000)]
    bids_mod = [(10.00, 10000), (9.99, 10000), (9.98, 10000), (9.97, 10000), (9.96, 10000)]
    ok_mod, avg_mod, _l1_m, spr_m, w_m = validate_continuous_orderbook(
        asks=asks_mod,
        bids=bids_mod,
        last_price=10.00,
        limit_down=9.00,
        limit_up=11.00,
    )
    assert ok_mod is True
    assert spr_m > 0
    assert len(w_m) == 5
    b5_rmb = sum(p * q for p, q in bids_mod)
    a5_rmb = sum(p * q for p, q in asks_mod)
    raw_mean = (a5_rmb + b5_rmb) / 2.0
    assert avg_mod < raw_mean * 0.75, f"Expected winsorized avg_l5 ({avg_mod}) < raw mean ({raw_mean})"

    # 3. Stratified cross-tier ImpactMatrix sampling & tier_summary aggregation
    mgr = MarketManager.__new__(MarketManager)
    mgr.mode = SimpleNamespace(value="SIM")
    # Import real MarketMode enum for exact equality
    from backend.models import MarketMode
    mgr.mode = MarketMode.SIM
    mgr.watchlist = ["sh000001", "sh600519", "sz002594", "sz000721", "sz300027"]
    mgr.metas = {
        "sh000001": StockMeta(symbol="sh000001", code="000001", name="上证指数", market="SH", board="MAIN", limit_pct=0.10, prev_close=3400.0, limit_up=3740.0, limit_down=3060.0, float_cap_yi=500000.0, daily_turnover_yi=5000.0),
        "sh600519": StockMeta(symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN", limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0, float_cap_yi=18800.0, daily_turnover_yi=65.0),
        "sz002594": StockMeta(symbol="sz002594", code="002594", name="比亚迪", market="SZ", board="MAIN", limit_pct=0.10, prev_close=280.0, limit_up=308.0, limit_down=252.0, float_cap_yi=3200.0, daily_turnover_yi=18.0),
        "sz000721": StockMeta(symbol="sz000721", code="000721", name="西安饮食", market="SZ", board="MAIN", limit_pct=0.10, prev_close=9.5, limit_up=10.45, limit_down=8.55, float_cap_yi=52.0, daily_turnover_yi=1.8),
        "sz300027": StockMeta(symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="ST", limit_pct=0.20, prev_close=1.30, limit_up=1.56, limit_down=1.04, float_cap_yi=32.0, daily_turnover_yi=0.30),
    }
    mgr.sim_engines = {}
    for sym, meta in mgr.metas.items():
        eng = SimStockEngine(meta=meta, seed=42)
        eng._daily_turnover_rmb = meta.daily_turnover_yi * 1e8
        eng._adv_20d_rmb = meta.daily_turnover_yi * 1e8
        eng._base_fcap_yi = meta.float_cap_yi
        eng._init_supply_budgets()
        eng._seed_orderbook()
        mgr.sim_engines[sym] = eng

    async def fake_ensure(s: str):
        return mgr.metas[s]

    mgr.ensure_symbol = fake_ensure  # type: ignore[method-assign]
    mgr.get_orderbook = lambda s: mgr.sim_engines[s].snapshot()  # type: ignore[method-assign]

    resp = asyncio.run(
        mgr.compute_impact_matrix_async(
            ImpactMatrixRequest(symbols=[], order_rmb=3_000_000.0, hydrate_real_volume=False)
        )
    )
    returned_syms = [r.symbol for r in resp.rows]
    assert "sh000001" not in returned_syms, "Non-tradable market index must be excluded from default impact matrix"
    assert set(returned_syms) == {"sh600519", "sz002594", "sz000721", "sz300027"}

    tiers = [t.cap_tier for t in resp.tier_summary]
    assert tiers == ["MICRO", "SMALL", "MID", "MEGA"], f"Expected canonical tier order, got {tiers}"
    micro_t = resp.tier_summary[0]
    mega_t = resp.tier_summary[-1]
    assert micro_t.avg_band_1pct_rmb < mega_t.avg_band_1pct_rmb * 0.05
    assert (micro_t.avg_sell_slippage_bps > mega_t.avg_sell_slippage_bps) or (micro_t.exhaustion_count > mega_t.exhaustion_count)
