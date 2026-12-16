import asyncio
from types import SimpleNamespace

from backend.engine.manager import MarketManager
from backend.models import KlineCampaignResponse, MarketMainlineResponse, StockMeta


def test_iter177_market_kline_audit_excludes_index_and_aggregates_ma_breadth():
    mgr = MarketManager.__new__(MarketManager)
    mgr.account = SimpleNamespace(trading_day=5)
    mgr.watchlist = ["sh000001", "sh600519", "sz300027", "sz000001"]
    mgr.metas = {
        "sh000001": StockMeta(symbol="sh000001", code="000001", name="上证指数", market="SH", board="MAIN", limit_pct=0.10, prev_close=3400.0, limit_up=3740.0, limit_down=3060.0),
        "sh600519": StockMeta(symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN", limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0),
        "sz300027": StockMeta(symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="ST", limit_pct=0.20, prev_close=1.30, limit_up=1.56, limit_down=1.04),
        "sz000001": StockMeta(symbol="sz000001", code="000001", name="平安银行", market="SZ", board="MAIN", limit_pct=0.10, prev_close=11.0, limit_up=12.1, limit_down=9.9),
    }

    def _mk_kc(symbol, name, board, cap_tier, lp, stage, stage_cn, ma_al, setup, setup_cn, score):
        return KlineCampaignResponse(
            timestamp=1.0,
            symbol=symbol, name=name, board=board, cap_tier=cap_tier,
            limit_pct=0.20 if board == "ST" else 0.10,
            last_price=lp, trading_day=5, total_campaign_days=12,
            stage=stage, stage_cn=stage_cn,
            day_in_stage=3, stage_duration=8,
            main_force_cost=lp * 0.96, main_force_pnl_pct=4.17,
            ma5=lp, ma10=lp * 0.99, ma20=lp * 0.98, ma60=lp * 0.95,
            ma_alignment=ma_al, macd_dif=0.1, macd_dea=0.05, macd_hist=0.1,
            macd_signal="BULL_HIST", boll_bandwidth_pct=8.5, box_low=lp * 0.92, box_high=lp * 1.05,
            active_setup=setup, active_setup_cn=setup_cn, today_script="TREND_RISE",
            today_script_cn="沿均线推进", today_vol_scale=1.15,
            closing_defense_ma=lp * 0.99, closing_defense_label="MA5护盘线",
            kline_craftsmanship_score=score, summary="ok",
        )

    fake_campaigns = {
        "sh600519": _mk_kc("sh600519", "贵州茅台", "MAIN", "MEGA", 1510.0, "TREND_MARKUP", "沿均线主升画线", "BULL_ALIGNED", "NONE", "常规周期推进", 93.5),
        "sz300027": _mk_kc("sz300027", "ST华谊", "ST", "MICRO", 1.28, "GOLDEN_PIT_SHAKEOUT", "破位黄金坑洗盘", "BEAR_ALIGNED", "GOLDEN_PIT_RECLAIM", "黄金坑下影试盘反包", 95.0),
        "sz000001": _mk_kc("sz000001", "平安银行", "MAIN", "MID", 11.12, "BOX_ACCUMULATION", "箱体缩量吸筹", "CONVERGING", "BOLL_SQUEEZE_BREAK", "布林带极致收口·放量开口突破", 94.0),
    }

    async def fake_get_kc(s: str):
        return fake_campaigns[s]

    mgr.get_kline_campaign_async = fake_get_kc  # type: ignore[method-assign]
    mgr.get_mainline_rotation = lambda: MarketMainlineResponse(  # type: ignore[method-assign]
        timestamp=1.0, trading_day=5, active_mainline_sector="白酒消费",
        mainline_phase="IGNITION", mainline_phase_cn="主线点火启动",
        day_in_theme=1, theme_duration=7, mainline_leader_symbol="sh600519",
        mainline_leader_name="贵州茅台", mainline_sector_peers=["sh600519"],
        defensive_counter_sector="人工智能", rotation_history=[], summary="ok",
    )

    resp = asyncio.run(mgr.get_market_kline_audit_async())
    assert [it.symbol for it in resp.items] == ["sh600519", "sz300027", "sz000001"], "Benchmark index must be excluded"
    assert resp.symbols_count == 3
    assert resp.active_setups_count == 2
    assert resp.stage_distribution == {
        "TREND_MARKUP": 1,
        "GOLDEN_PIT_SHAKEOUT": 1,
        "BOX_ACCUMULATION": 1,
    }
    assert resp.ma_alignment_distribution == {
        "BULL_ALIGNED": 1,
        "BEAR_ALIGNED": 1,
        "CONVERGING": 1,
    }
