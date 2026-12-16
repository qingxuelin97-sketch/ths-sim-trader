import asyncio

from backend.engine.account import PositionLedger
from backend.engine.manager import MarketManager
from backend.engine.rules import validate_sell_quantity
from backend.models import MarginConfigRequest, Side, SmartOrderSizeRequest


def _make_mgr() -> MarketManager:
    mgr = MarketManager()
    # Use a deterministic fresh state in memory without reading/writing real disk persistence
    mgr._save_state = lambda *a, **kw: None  # type: ignore[method-assign]
    return mgr


def test_smart_sizer_sell_with_t1_position_no_method_crash():
    """Regression for Iter 205 crash bug: pos.available_qty was a bound method, not an int!"""
    mgr = _make_mgr()
    sym = "sz002594"  # 比亚迪 (Main/SZSE)
    mgr.account.t_plus_1_enabled = True
    pos = PositionLedger(sym, "比亚迪")
    pos.total_qty = 1000
    pos.today_bought_qty = 400  # 600 sellable under T+1
    pos.frozen_sell_qty = 100   # 500 actually available
    pos.total_cost = 1000 * 250.0
    mgr.account.positions[sym] = pos

    req = SmartOrderSizeRequest(
        symbol=sym,
        side=Side.SELL,
        risk_budget_pct=5.0,
        stop_loss_pct=2.0,
        max_slippage_bps=100.0,
        source_mode="SIM",
    )
    res = asyncio.run(mgr.compute_smart_order_size_async(req))
    assert res.side == Side.SELL
    assert 0 < res.recommended_quantity <= 500
    ok, err = validate_sell_quantity(res.board, res.recommended_quantity, 500)
    assert ok, err


def test_smart_sizer_star_partial_sell_and_oddlot_full_clearance():
    """STAR board partial SELL must stay >=200 shares; odd-lot (<200) must clear all at once."""
    mgr = _make_mgr()
    sym = "sh688981"  # 中芯国际 (STAR)
    mgr.account.t_plus_1_enabled = True

    # Case 1: Holding 450 sellable shares with tiny risk budget (trying to size <200)
    pos = PositionLedger(sym, "中芯国际")
    pos.total_qty = 450
    pos.today_bought_qty = 0
    pos.total_cost = 450 * 90.0
    mgr.account.positions[sym] = pos

    req_partial = SmartOrderSizeRequest(
        symbol=sym,
        side=Side.SELL,
        risk_budget_pct=0.2,
        stop_loss_pct=10.0,
        max_slippage_bps=50.0,
        source_mode="SIM",
    )
    res_p = asyncio.run(mgr.compute_smart_order_size_async(req_partial))
    assert res_p.board == "STAR"
    assert res_p.recommended_quantity >= 200
    ok_p, err_p = validate_sell_quantity("STAR", res_p.recommended_quantity, 450)
    assert ok_p, err_p

    # Case 2: Odd-lot 137 sellable shares (<200) -> MUST recommend exact 137 full clearance!
    pos.total_qty = 137
    req_odd = SmartOrderSizeRequest(
        symbol=sym,
        side=Side.SELL,
        risk_budget_pct=2.0,
        stop_loss_pct=3.0,
        max_slippage_bps=50.0,
        source_mode="SIM",
    )
    res_odd = asyncio.run(mgr.compute_smart_order_size_async(req_odd))
    assert res_odd.recommended_quantity == 137
    assert res_odd.binding_constraint == "POSITION_T1_LIMIT"
    assert any("零股" in w for w in res_odd.warnings)
    ok_odd, err_odd = validate_sell_quantity("STAR", res_odd.recommended_quantity, 137)
    assert ok_odd, err_odd


def test_smart_sizer_margin_buy_and_st_prohibition():
    """use_margin=True expands buy capacity for eligible stocks, but ST stocks revert to cash with warning."""
    mgr = _make_mgr()
    mgr.account.reset(120_000.0)
    asyncio.run(mgr.configure_margin(MarginConfigRequest(enabled=True, max_leverage=2.0, annual_rate_pct=8.35)))

    # Eligible blue-chip stock (pingan bank / low price so 100-share lots scale smoothly)
    sym_ok = "sz000001"
    base_req = dict(
        symbol=sym_ok,
        side=Side.BUY,
        target_notional_rmb=200_000.0,
        max_slippage_bps=120.0,
        max_book_participation_pct=80.0,
        source_mode="SIM",
    )
    res_cash = asyncio.run(mgr.compute_smart_order_size_async(SmartOrderSizeRequest(**base_req, use_margin=False)))
    res_margin = asyncio.run(mgr.compute_smart_order_size_async(SmartOrderSizeRequest(**base_req, use_margin=True)))

    assert res_cash.margin_buying_power_applied is False
    assert res_margin.margin_buying_power_applied is True
    assert res_margin.available_cash_rmb > res_cash.available_cash_rmb * 1.8
    assert res_margin.recommended_quantity > res_cash.recommended_quantity
    assert "融资口径" in res_margin.summary

    # ST stock must NOT apply margin buying power and must warn explicitly
    res_st = asyncio.run(
        mgr.compute_smart_order_size_async(
            SmartOrderSizeRequest(
                symbol="sz002024",
                side=Side.BUY,
                target_notional_rmb=180_000.0,
                use_margin=True,
                source_mode="SIM",
            )
        )
    )
    assert res_st.margin_buying_power_applied is False
    assert any("ST" in w and "禁止融资" in w for w in res_st.warnings)
