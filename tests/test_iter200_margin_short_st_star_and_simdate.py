import asyncio
from datetime import datetime
import pytest

from backend.engine.manager import MarketManager
from backend.engine.rules import CST
from backend.models import BuyToCoverRequest, MarketMode, ShortSellRequest, StockMeta


def _make_sim_manager() -> MarketManager:
    mgr = MarketManager()
    mgr.mode = MarketMode.SIM
    t_open = datetime(2026, 12, 11, 10, 25, 0, tzinfo=CST)
    for sim in mgr.sim_engines.values():
        sim.sim_clock = t_open
    asyncio.run(mgr.configure_margin(enabled=True, max_leverage=2.0, annual_rate_pct=8.35))
    return mgr


def test_iter200_st_short_sell_prohibited_by_csrc_rule():
    mgr = _make_sim_manager()
    # Register ST stock directly in metas for fast offline-deterministic verification
    mgr.metas["sz002024"] = StockMeta(
        symbol="sz002024",
        code="002024",
        name="ST易购",
        market="SZ",
        board="ST",
        limit_pct=0.10,
        prev_close=1.05,
        limit_up=1.16,
        limit_down=0.95,
    )
    with pytest.raises(ValueError, match="禁止融券卖出"):
        asyncio.run(mgr.short_sell_async(ShortSellRequest(symbol="sz002024", quantity=200)))


def test_iter200_star_short_sell_cover_lot_rules_and_sim_date_fills():
    mgr = _make_sim_manager()
    star_sym = "sh688981"
    assert mgr.metas[star_sym].board == "STAR"

    # 1. STAR short sell < 200 shares rejected
    with pytest.raises(ValueError, match="200"):
        asyncio.run(mgr.short_sell_async(ShortSellRequest(symbol=star_sym, quantity=100)))

    # 2. STAR short sell 350 shares succeeds and records sim_date/sim_time on FillRecord!
    res_s = asyncio.run(mgr.short_sell_async(ShortSellRequest(symbol=star_sym, quantity=350)))
    assert res_s.filled_qty == 350
    assert res_s.remaining_short_qty == 350
    latest_fill = mgr.account.fills[0]
    assert latest_fill.sim_date == "2026-12-11"
    assert latest_fill.sim_time.startswith("2026-12-11")

    # 3. Illegal partial buy-to-cover of 100 shares on 350-share STAR short MUST be rejected!
    with pytest.raises(ValueError, match="200"):
        asyncio.run(mgr.buy_to_cover_async(BuyToCoverRequest(symbol=star_sym, quantity=100)))

    # 4. Compliant partial buy-to-cover of 200 shares leaves 150 odd-lot short shares
    res_c1 = asyncio.run(mgr.buy_to_cover_async(BuyToCoverRequest(symbol=star_sym, quantity=200)))
    assert res_c1.filled_qty == 200
    assert res_c1.remaining_short_qty == 150
    cover_fill = mgr.account.fills[0]
    assert cover_fill.sim_date == "2026-12-11"

    # 5. Remaining 150-share STAR odd-lot short: partial cover of 100 rejected, full clearance of 150 succeeds!
    with pytest.raises(ValueError, match="一次性"):
        asyncio.run(mgr.buy_to_cover_async(BuyToCoverRequest(symbol=star_sym, quantity=100)))
    res_c2 = asyncio.run(mgr.buy_to_cover_async(BuyToCoverRequest(symbol=star_sym, quantity=150)))
    assert res_c2.filled_qty == 150
    assert res_c2.remaining_short_qty == 0
