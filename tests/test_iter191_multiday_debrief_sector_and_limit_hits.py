from __future__ import annotations

import asyncio

from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.models import SimulateDaysRequest, StockMeta


def test_iter191_multiday_debrief_excludes_indices_and_tracks_sector_and_limit_hits():
    async def _run():
        mgr = MarketManager()
        # Inject clean deterministic tradable stocks + a benchmark index into watchlist
        metas = {
            "sh600519": StockMeta(
                symbol="sh600519",
                code="600519",
                market="SH",
                name="贵州茅台",
                board="MAIN",
                limit_pct=0.10,
                prev_close=1500.0,
                limit_up=1650.0,
                limit_down=1350.0,
                sector="白酒消费",
                float_market_cap_yi=18000.0,
                avg_daily_turnover_yi=40.0,
            ),
            "sz300027": StockMeta(
                symbol="sz300027",
                code="300027",
                market="SZ",
                name="ST华谊",
                board="CHINEXT",
                limit_pct=0.20,
                prev_close=2.50,
                limit_up=3.00,
                limit_down=2.00,
                sector="影视传媒",
                float_market_cap_yi=55.0,
                avg_daily_turnover_yi=1.2,
            ),
            "sh000001": StockMeta(
                symbol="sh000001",
                code="000001",
                market="SH",
                name="上证指数",
                board="MAIN",
                limit_pct=0.10,
                prev_close=3400.0,
                limit_up=3740.0,
                limit_down=3060.0,
                sector="大盘指数",
                float_market_cap_yi=0.0,
                avg_daily_turnover_yi=0.0,
            ),
        }
        mgr.watchlist = ["sh600519", "sz300027", "sh000001"]
        mgr.metas.update(metas)
        mgr.sim_engines["sh600519"] = SimStockEngine(meta=metas["sh600519"], initial_price=1500.0, seed=19101)
        mgr.sim_engines["sz300027"] = SimStockEngine(meta=metas["sz300027"], initial_price=2.50, seed=19102)
        mgr.sim_engines["sh000001"] = SimStockEngine(meta=metas["sh000001"], initial_price=3400.0, seed=19103)

        # Avoid disk writes and network fetches during deterministic unit test
        mgr._save_state = lambda force=False: None  # type: ignore[method-assign]

        async def _fake_ensure(raw: str) -> StockMeta:
            return mgr.metas[raw]

        mgr.ensure_symbol = _fake_ensure  # type: ignore[method-assign]

        res = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=5, symbols=[], advance_account_day=True))
        syms = [it.symbol for it in res.items]
        assert "sh000001" not in syms, "Benchmark index must be excluded from default multi-day simulation"
        assert set(syms) == {"sh600519", "sz300027"}
        assert res.days_simulated == 5
        assert res.total_limit_up_hits == sum(it.limit_up_days for it in res.items)
        assert res.total_limit_down_hits == sum(it.limit_down_days for it in res.items)
        by_sym = {it.symbol: it for it in res.items}
        assert by_sym["sh600519"].sector == "白酒消费"
        assert by_sym["sz300027"].sector == "影视传媒"
        for it in res.items:
            assert it.stage_before_cn != ""
            assert it.stage_after_cn != ""
            assert it.limit_up_days >= 0 and it.limit_down_days >= 0
            assert it.kline_craftsmanship_score >= 60.0

    asyncio.run(_run())
