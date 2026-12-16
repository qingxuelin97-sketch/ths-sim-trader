import asyncio

from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.models import OrderStatus, OrderType, PlaceOrderRequest, Side, StockMeta


def test_iter203_st_margin_buy_prohibition_and_account_snapshot_margin_fields():
    """
    1) AccountSnapshot exposes live margin_enabled, max_leverage, margin_buying_power, margin_debt.
    2) CSRC/SSE/SZSE ST/*ST stocks are prohibited from margin buying (use_margin=True) in BOTH preview_order and place_order.
    3) Non-ST stock with low cash + margin enabled succeeds with use_margin=True and records live margin_debt on AccountSnapshot.
    """

    async def _run():
        mgr = MarketManager()
        # Snapshot starts with margin disabled
        snap0 = mgr.get_account_snapshot()
        assert snap0.margin_enabled is False
        assert snap0.margin_buying_power == 0.0
        assert snap0.margin_debt == 0.0

        # Register synthetic ST stock offline for instant test execution
        st_sym = "sz002024"
        st_meta = StockMeta(
            symbol=st_sym,
            code="002024",
            name="ST易购",
            market="SZ",
            board="ST",
            limit_pct=0.10,
            prev_close=1.05,
            limit_up=1.16,
            limit_down=0.95,
            float_cap_yi=95.0,
            daily_turnover_yi=1.2,
        )
        mgr.metas[st_sym] = st_meta
        mgr.sim_engines[st_sym] = SimStockEngine(st_meta)

        # Enable 2.0x margin
        await mgr.configure_margin(enabled=True, max_leverage=2.0)
        snap1 = mgr.get_account_snapshot()
        assert snap1.margin_enabled is True
        assert snap1.max_leverage == 2.0
        assert snap1.margin_buying_power > 500_000.0

        # 1. ST stock margin-buy MUST be rejected in BOTH preview_order AND place_order!
        pv_st = mgr.preview_order(
            PlaceOrderRequest(
                symbol=st_sym,
                side=Side.BUY,
                order_type=OrderType.BEST_5_IOC,
                quantity=1000,
                use_margin=True,
            )
        )
        assert pv_st.can_submit is False
        assert "禁止融资买入" in pv_st.reject_reason

        ord_st = await mgr.place_order(
            PlaceOrderRequest(
                symbol=st_sym,
                side=Side.BUY,
                order_type=OrderType.BEST_5_IOC,
                quantity=1000,
                use_margin=True,
            )
        )
        assert ord_st.status == OrderStatus.REJECTED
        assert "禁止融资买入" in ord_st.reject_reason

        # 2. Non-ST stock: hold collateral stock, drain cash to ¥5,000, verify cash-only fails while use_margin=True succeeds!
        sym = "sh600036"
        await mgr.ensure_symbol(sym)
        # First buy 10,000 shares as equity collateral (~¥350k-¥450k), then drain cash to ¥5,000
        init_o = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=10_000)
        )
        assert init_o.filled_quantity == 10_000
        mgr.account.available_cash = 5_000.0

        # Cash-only preview for 2,000 shares (~¥80k) MUST fail
        pv_cash = mgr.preview_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=2_000, use_margin=False)
        )
        assert pv_cash.can_submit is False

        # Margin-buy preview & execution MUST succeed and record margin_debt > 0!
        pv_m = mgr.preview_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=2_000, use_margin=True)
        )
        assert pv_m.can_submit is True, f"Expected margin preview pass, got {pv_m.reject_reason}"

        ord_m = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=2_000, use_margin=True)
        )
        assert ord_m.filled_quantity == 2_000
        snap2 = mgr.get_account_snapshot()
        assert snap2.margin_debt > 40_000.0, f"Expected live margin_debt > 40k, got {snap2.margin_debt}"

    asyncio.run(_run())
