import math
import time
from types import SimpleNamespace

from backend.engine.manager import MarketManager
from backend.engine.risk_factors import compute_pairs_analysis
from backend.models import KlineBar, PairsAnalyzeRequest, ShortlineRadarEvent, StockMeta


def test_iter176_pairs_z_crossings_and_shortline_radar_index_filter():
    # 1. Cointegrated mean-reverting pair produces valid series, z_crossing_count & max_abs_zscore
    meta_a = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0,
    )
    meta_b = StockMeta(
        symbol="sz000858", code="000858", name="五粮液", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=150.0, limit_up=165.0, limit_down=135.0,
    )
    bars_a: list[KlineBar] = []
    bars_b: list[KlineBar] = []
    for i in range(60):
        day = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        pb = 140.0 * math.exp(0.002 * i + 0.03 * math.sin(i * 0.2))
        # Mean-reverting oscillatory log-spread around 1.0 * log(pb) + log(10)
        osc = 0.045 * math.sin(i * 0.55)
        pa = 10.0 * pb * math.exp(osc)
        bars_a.append(KlineBar(time=day, open=pa, high=pa * 1.01, low=pa * 0.99, close=pa, volume_lots=5000, turnover=pa * 500000))
        bars_b.append(KlineBar(time=day, open=pb, high=pb * 1.01, low=pb * 0.99, close=pb, volume_lots=15000, turnover=pb * 1500000))

    res = compute_pairs_analysis(
        meta_a=meta_a,
        bars_a=bars_a,
        price_a=bars_a[-1].close,
        meta_b=meta_b,
        bars_b=bars_b,
        price_b=bars_b[-1].close,
        req=PairsAnalyzeRequest(symbol_a="sh600519", symbol_b="sz000858", lookback_days=60),
    )
    assert len(res.series) == 45
    assert res.z_crossing_count >= 5, f"Expected frequent zero-crossings on mean-reverting pair, got {res.z_crossing_count}"
    assert res.max_abs_zscore >= 1.2
    assert abs(res.max_abs_zscore - max(abs(pt.zscore) for pt in res.series)) < 1e-3

    # 2. Shortline radar excludes non-tradable benchmark index sh000001 from default market-wide stream
    mgr = MarketManager.__new__(MarketManager)
    mgr.metas = {
        "sh000001": StockMeta(symbol="sh000001", code="000001", name="上证指数", market="SH", board="MAIN", limit_pct=0.10, prev_close=3400.0, limit_up=3740.0, limit_down=3060.0),
        "sz300027": StockMeta(symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="ST", limit_pct=0.20, prev_close=1.30, limit_up=1.56, limit_down=1.04),
    }
    now_ts = time.time()
    idx_ev = ShortlineRadarEvent(
        event_id="ev-idx", timestamp=now_ts, time_str="09:31:00",
        symbol="sh000001", name="上证指数", cap_tier="MEGA", event_type="BIG_BUY_SWEEP", label_cn="大笔买入",
        direction="BULL", price=3600.0, change_pct=0.5, volume_lots=19000, detail="index synthetic sweep",
    )
    stk_ev = ShortlineRadarEvent(
        event_id="ev-stk", timestamp=now_ts - 1.0, time_str="09:30:59",
        symbol="sz300027", name="ST华谊", cap_tier="MICRO", event_type="BIG_BUY_SWEEP", label_cn="大笔买入",
        direction="BULL", price=1.35, change_pct=3.85, volume_lots=2500, detail="real stock sweep",
    )
    mgr.sim_engines = {
        "sh000001": SimpleNamespace(radar_events=[idx_ev]),
        "sz300027": SimpleNamespace(radar_events=[stk_ev]),
    }

    all_radar = mgr.get_shortline_radar(limit=20)
    assert [e.symbol for e in all_radar.events] == ["sz300027"], "Default shortline radar must exclude sh000001 index"

    explicit_idx = mgr.get_shortline_radar(symbol="sh000001", limit=20)
    assert [e.symbol for e in explicit_idx.events] == ["sh000001"], "Explicit symbol query still works"
