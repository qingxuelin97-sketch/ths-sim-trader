import asyncio
import pytest

from backend.engine.manager import MarketManager
from backend.models import (
    BasketOrderLeg,
    BasketOrderRequest,
    CreatePairsAlgoRequest,
    OrderType,
    PlaceOrderRequest,
    RebalanceRequest,
    Side,
)


def test_iter201_rebalance_custom_weights_honored_when_mode_default():
    """Passing target_weights with default weighting_mode must auto-promote to CUSTOM, never silently equal-weight."""

    async def _run():
        mgr = MarketManager()
        await mgr.ensure_symbol("sh600519")
        await mgr.ensure_symbol("sh600036")
        res = await mgr.rebalance_portfolio_async(
            RebalanceRequest(
                target_weights={"sh600519": 0.70, "sh600036": 0.30},
                cash_reserve_pct=5.0,
                dry_run=True,
            )
        )
        assert res.weighting_mode == "CUSTOM"
        w_mt = res.target_weights_pct["sh600519"]
        w_cmb = res.target_weights_pct["sh600036"]
        assert abs(w_mt - 66.5) < 0.2, f"Expected ~66.5%, got {w_mt}"
        assert abs(w_cmb - 28.5) < 0.2, f"Expected ~28.5%, got {w_cmb}"
        assert w_mt > w_cmb * 2.0

    asyncio.run(_run())


def test_iter201_basket_sell_first_rotation_and_star_odd_lot_sell_notional():
    """Mixed BUY+SELL basket must execute SELL first to fund BUY while preserving result index order, and support STAR odd-lot notional sell."""

    async def _run():
        mgr = MarketManager()
        await mgr.ensure_symbol("sh600036")
        await mgr.ensure_symbol("sz000001")
        await mgr.ensure_symbol("sh688981")

        # 1. Buy sh600036 (3000 shares) and sh688981 (337 shares), then advance day for T+1 unlock
        r1 = await mgr.place_order(
            PlaceOrderRequest(symbol="sh600036", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=3000)
        )
        assert r1.filled_quantity == 3000
        r_star = await mgr.place_order(
            PlaceOrderRequest(symbol="sh688981", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=337)
        )
        assert r_star.filled_quantity == 337
        await mgr.advance_trading_day()

        # Trim 200 shares of sh688981 to leave an authentic 137-share STAR odd lot
        r_trim = await mgr.place_order(
            PlaceOrderRequest(symbol="sh688981", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=200)
        )
        assert r_trim.filled_quantity == 200
        assert mgr.account.positions["sh688981"].total_qty == 137

        # Test STAR odd-lot SELL by target_notional_rmb -> MUST clear exact 137 shares!
        odd_res = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[BasketOrderLeg(symbol="sh688981", side=Side.SELL, target_notional_rmb=10_000.0)],
                dry_run=False,
            )
        )
        assert odd_res.accepted_legs == 1
        assert odd_res.results[0].resolved_quantity == 137
        assert odd_res.results[0].filled_qty == 137
        assert "sh688981" not in mgr.account.positions or mgr.account.positions["sh688981"].total_qty == 0

        # 2. Drain available cash to ¥5,000 so BUY sz000001 (¥40,000) CANNOT succeed unless SELL sh600036 (3000 shares) runs FIRST!
        mgr.account.available_cash = 5_000.0
        # Caller puts BUY at index 0 and SELL at index 1!
        rot_dry = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, target_notional_rmb=40_000.0),
                    BasketOrderLeg(symbol="sh600036", side=Side.SELL, quantity=3000),
                ],
                dry_run=True,
                atomic_precheck=True,
            )
        )
        assert rot_dry.accepted_legs == 2
        assert rot_dry.results[0].symbol == "sz000001" and rot_dry.results[0].side == Side.BUY
        assert rot_dry.results[1].symbol == "sh600036" and rot_dry.results[1].side == Side.SELL

        rot_exec = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, target_notional_rmb=40_000.0),
                    BasketOrderLeg(symbol="sh600036", side=Side.SELL, quantity=3000),
                ],
                dry_run=False,
                atomic_precheck=True,
            )
        )
        assert rot_exec.accepted_legs == 2
        assert rot_exec.results[0].symbol == "sz000001" and rot_exec.results[0].filled_qty > 0
        assert rot_exec.results[1].symbol == "sh600036" and rot_exec.results[1].filled_qty == 3000

    asyncio.run(_run())


def test_iter201_pairs_algo_star_sell_validation_and_exact_share_message():
    """PAIRS_TRIGGER must reject illegal STAR SELL qty (<200 when holding >=200) and format STAR fills in exact 股."""

    async def _run():
        mgr = MarketManager()
        await mgr.ensure_symbol("sh688981")
        await mgr.ensure_symbol("sh688256")

        # Hold 400 shares of sh688981 unlocked for T+1
        r_buy = await mgr.place_order(
            PlaceOrderRequest(symbol="sh688981", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=400)
        )
        assert r_buy.filled_quantity == 400
        await mgr.advance_trading_day()

        # Illegal STAR SELL qty=100 (<200 while holding 400) MUST raise ValueError at creation!
        with pytest.raises(ValueError, match="200"):
            await mgr.create_pairs_algo(
                CreatePairsAlgoRequest(
                    symbol_a="sh688256",
                    symbol_b="sh688981",
                    trigger_ratio_op="LTE",
                    trigger_ratio=999.0,
                    action_on_trigger="BUY_A_SELL_B",
                    qty_a=200,
                    qty_b=100,
                )
            )

        # Valid STAR odd-increment pair (213 buy A, 225 sell B) MUST create, trigger, and format exact 股!
        pa = mgr.get_orderbook("sh688256").last_price
        pb = mgr.get_orderbook("sh688981").last_price
        cur_ratio = pa / max(0.01, pb)
        rec = await mgr.create_pairs_algo(
            CreatePairsAlgoRequest(
                symbol_a="sh688256",
                symbol_b="sh688981",
                trigger_ratio_op="LTE",
                trigger_ratio=round(cur_ratio * 1.25, 4),
                action_on_trigger="BUY_A_SELL_B",
                qty_a=213,
                qty_b=225,
            )
        )
        await mgr.evaluate_algo_tasks()
        done = mgr.algo_tasks[rec.task_id]
        assert done.status == "COMPLETED"
        assert done.executed_quantity == 438
        assert "438股" in done.last_message

    asyncio.run(_run())
