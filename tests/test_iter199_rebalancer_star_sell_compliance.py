from backend.engine.rebalancer import compute_rebalance_plan
from backend.engine.rules import validate_sell_quantity
from backend.models import (
    AccountSnapshot,
    FeeConfig,
    MarketMode,
    OrderBookSnapshot,
    PositionItem,
    RebalanceRequest,
    StockMeta,
)


def _make_acct(positions: list[PositionItem], equity: float = 1_000_000.0) -> AccountSnapshot:
    mv = sum(p.market_value for p in positions)
    cash = max(0.0, equity - mv)
    return AccountSnapshot(
        initial_cash=equity,
        cash=cash,
        frozen_cash=0.0,
        available_cash=cash,
        market_value=mv,
        total_equity=equity,
        total_pnl=0.0,
        total_pnl_pct=0.0,
        day_pnl=0.0,
        day_pnl_pct=0.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        total_fees_paid=0.0,
        total_slippage_cost=0.0,
        trade_count=0,
        trading_day=1,
        fee_config=FeeConfig(),
        positions=positions,
    )


def _make_meta(sym: str, name: str, board: str, px: float) -> StockMeta:
    return StockMeta(
        symbol=sym,
        code=sym[2:],
        name=name,
        market="SH" if sym.startswith("sh") else "SZ",
        board=board,  # type: ignore[arg-type]
        limit_pct=0.20 if board == "STAR" else 0.10,
        prev_close=px,
        limit_up=round(px * (1.2 if board == "STAR" else 1.1), 2),
        limit_down=round(px * (0.8 if board == "STAR" else 0.9), 2),
    )


def _make_ob(meta: StockMeta, px: float) -> OrderBookSnapshot:
    return OrderBookSnapshot(
        symbol=meta.symbol,
        code=meta.code,
        name=meta.name,
        market=meta.market,
        board=meta.board,
        mode=MarketMode.SIM,
        prev_close=meta.prev_close,
        open_price=px,
        high_price=px,
        low_price=px,
        last_price=px,
        avg_price=px,
        change=0.0,
        change_pct=0.0,
        limit_up=meta.limit_up,
        limit_down=meta.limit_down,
        timestamp=0.0,
        sim_time_str="10:30:00",
    )


def test_iter199_rebalancer_star_partial_sell_and_odd_lot_clearance():
    star_sym = "sh688981"
    main_sym = "sz000001"
    m_star = _make_meta(star_sym, "中芯国际", "STAR", 100.0)
    m_main = _make_meta(main_sym, "平安银行", "MAIN", 10.0)
    metas = {star_sym: m_star, main_sym: m_main}
    obs = {star_sym: _make_ob(m_star, 100.0), main_sym: _make_ob(m_main, 10.0)}

    # Case 1: STAR holding 500 shares (¥50,000 = 50% of ¥100k equity), target 38% (¥38,000 -> trim ¥12,000 = 120 shares).
    # Previously rebalancer planned 100 shares (ILLEGAL on STAR!). Now MUST skip dust (<70% of 200 shares = ¥14k) OR trim >=200!
    pos_trim_small = PositionItem(
        symbol=star_sym, name="中芯国际", total_qty=500, available_qty=500,
        today_bought_qty=0, frozen_sell_qty=0, avg_cost=100.0, last_price=100.0,
        market_value=50_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0,
    )
    acct1 = _make_acct([pos_trim_small], equity=100_000.0)
    req1 = RebalanceRequest(
        targets=[star_sym, main_sym],
        weighting_mode="CUSTOM",
        custom_weights={star_sym: 38.0, main_sym: 62.0},
        cash_reserve_pct=0.0,
        min_trade_rmb=1000.0,
    )
    _, legs1, _, _ = compute_rebalance_plan(acct1, metas, obs, {}, {}, req1, [star_sym, main_sym], {star_sym: 38.0, main_sym: 62.0})
    star_leg1 = next(l for l in legs1 if l.symbol == star_sym)
    assert star_leg1.action == "HOLD" and star_leg1.planned_quantity == 0

    # Case 2: STAR holding 500 shares (¥50k), target 26% (¥26k -> trim ¥24k = 240 shares) -> MUST sell 240 shares (1-share valid!)
    req2 = RebalanceRequest(
        targets=[star_sym, main_sym],
        weighting_mode="CUSTOM",
        custom_weights={star_sym: 26.0, main_sym: 74.0},
        cash_reserve_pct=0.0,
        min_trade_rmb=1000.0,
    )
    _, legs2, _, _ = compute_rebalance_plan(acct1, metas, obs, {}, {}, req2, [star_sym, main_sym], {star_sym: 26.0, main_sym: 74.0})
    star_leg2 = next(l for l in legs2 if l.symbol == star_sym)
    assert star_leg2.action == "SELL" and star_leg2.planned_quantity == 240
    ok_s2, err_s2 = validate_sell_quantity("STAR", star_leg2.planned_quantity, 500)
    assert ok_s2, err_s2

    # Case 3: STAR holding 137 odd-lot shares (<200), liquidate unlisted -> MUST sell exact 137 shares (full odd-lot clearance!)
    pos_odd = PositionItem(
        symbol=star_sym, name="中芯国际", total_qty=137, available_qty=137,
        today_bought_qty=0, frozen_sell_qty=0, avg_cost=100.0, last_price=100.0,
        market_value=13_700.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0,
    )
    acct3 = _make_acct([pos_odd], equity=100_000.0)
    req3 = RebalanceRequest(
        targets=[main_sym],
        weighting_mode="EQUAL_WEIGHT",
        cash_reserve_pct=0.0,
        liquidate_unlisted=True,
        min_trade_rmb=1000.0,
    )
    _, legs3, _, _ = compute_rebalance_plan(acct3, metas, obs, {}, {}, req3, [main_sym], {})
    star_leg3 = next(l for l in legs3 if l.symbol == star_sym)
    assert star_leg3.action == "SELL" and star_leg3.planned_quantity == 137
    ok_s3, err_s3 = validate_sell_quantity("STAR", star_leg3.planned_quantity, 137)
    assert ok_s3, err_s3
