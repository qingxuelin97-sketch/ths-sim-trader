import asyncio
from datetime import datetime
from unittest.mock import patch

import pytest

from backend.engine.account import PositionLedger
from backend.engine.arena import _compute_bot_buy_qty, _compute_bot_sell_qty, _fmt_qty_cn
from backend.engine.manager import MarketManager
from backend.engine.rules import CST
from backend.models import MarketMode, OrderStatus, OrderType, Side, TacticalScannerItem, MarketTacticalScannerResponse


def _make_manager_in_continuous_session() -> MarketManager:
    mgr = MarketManager()
    mgr.mode = MarketMode.SIM
    # Put all sim engines cleanly inside continuous morning trading (10:15:00)
    t_open = datetime(2026, 12, 11, 10, 15, 0, tzinfo=CST)
    for sim in mgr.sim_engines.values():
        sim.sim_clock = t_open
    return mgr


def test_iter195_star_lot_helpers_and_formatting():
    # STAR buy requires >= 200 shares
    assert _compute_bot_buy_qty("STAR", available_cash=500_000.0, budget_ratio=0.18, price=100.0, desired_lots=1, max_lots=6) >= 200
    assert _compute_bot_buy_qty("STAR", available_cash=15_000.0, budget_ratio=0.5, price=100.0, desired_lots=5, max_lots=6) == 0
    # STAR sell requires >= 200 or full clearance if < 200
    assert _compute_bot_sell_qty("STAR", available_qty=137, max_lots=8, depth_lots=1) == 137
    assert _compute_bot_sell_qty("STAR", available_qty=450, max_lots=8, depth_lots=1) == 200
    # Main board odd-lot full clearance
    assert _compute_bot_sell_qty("MAIN", available_qty=65, max_lots=8, depth_lots=5) == 65
    # Formatting
    assert _fmt_qty_cn(237, "sh688981", "STAR") == "237股"
    assert _fmt_qty_cn(200, "sh688981", "STAR") == "200股"
    assert _fmt_qty_cn(300, "sz000001", "MAIN") == "3手"
    assert _fmt_qty_cn(75, "sz000001", "MAIN") == "75股"


def test_iter195_all_6_bots_star_compliance_focus_and_position_cap():
    mgr = _make_manager_in_continuous_session()
    star_sym = "sh688981"
    assert star_sym in mgr.metas and mgr.metas[star_sym].board == "STAR"

    # 1. Even with aggressiveness=0.5 on STAR board, place_arena_order MUST floor at 200 shares and NOT reject for 100-share violation
    bot = mgr.arena.bots["lob_mm"]
    bot.aggressiveness = 0.5
    bot.max_position_pct = 35.0
    bot.focus_symbol = star_sym
    snap = mgr.get_orderbook(star_sym)
    ask1 = snap.asks[0].price

    o1 = asyncio.run(
        mgr.place_arena_order(bot, star_sym, Side.BUY, OrderType.LIMIT, ask1, 200, "STAR最小200股测试")
    )
    assert o1.status != OrderStatus.REJECTED, f"Unexpected STAR rejection: {o1.reject_reason}"
    assert o1.quantity >= 200

    # 2. If focus_symbol redirects a BUY from another stock (e.g. sh600519 @ ¥1500) to sh688981 (@ ~¥100),
    #    price must re-anchor to sh688981's ask1 instead of blowing through the 2% price cage!
    o_redir = asyncio.run(
        mgr.place_arena_order(bot, "sh600519", Side.BUY, OrderType.LIMIT, 1500.0, 200, "focus重定向价格重锚定测试")
    )
    assert o_redir.symbol == star_sym
    assert o_redir.status != OrderStatus.REJECTED, f"Price re-anchoring failed: {o_redir.reject_reason}"

    # 3. Strict max_position_pct cap enforcement: fill position to > 35% equity, then next BUY MUST be rejected by cap guard!
    bot.max_position_pct = 12.0
    pos = bot.account.positions.get(star_sym)
    if pos is None:
        pos = PositionLedger(symbol=star_sym, name=mgr.metas[star_sym].name)
        bot.account.positions[star_sym] = pos
    pos.total_qty = 2500  # ~250k > 12% of 1M equity
    pos.today_bought_qty = 0
    pos.frozen_sell_qty = 0
    pos.total_cost = 2500 * snap.last_price

    o_cap = asyncio.run(
        mgr.place_arena_order(bot, star_sym, Side.BUY, OrderType.LIMIT, ask1, 200, "超仓位上限测试")
    )
    assert o_cap.status == OrderStatus.REJECTED
    assert "仓位上限" in o_cap.reject_reason

    # 4. STAR holdings formatting must show exact 股, not truncated 手
    pos.total_qty = 237
    pos.today_bought_qty = 0
    status = bot.to_status(mgr._latest_price_map())
    assert "237股" in status.holdings_summary

    # 5. STAR odd-lot SELL (<200 available) must auto-clear exact 137 shares without rejection!
    pos.total_qty = 137
    pos.today_bought_qty = 0
    pos.frozen_sell_qty = 0
    o_sell = asyncio.run(
        mgr.place_arena_order(bot, star_sym, Side.SELL, OrderType.LIMIT, snap.bids[0].price, 100, "科创零股全清测试")
    )
    assert o_sell.status != OrderStatus.REJECTED, f"STAR odd-lot clearance failed: {o_sell.reject_reason}"
    assert o_sell.quantity == 137


