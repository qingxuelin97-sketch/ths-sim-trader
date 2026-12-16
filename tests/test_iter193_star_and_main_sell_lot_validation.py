from __future__ import annotations

from backend.engine.account import PositionLedger, TradingAccount
from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import validate_sell_quantity
from backend.models import OrderType, PlaceOrderRequest, Side, StockMeta


def test_iter193_authentic_star_and_main_sell_lot_validation():
    # 1. Unit rules matrix for STAR (科创板) vs MAIN (主板)
    assert validate_sell_quantity("STAR", 250, 650)[0] is True
    assert validate_sell_quantity("STAR", 237, 237)[0] is True
    assert validate_sell_quantity("STAR", 137, 137)[0] is True
    ok_star_sub200, err_star_sub200 = validate_sell_quantity("STAR", 100, 237)
    assert ok_star_sub200 is False and "200" in err_star_sub200

    assert validate_sell_quantity("MAIN", 100, 300)[0] is True
    assert validate_sell_quantity("MAIN", 237, 237)[0] is True
    assert validate_sell_quantity("MAIN", 150, 300)[0] is False

    # 2. PaperAccount.validate_and_freeze_order honors STAR 1-share >=200 sells and blocks illegal <200 partial sells
    acct = TradingAccount(initial_cash=1_000_000.0)
    pos = PositionLedger(symbol="sh688981", name="中芯国际")
    pos.total_qty = 650
    pos.total_cost = 650 * 120.0
    acct.positions["sh688981"] = pos

    ok_bad, err_bad, _ = acct.validate_and_freeze_order(
        "sh688981", "中芯国际", Side.SELL, OrderType.LIMIT, 120.0, 100, board="STAR"
    )
    assert ok_bad is False and "200" in err_bad
    assert pos.frozen_sell_qty == 0

    ok_good, err_good, _ = acct.validate_and_freeze_order(
        "sh688981", "中芯国际", Side.SELL, OrderType.LIMIT, 120.0, 251, board="STAR"
    )
    assert ok_good is True and err_good == ""
    assert pos.frozen_sell_qty == 251

    # 3. MarketManager.preview_order rejects illegal STAR partial sell (<200) and allows 251-share STAR partial sell
    mgr = MarketManager()
    meta_star = StockMeta(
        symbol="sh688981",
        code="688981",
        market="SH",
        name="中芯国际",
        board="STAR",
        limit_pct=0.20,
        prev_close=120.0,
        limit_up=144.0,
        limit_down=96.0,
        sector="半导体",
        float_market_cap_yi=2400.0,
        avg_daily_turnover_yi=65.0,
    )
    mgr.metas["sh688981"] = meta_star
    mgr.sim_engines["sh688981"] = SimStockEngine(meta=meta_star, initial_price=120.0, seed=19301)
    p2 = PositionLedger(symbol="sh688981", name="中芯国际")
    p2.total_qty = 650
    p2.total_cost = 650 * 120.0
    mgr.account.positions["sh688981"] = p2

    pv_bad = mgr.preview_order(
        PlaceOrderRequest(symbol="sh688981", side=Side.SELL, order_type=OrderType.LIMIT, price=120.0, quantity=100)
    )
    assert pv_bad.can_submit is False and "200" in pv_bad.reject_reason

    pv_good = mgr.preview_order(
        PlaceOrderRequest(symbol="sh688981", side=Side.SELL, order_type=OrderType.LIMIT, price=120.0, quantity=251)
    )
    assert pv_good.can_submit is True
