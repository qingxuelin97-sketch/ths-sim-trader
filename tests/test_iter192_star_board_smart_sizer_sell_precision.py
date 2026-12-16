from __future__ import annotations

from backend.engine.execution_sim import compute_smart_order_size
from backend.engine.microstructure import SimStockEngine
from backend.models import Side, SmartOrderSizeRequest, StockMeta


def test_iter192_star_board_smart_sizer_1_share_sell_and_buy_precision():
    meta = StockMeta(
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
    eng = SimStockEngine(meta=meta, initial_price=120.0, seed=19201)
    snap = eng.snapshot()

    # 1. Partial STAR sell of a 650-share position under target_notional=¥30,000 (~250 shares)
    # should preserve exact 1-share STAR increment (>=200 shares) instead of rounding down to 200!
    res_partial_sell = compute_smart_order_size(
        meta=meta,
        book=eng.book,
        snap=snap,
        req=SmartOrderSizeRequest(
            symbol="sh688981",
            side=Side.SELL,
            target_notional_rmb=30_000.0,
            max_slippage_bps=30.0,
            max_book_participation_pct=35.0,
        ),
        account_equity_rmb=1_000_000.0,
        available_cash_rmb=500_000.0,
        available_sell_qty=650,
        cap_tier="MEGA",
        source_mode="SIM",
    )
    assert res_partial_sell.recommended_quantity >= 200
    assert res_partial_sell.recommended_quantity < 650
    assert res_partial_sell.recommended_quantity % 100 != 0 or abs(res_partial_sell.recommended_quantity - round(30_000.0 / snap.bids[0].price)) <= 2

    # 2. Odd-lot STAR holding (<200 shares, e.g. 137 shares) must recommend full 137-share clearance
    res_odd_sell = compute_smart_order_size(
        meta=meta,
        book=eng.book,
        snap=snap,
        req=SmartOrderSizeRequest(
            symbol="sh688981",
            side=Side.SELL,
            target_notional_rmb=10_000.0,
            max_slippage_bps=30.0,
            max_book_participation_pct=35.0,
        ),
        account_equity_rmb=1_000_000.0,
        available_cash_rmb=500_000.0,
        available_sell_qty=137,
        cap_tier="MEGA",
        source_mode="SIM",
    )
    assert res_odd_sell.recommended_quantity == 137

    # 3. STAR buy with target_notional=¥28,500 (~237 shares) preserves 1-share precision (>=200)
    res_buy = compute_smart_order_size(
        meta=meta,
        book=eng.book,
        snap=snap,
        req=SmartOrderSizeRequest(
            symbol="sh688981",
            side=Side.BUY,
            target_notional_rmb=28_500.0,
            max_slippage_bps=30.0,
            max_book_participation_pct=35.0,
        ),
        account_equity_rmb=1_000_000.0,
        available_cash_rmb=500_000.0,
        available_sell_qty=0,
        cap_tier="MEGA",
        source_mode="SIM",
    )
    assert 220 <= res_buy.recommended_quantity <= 250
    assert res_buy.recommended_quantity % 100 != 0