def test_iter195_mainforce_shadow_real_cvd_and_tactical_enums():
    mgr = _make_manager_in_continuous_session()
    bot = mgr.arena.bots["mainforce_shadow"]
    bot.enabled = True
    sym = "sz000001"
    meta = mgr.metas[sym]
    snap = mgr.get_orderbook(sym)

    # Full-pool scanner default limit must cover all 36+ watchlist stocks (not truncated at 26) and skip benchmark indices
    import inspect
    assert inspect.signature(mgr.get_market_tactical_scanner).parameters["limit"].default >= 60
    mgr.watchlist.append("sh000001")
    full_scan = mgr.get_market_tactical_scanner()
    mgr.watchlist.pop()
    expected_non_idx = [s for s in mgr.watchlist if s in mgr.sim_engines and s not in {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}]
    assert len(full_scan.items) == len(expected_non_idx)
    assert all(it.symbol not in {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"} for it in full_scan.items)

    # 1. Mock scanner with REAL microstructure.py enums: BULLISH_ABSORPTION + PRESS_ACCUMULATE -> bot MUST enter & tag 底背离吸筹!
    bull_scan = MarketTacticalScannerResponse(
        timestamp=0.0,
        symbols_scanned=1,
        items=[
            TacticalScannerItem(
                symbol=sym,
                name=meta.name,
                sector=meta.sector,
                cap_tier="LARGE",
                last_price=snap.last_price,
                change_pct=0.5,
                active_tactical_play="PRESS_ACCUMULATE",
                tactical_play_cn="压单吸筹(卖压墙+买一冰山)",
                cvd_divergence="BULLISH_ABSORPTION",
                cvd_divergence_cn="底背离吸筹",
                divergence_strength=80.0,
                iceberg_active_side="BUY",
                iceberg_hidden_lots=120,
                signal_score=85.0,
                signal_tags=["压单吸筹", "底背离吸筹"],
            )
        ],
    )
    mgr.sim_engines[sym].kline_campaign.stage = "BOX_ACCUMULATION"
    with patch.object(mgr, "get_market_tactical_scanner", return_value=bull_scan):
        acted_buy = asyncio.run(mgr.arena._strategy_mainforce_shadow(mgr, bot))
    assert acted_buy is True
    assert any("底背离吸筹" in o.reason for o in bot.account.orders.values())

    # 2. Make position sellable (T+1 released) and flip scanner to REAL BEARISH_DISTRIBUTION + BULL_TRAP_FAKEOUT -> bot MUST exit!
    pos = bot.account.positions[sym]
    pos.today_bought_qty = 0
    pos.frozen_sell_qty = 0
    bear_scan = MarketTacticalScannerResponse(
        timestamp=0.0,
        symbols_scanned=1,
        items=[
            TacticalScannerItem(
                symbol=sym,
                name=meta.name,
                sector=meta.sector,
                cap_tier="LARGE",
                last_price=snap.last_price,
                change_pct=0.2,
                active_tactical_play="BULL_TRAP_FAKEOUT",
                tactical_play_cn="诱多假突破(试盘拉升+撤托派发)",
                cvd_divergence="BEARISH_DISTRIBUTION",
                cvd_divergence_cn="顶背离派发",
                divergence_strength=82.0,
                signal_score=88.0,
                signal_tags=["诱多假突破", "顶背离派发"],
            )
        ],
    )
    with patch.object(mgr, "get_market_tactical_scanner", return_value=bear_scan):
        acted_sell = asyncio.run(mgr.arena._strategy_mainforce_shadow(mgr, bot))
    assert acted_sell is True
    assert "主力派发离场" in bot.last_signal
