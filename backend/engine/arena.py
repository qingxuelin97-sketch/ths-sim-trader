from __future__ import annotations

from collections import deque
import random
import time
from typing import TYPE_CHECKING, Optional

from backend.engine.account import TradingAccount
from backend.engine.rules import is_call_auction_phase, now_cn_str, round_price
from backend.models import (
    ArenaBotStatus,
    ArenaHistoryPoint,
    ArenaHistoryResponse,
    ArenaStatusResponse,
    OrderStatus,
    OrderType,
    SessionPhase,
    Side,
)

if TYPE_CHECKING:
    from backend.engine.manager import MarketManager


_BENCHMARK_INDEX_SYMBOLS: frozenset[str] = frozenset(
    {"sh000001", "sh000300", "sh000688", "sz399001", "sz399006", "bj899050"}
)


def _is_star_symbol(symbol: str, board: str = "") -> bool:
    return board == "STAR" or symbol.startswith(("sh688", "sh689"))


def _fmt_qty_cn(qty: int, symbol: str = "", board: str = "") -> str:
    if qty <= 0:
        return "0股" if _is_star_symbol(symbol, board) else "0手"
    if _is_star_symbol(symbol, board) or (qty % 100 != 0):
        return f"{qty}股"
    return f"{qty // 100}手"


def _compute_bot_buy_qty(
    board: str,
    available_cash: float,
    budget_ratio: float,
    price: float,
    desired_lots: int,
    max_lots: int,
) -> int:
    """Compute A-share rule-compliant BUY quantity (STAR >= 200 shares, others >= 100 shares)."""
    if price <= 0 or available_cash <= 0:
        return 0
    min_qty = 200 if board == "STAR" else 100
    # Leave ~0.3% fee headroom so validation doesn't fail on commission edge cases
    max_cash_shares = int((available_cash * 0.995) // price)
    if max_cash_shares < min_qty:
        return 0
    budget_shares = int((available_cash * budget_ratio) // price)
    target_lots = max(2 if board == "STAR" else 1, min(max_lots, desired_lots))
    target_shares = target_lots * 100
    capped = min(max_cash_shares, max(min_qty, budget_shares), target_shares)
    if board == "STAR":
        # Prefer clean 100-share multiples when >= 200, otherwise exact >= 200
        qty = (capped // 100) * 100
        if qty < 200:
            qty = 200 if max_cash_shares >= 200 else 0
        return qty
    qty = (capped // 100) * 100
    return qty if qty >= 100 else 0


def _compute_bot_sell_qty(
    board: str,
    available_qty: int,
    max_lots: int,
    depth_lots: int,
) -> int:
    """Compute A-share rule-compliant SELL quantity (honors STAR >=200 or full odd-lot clearance)."""
    if available_qty <= 0:
        return 0
    if board == "STAR":
        if available_qty < 200:
            return available_qty  # SSE STAR mandatory full clearance for odd lot < 200
        desired = max(2, min(max_lots, max(2, depth_lots))) * 100
        return min(available_qty, max(200, desired))
    if available_qty < 100:
        return available_qty  # Full odd-lot clearance
    lots = min(available_qty // 100, max(1, min(max_lots, max(1, depth_lots))))
    return lots * 100


class StrategyBot:
    """Isolated-ledger AI strategy participant trading on the real shared finite-liquidity orderbook."""

    def __init__(
        self,
        bot_id: str,
        name: str,
        style_tag: str,
        description: str,
        initial_cash: float = 1_000_000.0,
    ) -> None:
        self.bot_id = bot_id
        self.name = name
        self.style_tag = style_tag
        self.description = description
        self.enabled: bool = False
        self.account = TradingAccount(initial_cash=initial_cash)
        self.last_signal: str = "待机中（点击启动参与真实盘口博弈）"
        self.last_action_time: str = ""
        self.last_trade_ts: float = 0.0
        self.aggressiveness: float = 1.0
        self.max_position_pct: float = 35.0
        self.focus_symbol: Optional[str] = None

    @property
    def source_tag(self) -> str:
        return f"MODEL:{self.bot_id}"

    def reset(self, initial_cash: float = 1_000_000.0) -> None:
        self.account.reset(initial_cash)
        self.last_signal = "已重置资金 ¥100万"
        self.last_action_time = ""
        self.last_trade_ts = 0.0

    def to_status(self, latest_prices: dict[str, float]) -> ArenaBotStatus:
        snap = self.account.snapshot(latest_prices)
        filled_orders = [o for o in self.account.orders.values() if o.filled_quantity > 0]
        avg_slip = (
            round(sum(o.slippage_bps for o in filled_orders) / len(filled_orders), 1)
            if filled_orders
            else 0.0
        )
        if snap.positions:
            top = sorted(snap.positions, key=lambda p: p.market_value, reverse=True)[:2]
            hold_str = " / ".join(f"{p.name} {_fmt_qty_cn(p.total_qty, p.symbol)}" for p in top)
            if len(snap.positions) > 2:
                hold_str += f" 等{len(snap.positions)}只"
        else:
            hold_str = "空仓"

        return ArenaBotStatus(
            bot_id=self.bot_id,
            name=self.name,
            style_tag=self.style_tag,
            description=self.description,
            is_human=False,
            enabled=self.enabled,
            total_equity=snap.total_equity,
            available_cash=snap.available_cash,
            total_pnl=snap.total_pnl,
            total_pnl_pct=snap.total_pnl_pct,
            realized_pnl=snap.realized_pnl,
            win_rate_pct=snap.win_rate_pct,
            max_drawdown_pct=snap.max_drawdown_pct,
            trade_count=snap.trade_count,
            avg_slippage_bps=avg_slip,
            total_fees_paid=snap.total_fees_paid,
            holdings_summary=hold_str,
            last_signal=self.last_signal,
            last_action_time=self.last_action_time,
            aggressiveness=round(self.aggressiveness, 2),
            max_position_pct=round(self.max_position_pct, 1),
            focus_symbol=self.focus_symbol,
        )


class ArenaManager:
    """
    Multi-Strategy AI Bot Arena:
    - 6 distinct institutional/quant A-share strategies compete on the SAME finite-liquidity orderbook
      as the human trader, each with an isolated ¥1,000,000 ledger.
    - Every order obeys real A-share lot rules (incl. STAR >=200), 2% price cage, T+1, FIFO queue priority & real slippage!
    """

    def __init__(self, initial_cash: float = 1_000_000.0) -> None:
        self._rng = random.Random(202612)
        self.history: deque[ArenaHistoryPoint] = deque(maxlen=240)
        self.bots: dict[str, StrategyBot] = {
            "lob_mm": StrategyBot(
                bot_id="lob_mm",
                name="盘口感知做市",
                style_tag="委比/低滑点",
                description="追踪盘口委比、卖盘余量与价差，贴盘口挂单/轻仓吃单，避开流动性真空",
                initial_cash=initial_cash,
            ),
            "hotmoney_mom": StrategyBot(
                bot_id="hotmoney_mom",
                name="游资打板动量",
                style_tag="强势/扫单",
                description="扫描自选股涨幅与买盘加速信号，用五档扫单/冰山单追击强势龙头",
                initial_cash=initial_cash,
            ),
            "value_meanrev": StrategyBot(
                bot_id="value_meanrev",
                name="低PE价值回归",
                style_tag="估值/VWAP",
                description="结合实时市盈率(TTM)与分时均价折价，低吸低估值筹码并在溢价区兑现",
                initial_cash=initial_cash,
            ),
            "microprice_mm": StrategyBot(
                bot_id="microprice_mm",
                name="微价量化做市",
                style_tag="Microprice/VPIN",
                description="基于成交量加权微价偏斜、L5 失衡度 OBI 与 VPIN 订单流毒性防逆向选择，高频捕捉微观结构 Alpha",
                initial_cash=initial_cash,
            ),
            "hot_board_relay": StrategyBot(
                bot_id="hot_board_relay",
                name="游资情绪接力",
                style_tag="人气/板块共振",
                description="实时追踪曝光度、散户入场爆发、板块龙头溢出与筹码无套牢突破，遇炸板大面或弱封风险果断止损",
                initial_cash=initial_cash,
            ),
            "mainforce_shadow": StrategyBot(
                bot_id="mainforce_shadow",
                name="主力跟庄猎手",
                style_tag="跟庄/吸筹/防诱多",
                description="实时扫描全自选池主力做盘周期、量价底背离吸筹与买方冰山托单，避开诱多假单与融资踩踏，高位派发果断离场",
                initial_cash=initial_cash,
            ),
        }

    def any_enabled(self) -> bool:
        return any(b.enabled for b in self.bots.values())

    def toggle(self, bot_id: str, enabled: bool) -> list[str]:
        affected: list[str] = []
        if bot_id == "all":
            for b in self.bots.values():
                b.enabled = enabled
                b.last_signal = "竞技模式已启动，正在扫描盘口信号..." if enabled else "已暂停"
                affected.append(b.bot_id)
        elif bot_id in self.bots:
            b = self.bots[bot_id]
            b.enabled = enabled
            b.last_signal = "策略已启动，正在监听盘口..." if enabled else "已暂停"
            affected.append(b.bot_id)
        else:
            raise ValueError(f"未知策略机器人 ID: {bot_id}")
        return affected

    def advance_trading_day(
        self,
        latest_prices: dict[str, float],
        mgr: Optional[MarketManager] = None,
        sim_date_label: Optional[str] = None,
    ) -> None:
        for b in self.bots.values():
            b.account.advance_trading_day(latest_prices, sim_date_label=sim_date_label)
        if mgr is not None:
            snap = self.snapshot(mgr)
            lbl = sim_date_label or now_cn_str()
            self.history.append(
                ArenaHistoryPoint(
                    time_str=lbl,
                    timestamp=time.time(),
                    equities={b.bot_id: b.total_equity for b in snap.bots},
                    pnl_pcts={b.bot_id: b.total_pnl_pct for b in snap.bots},
                )
            )

    def reset(self, bot_id: Optional[str] = None, initial_cash: float = 1_000_000.0) -> None:
        if bot_id and bot_id != "all":
            if bot_id not in self.bots:
                raise ValueError(f"未知策略机器人 ID: {bot_id}")
            self.bots[bot_id].reset(initial_cash)
        else:
            for b in self.bots.values():
                b.reset(initial_cash)
            self.history.clear()

    def record_history(self, mgr: MarketManager) -> ArenaHistoryPoint:
        snap = self.snapshot(mgr)
        pt = ArenaHistoryPoint(
            time_str=now_cn_str(),
            timestamp=time.time(),
            equities={b.bot_id: b.total_equity for b in snap.bots},
            pnl_pcts={b.bot_id: b.total_pnl_pct for b in snap.bots},
        )
        self.history.append(pt)
        return pt

    def get_history(self, mgr: MarketManager) -> ArenaHistoryResponse:
        if not self.history:
            self.record_history(mgr)
        return ArenaHistoryResponse(points=list(self.history))

    def snapshot(self, mgr: MarketManager) -> ArenaStatusResponse:
        latest_prices = mgr._latest_price_map()
        human_acct = mgr.account.snapshot(latest_prices)
        human_filled = [o for o in mgr.account.orders.values() if o.filled_quantity > 0]
        human_slip = (
            round(sum(o.slippage_bps for o in human_filled) / len(human_filled), 1)
            if human_filled
            else 0.0
        )
        if human_acct.positions:
            top = sorted(human_acct.positions, key=lambda p: p.market_value, reverse=True)[:2]
            h_hold = " / ".join(f"{p.name} {_fmt_qty_cn(p.total_qty, p.symbol)}" for p in top)
            if len(human_acct.positions) > 2:
                h_hold += f" 等{len(human_acct.positions)}只"
        else:
            h_hold = "空仓"

        human_row = ArenaBotStatus(
            bot_id="human",
            name="我方人工账户",
            style_tag="人工/算法单",
            description="你的实操主账户（基准对照）",
            is_human=True,
            enabled=True,
            total_equity=human_acct.total_equity,
            available_cash=human_acct.available_cash,
            total_pnl=human_acct.total_pnl,
            total_pnl_pct=human_acct.total_pnl_pct,
            realized_pnl=human_acct.realized_pnl,
            win_rate_pct=human_acct.win_rate_pct,
            max_drawdown_pct=human_acct.max_drawdown_pct,
            trade_count=human_acct.trade_count,
            avg_slippage_bps=human_slip,
            total_fees_paid=human_acct.total_fees_paid,
            holdings_summary=h_hold,
            last_signal=f"第 {human_acct.trading_day} 交易日 · 人工操盘",
            last_action_time="",
        )

        rows = [human_row] + [b.to_status(latest_prices) for b in self.bots.values()]
        rows.sort(key=lambda r: (r.total_pnl_pct, r.total_equity), reverse=True)
        return ArenaStatusResponse(any_enabled=self.any_enabled(), bots=rows)

    def configure_bot(
        self,
        bot_id: str,
        aggressiveness: Optional[float] = None,
        max_position_pct: Optional[float] = None,
        focus_symbol: Optional[str] = None,
    ) -> StrategyBot:
        if bot_id not in self.bots:
            raise ValueError(f"未知的 AI 策略 ID：{bot_id}")
        b = self.bots[bot_id]
        if aggressiveness is not None:
            b.aggressiveness = round(max(0.3, min(2.5, float(aggressiveness))), 2)
        if max_position_pct is not None:
            b.max_position_pct = round(max(10.0, min(95.0, float(max_position_pct))), 1)
        if focus_symbol is not None:
            b.focus_symbol = focus_symbol if focus_symbol.strip() else None
        b.last_signal = f"参数更新：激进度 {b.aggressiveness:.1f}x · 上限 {b.max_position_pct:.0f}%" + (
            f" · 锁定 {b.focus_symbol}" if b.focus_symbol else " · 全池自动"
        )
        return b

    async def step_all(self, mgr: MarketManager, force: bool = False) -> bool:
        """Execute one decision cycle for all enabled bots (returning True if any order/cancel occurred)."""
        changed = False
        now = time.time()
        for bot in self.bots.values():
            if not bot.enabled:
                continue
            bot.account.t_plus_1_enabled = mgr.account.t_plus_1_enabled
            cooldown_sec = max(0.8, 2.2 / max(0.35, float(bot.aggressiveness)))
            if not force and (now - bot.last_trade_ts) < cooldown_sec:
                continue
            try:
                acted = await self._step_single_bot(mgr, bot)
                if acted:
                    bot.last_trade_ts = now
                    changed = True
            except Exception:
                continue
        if changed or force:
            self.record_history(mgr)
        return changed

    async def _cancel_stale_orders(self, mgr: MarketManager, bot: StrategyBot, max_age_sec: float = 10.0) -> bool:
        now = time.time()
        cancelled = False
        for o in list(bot.account.get_orders(active_only=True)):
            snap = mgr.get_orderbook(o.symbol)
            if snap.can_cancel_now and (now - o.created_at) >= max_age_sec:
                await mgr.cancel_arena_order(bot, o.order_id)
                cancelled = True
        return cancelled

    async def _step_single_bot(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        acted = await self._cancel_stale_orders(mgr, bot)

        if bot.bot_id == "lob_mm":
            return (await self._strategy_lob_mm(mgr, bot)) or acted
        if bot.bot_id == "hotmoney_mom":
            return (await self._strategy_hotmoney(mgr, bot)) or acted
        if bot.bot_id == "value_meanrev":
            return (await self._strategy_value_meanrev(mgr, bot)) or acted
        if bot.bot_id == "microprice_mm":
            return (await self._strategy_microprice_mm(mgr, bot)) or acted
        if bot.bot_id == "hot_board_relay":
            return (await self._strategy_hot_board_relay(mgr, bot)) or acted
        if bot.bot_id == "mainforce_shadow":
            return (await self._strategy_mainforce_shadow(mgr, bot)) or acted
        return acted

    def _candidate_symbols(self, mgr: MarketManager, bot: StrategyBot, limit: Optional[int] = None) -> list[str]:
        """Return tradable equity candidates respecting bot.focus_symbol while excluding benchmark indices."""
        if bot.focus_symbol and bot.focus_symbol in mgr.metas and bot.focus_symbol not in _BENCHMARK_INDEX_SYMBOLS:
            return [bot.focus_symbol]
        cands = [s for s in mgr.watchlist if s in mgr.metas and s not in _BENCHMARK_INDEX_SYMBOLS]
        return cands[:limit] if limit is not None else cands

    async def _strategy_lob_mm(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """Orderbook-aware Market Maker / Imbalance Scalper on focus/active symbol (or liquid fallback)."""
        if bot.focus_symbol and bot.focus_symbol in mgr.metas and bot.focus_symbol not in _BENCHMARK_INDEX_SYMBOLS:
            sym = bot.focus_symbol
        elif mgr.active_symbol in mgr.metas and mgr.active_symbol not in _BENCHMARK_INDEX_SYMBOLS:
            sym = mgr.active_symbol
        else:
            cands = self._candidate_symbols(mgr, bot)
            if not cands:
                return False
            sym = cands[0]
        meta = mgr.metas[sym]
        snap = mgr.get_orderbook(sym)
        if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
            return False
        if not snap.asks and not snap.bids:
            return False

        acct = bot.account.snapshot(mgr._latest_price_map())
        pos = next((p for p in acct.positions if p.symbol == sym), None)
        best_ask = snap.asks[0] if snap.asks else None
        best_bid = snap.bids[0] if snap.bids else None

        # Exit available shares on negative imbalance or quick scalp target
        if pos and pos.available_qty > 0 and best_bid and (
            snap.weibi_pct < -8.0 or pos.unrealized_pnl_pct >= 0.45 or pos.unrealized_pnl_pct <= -0.65
        ):
            qty = _compute_bot_sell_qty(meta.board, pos.available_qty, max_lots=8, depth_lots=best_bid.lots)
            if qty > 0:
                q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                reason = f"委比 {snap.weibi_pct:+.1f}% / 浮盈 {pos.unrealized_pnl_pct:+.2f}%，贴买一派发 {q_lbl}"
                o = await mgr.place_arena_order(bot, sym, Side.SELL, OrderType.LIMIT, best_bid.price, qty, reason)
                bot.last_signal = f"卖 {meta.name} {q_lbl} @ ¥{best_bid.price:.2f} ({o.status.value})"
                bot.last_action_time = snap.sim_time_str
                return True

        # Entry when ask is healthy (not exhausted) and bid imbalance favors buying or passive spread capture
        if best_ask and not snap.ask_exhausted:
            if snap.weibi_pct >= 6.0 or (snap.spread_bps >= 8.0 and best_bid):
                use_passive = snap.weibi_pct < 15.0 and best_bid is not None
                px = round_price(best_bid.price + 0.01) if (use_passive and best_bid and best_bid.price + 0.01 < best_ask.price) else best_ask.price
                qty = _compute_bot_buy_qty(
                    meta.board,
                    acct.available_cash,
                    budget_ratio=0.16,
                    price=px,
                    desired_lots=max(1, int(best_ask.lots * 0.5)),
                    max_lots=6,
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                    reason = (
                        f"价差 {snap.spread_bps:.1f}bp 贴买一挂单做市 {q_lbl}"
                        if use_passive
                        else f"委比 {snap.weibi_pct:+.1f}% 买压占优，控量吃卖一 {q_lbl}"
                    )
                    o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.LIMIT, px, qty, reason)
                    bot.last_signal = f"买 {meta.name} {q_lbl} @ ¥{px:.2f} (成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)})"
                    bot.last_action_time = snap.sim_time_str
                    return True

        bot.last_signal = f"观察 {meta.name} 委比 {snap.weibi_pct:+.1f}% · 卖余 {snap.ask_supply_pct:.0f}%"
        return False

    async def _strategy_hotmoney(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """Momentum / Breakout Hunter scanning watchlist leaders and attacking with BEST_5_IOC."""
        acct = bot.account.snapshot(mgr._latest_price_map())

        # First check open available positions for fast momentum take-profit / stop-loss
        for p in acct.positions:
            if p.available_qty <= 0 or p.symbol not in mgr.metas:
                continue
            pmeta = mgr.metas[p.symbol]
            psnap = mgr.get_orderbook(p.symbol)
            if psnap.bids and (psnap.weibi_pct < -22.0 or p.unrealized_pnl_pct >= 1.8 or p.unrealized_pnl_pct <= -1.2):
                qty = _compute_bot_sell_qty(
                    pmeta.board, p.available_qty, max_lots=12, depth_lots=sum(l.lots for l in psnap.bids[:3])
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, p.symbol, pmeta.board)
                    reason = f"动量钝化/止盈止损 ({p.unrealized_pnl_pct:+.2f}%)，五档快速兑现 {q_lbl}"
                    o = await mgr.place_arena_order(bot, p.symbol, Side.SELL, OrderType.BEST_5_IOC, None, qty, reason)
                    bot.last_signal = f"兑现 {p.name} {_fmt_qty_cn(o.filled_quantity, p.symbol, pmeta.board)}"
                    bot.last_action_time = psnap.sim_time_str
                    return True

        # Pick strongest momentum candidate that isn't sealed limit-up yet
        best_cand: Optional[tuple[float, str]] = None
        for sym in self._candidate_symbols(mgr, bot):
            snap = mgr.get_orderbook(sym)
            if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
                continue
            if snap.is_limit_up or not snap.asks:
                continue
            score = snap.change_pct * 2.5 + snap.weibi_pct * 0.08 + (1.2 if "拉升" in snap.market_regime else 0.0)
            if best_cand is None or score > best_cand[0]:
                best_cand = (score, sym)

        if best_cand is not None:
            score, sym = best_cand
            meta = mgr.metas[sym]
            snap = mgr.get_orderbook(sym)
            ask1 = snap.asks[0]
            if score > 0.3 or self._rng.random() < 0.45:
                qty = _compute_bot_buy_qty(
                    meta.board,
                    acct.available_cash,
                    budget_ratio=0.18,
                    price=ask1.price,
                    desired_lots=sum(l.lots for l in snap.asks[:3]),
                    max_lots=10,
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                    reason = f"领涨动量评分 {score:.1f}（涨幅 {snap.change_pct:+.2f}% · 委比 {snap.weibi_pct:+.1f}%），五档扫单 {q_lbl}"
                    o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.BEST_5_IOC, None, qty, reason)
                    bot.last_signal = f"扫单 {meta.name} 成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)} (滑点{o.slippage_bps:+.1f}bp)"
                    bot.last_action_time = snap.sim_time_str
                    return True
        return False

    async def _strategy_value_meanrev(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """Low-PE / Intraday VWAP Discount Value Mean-Reversion Strategy."""
        acct = bot.account.snapshot(mgr._latest_price_map())

        # Trim positions when price rallies cleanly above intraday VWAP or hits value target
        for p in acct.positions:
            if p.available_qty <= 0 or p.symbol not in mgr.metas:
                continue
            pmeta = mgr.metas[p.symbol]
            psnap = mgr.get_orderbook(p.symbol)
            if psnap.bids and (
                (psnap.avg_price > 0 and psnap.last_price > psnap.avg_price * 1.005)
                or p.unrealized_pnl_pct >= 1.0
            ):
                qty = _compute_bot_sell_qty(pmeta.board, p.available_qty, max_lots=8, depth_lots=psnap.bids[0].lots)
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, p.symbol, pmeta.board)
                    reason = f"溢价高于分时均价 ¥{psnap.avg_price:.2f}，价值兑现 {q_lbl}"
                    o = await mgr.place_arena_order(bot, p.symbol, Side.SELL, OrderType.LIMIT, psnap.bids[0].price, qty, reason)
                    bot.last_signal = f"止盈 {p.name} {_fmt_qty_cn(o.filled_quantity, p.symbol, pmeta.board)} @ ¥{psnap.bids[0].price:.2f}"
                    bot.last_action_time = psnap.sim_time_str
                    return True

        # Score watchlist by low PE(TTM) + discount to VWAP + healthy bid support
        best_val: Optional[tuple[float, str]] = None
        for sym in self._candidate_symbols(mgr, bot):
            snap = mgr.get_orderbook(sym)
            if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
                continue
            if snap.is_limit_down or not snap.asks or not snap.bids:
                continue
            pe = snap.pe_ttm if snap.pe_ttm > 0 else 30.0
            pe_score = max(0.0, (40.0 - min(pe, 40.0)) / 10.0)
            vwap_disc = ((snap.avg_price - snap.last_price) / snap.avg_price * 100.0) if snap.avg_price > 0 else 0.0
            score = pe_score + vwap_disc * 2.0 + (snap.bid_supply_pct / 100.0)
            if best_val is None or score > best_val[0]:
                best_val = (score, sym)

        if best_val is not None:
            score, sym = best_val
            meta = mgr.metas[sym]
            snap = mgr.get_orderbook(sym)
            ask1 = snap.asks[0]
            qty = _compute_bot_buy_qty(
                meta.board,
                acct.available_cash,
                budget_ratio=0.15,
                price=ask1.price,
                desired_lots=ask1.lots,
                max_lots=8,
            )
            if qty > 0:
                q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                pe_lbl = f"PE {snap.pe_ttm:.1f}" if snap.pe_ttm > 0 else "均价折价"
                reason = f"{pe_lbl} / 均价 ¥{snap.avg_price:.2f} 低估承接，价值分批建仓 {q_lbl}"
                o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.LIMIT, ask1.price, qty, reason)
                bot.last_signal = f"低吸 {meta.name} 成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)} @ ¥{ask1.price:.2f}"
                bot.last_action_time = snap.sim_time_str
                return True
        return False

    async def _strategy_microprice_mm(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """High-Frequency Microprice Skew + OBI L5 + VPIN Toxicity-Guarded Market Maker."""
        acct = bot.account.snapshot(mgr._latest_price_map())

        # Manage existing inventory first: exit quickly if microprice skew flips negative or VPIN spikes
        for p in acct.positions:
            if p.available_qty <= 0 or p.symbol not in mgr.metas:
                continue
            pmeta = mgr.metas[p.symbol]
            psnap = mgr.get_orderbook(p.symbol)
            if not psnap.bids:
                continue
            ms = mgr.get_microstructure_analytics(p.symbol)
            if ms.microprice_skew_bps <= -1.2 or ms.vpin_toxicity >= 0.72 or p.unrealized_pnl_pct >= 0.4 or p.unrealized_pnl_pct <= -0.5:
                qty = _compute_bot_sell_qty(pmeta.board, p.available_qty, max_lots=6, depth_lots=psnap.bids[0].lots)
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, p.symbol, pmeta.board)
                    reason = f"微价偏斜 {ms.microprice_skew_bps:+.1f}bp / VPIN {ms.vpin_toxicity:.2f}，快速止盈避险 {q_lbl}"
                    o = await mgr.place_arena_order(bot, p.symbol, Side.SELL, OrderType.LIMIT, psnap.bids[0].price, qty, reason)
                    bot.last_signal = f"微价平仓 {p.name} {_fmt_qty_cn(o.filled_quantity, p.symbol, pmeta.board)} @ ¥{psnap.bids[0].price:.2f}"
                    bot.last_action_time = psnap.sim_time_str
                    return True

        # Scan liquid watchlist symbols for positive Microprice Skew & OBI with low VPIN toxicity
        best_pick: Optional[tuple[float, str]] = None
        for sym in self._candidate_symbols(mgr, bot, limit=14):
            snap = mgr.get_orderbook(sym)
            if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
                continue
            if not snap.asks or not snap.bids or snap.is_limit_up:
                continue
            ms = mgr.get_microstructure_analytics(sym)
            if ms.vpin_toxicity >= 0.75:
                continue  # Toxic informed-flow guard!
            score = ms.microprice_skew_bps * 0.8 + ms.obi_l5 * 4.0 - ms.vpin_toxicity * 2.0
            if best_pick is None or score > best_pick[0]:
                best_pick = (score, sym)

        if best_pick is not None:
            score, sym = best_pick
            meta = mgr.metas[sym]
            snap = mgr.get_orderbook(sym)
            ms = mgr.get_microstructure_analytics(sym)
            ask1 = snap.asks[0]
            if score > 0.2 or self._rng.random() < 0.5:
                qty = _compute_bot_buy_qty(
                    meta.board,
                    acct.available_cash,
                    budget_ratio=0.14,
                    price=ask1.price,
                    desired_lots=max(1, int(ask1.lots * 0.4)),
                    max_lots=5,
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                    reason = f"Microprice偏斜 {ms.microprice_skew_bps:+.1f}bp · OBI5 {ms.obi_l5:+.2f} · VPIN {ms.vpin_toxicity:.2f} 量化捕捉 {q_lbl}"
                    o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.LIMIT, ask1.price, qty, reason)
                    bot.last_signal = f"微价建仓 {meta.name} 成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)} (偏斜{ms.microprice_skew_bps:+.1f}bp)"
                    bot.last_action_time = snap.sim_time_str
                    return True
        return False

    async def _strategy_hot_board_relay(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """
        Authentic A-Share Sentiment & Sector-Contagion Relay Bot (游资情绪接力AI):
        - Uses live Attention Score, Retail Discovery Mult, Sector Leader Contagion, Overhead Chip Pressure & Seal Strength!
        - Exits fast on BIG_NOODLE_DUMP, weak limit-up seal warning, or stop-loss/take-profit.
        """
        acct = bot.account.snapshot(mgr._latest_price_map())

        # 1. Risk-first Exit: bail on broken-board dump, weak seal risk, take profit (+3.2%) or cut loss (-1.8%)
        for p in acct.positions:
            if p.available_qty <= 0 or p.symbol not in mgr.metas:
                continue
            pmeta = mgr.metas[p.symbol]
            psnap = mgr.get_orderbook(p.symbol)
            if not psnap.bids:
                continue
            danger = (
                psnap.board_state == "BIG_NOODLE_DUMP"
                or psnap.seal_strength_label == "弱封分歧(谨防炸板)"
                or psnap.retail_fomo_sentiment <= -0.25
                or p.unrealized_pnl_pct >= 3.2
                or p.unrealized_pnl_pct <= -1.8
            )
            if danger:
                qty = _compute_bot_sell_qty(
                    pmeta.board, p.available_qty, max_lots=10, depth_lots=sum(l.lots for l in psnap.bids[:3])
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, p.symbol, pmeta.board)
                    tag = "大面止损" if psnap.board_state == "BIG_NOODLE_DUMP" else ("弱封兑现" if psnap.seal_strength_label else "波段兑现")
                    reason = f"情绪接力{tag}（热度{psnap.attention_score:.0f} / 浮盈{p.unrealized_pnl_pct:+.2f}%），退出 {q_lbl}"
                    o = await mgr.place_arena_order(bot, p.symbol, Side.SELL, OrderType.BEST_5_IOC, None, qty, reason)
                    bot.last_signal = f"{tag} {p.name} 成{_fmt_qty_cn(o.filled_quantity, p.symbol, pmeta.board)}"
                    bot.last_action_time = psnap.sim_time_str
                    return True

        # 2. Scan watchlist for high-attention / sector-contagion breakout targets with low overhead trapped supply!
        best: Optional[tuple[float, str]] = None
        for sym in self._candidate_symbols(mgr, bot):
            snap = mgr.get_orderbook(sym)
            if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
                continue
            if snap.is_limit_up or snap.is_limit_down or not snap.asks or snap.board_state == "BIG_NOODLE_DUMP":
                continue
            if snap.overhead_chip_pressure >= 0.72:
                continue  # Avoid heavy overhead trapped-chip ceiling!
            if snap.margin_crowding_score >= 65.0 and snap.change_pct <= -2.5:
                continue  # Avoid leveraged financing unwind stampede!
            score = (
                (snap.attention_score / 25.0)
                + (snap.retail_entry_rate_mult - 1.0) * 1.4
                + (snap.sector_contagion_boost / 8.0)
                + max(0.0, snap.retail_fomo_sentiment) * 3.0
                + (1.2 if snap.board_state == "BROKEN_BATTLE" and snap.retail_fomo_sentiment > 0.1 else 0.0)
                - snap.overhead_chip_pressure * 2.0
            )
            if best is None or score > best[0]:
                best = (score, sym)

        if best is not None:
            score, sym = best
            meta = mgr.metas[sym]
            snap = mgr.get_orderbook(sym)
            ask1 = snap.asks[0]
            if score >= 1.6 or self._rng.random() < 0.45:
                qty = _compute_bot_buy_qty(
                    meta.board,
                    acct.available_cash,
                    budget_ratio=0.20,
                    price=ask1.price,
                    desired_lots=max(1, int(ask1.lots * 0.45)),
                    max_lots=8,
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                    reason = (
                        f"热度{snap.attention_score:.0f}({snap.visibility_label}) · 散户入场{snap.retail_entry_rate_mult:.1f}x · "
                        f"板块溢出+{snap.sector_contagion_boost:.0f} · 筹码压{snap.overhead_chip_pressure:.2f}，情绪接力 {q_lbl}"
                    )
                    o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.BEST_5_IOC, None, qty, reason)
                    bot.last_signal = f"接力 {meta.name} 成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)} (热度{snap.attention_score:.0f})"
                    bot.last_action_time = snap.sim_time_str
                    return True
        return False

    async def _strategy_mainforce_shadow(self, mgr: MarketManager, bot: StrategyBot) -> bool:
        """
        Main-Force Campaign & Microstructure Shadow Hunter (主力跟庄猎手AI):
        - Consumes `get_market_tactical_scanner(limit=60)` + each stock's `kline_campaign.stage` (<5ms in-memory):
          tracks Main-Force K-line campaign stage, Orderflow CVD divergence (`BULLISH_ABSORPTION` / `BEARISH_DISTRIBUTION`),
          active tactical plays (`PRESS_ACCUMULATE` / `SHAKEOUT_STOP_HUNT` / `SUPPORT_DISTRIBUTE` / `BULL_TRAP_FAKEOUT`),
          active Iceberg shields, Spoof lure alerts, and real EastMoney margin-financing crowding!
        - Exits immediately on HIGH_DISTRIBUTION, BEARISH_DISTRIBUTION, SUPPORT_DISTRIBUTE/BULL_TRAP_FAKEOUT, or margin stampede.
        """
        from backend.engine.kline_campaign import CAMPAIGN_STAGE_LABELS

        acct = bot.account.snapshot(mgr._latest_price_map())
        scanner = mgr.get_market_tactical_scanner(limit=60)
        by_sym = {it.symbol: it for it in scanner.items}

        def _stage_of(sym: str) -> tuple[str, str]:
            sim_e = mgr.sim_engines.get(sym)
            st = sim_e.kline_campaign.stage if sim_e is not None else "BOX_ACCUMULATION"
            return st, CAMPAIGN_STAGE_LABELS.get(st, st)

        # 1. Risk-first Exit: leave immediately if Main Force flips to distribution / spoof dump / leveraged unwind
        for p in acct.positions:
            if p.available_qty <= 0 or p.symbol not in mgr.metas:
                continue
            pmeta = mgr.metas[p.symbol]
            psnap = mgr.get_orderbook(p.symbol)
            if not psnap.bids:
                continue
            row = by_sym.get(p.symbol)
            st_code, st_cn = _stage_of(p.symbol)
            is_dist = (
                st_code == "HIGH_DISTRIBUTION"
                or (
                    row is not None
                    and (
                        row.cvd_divergence == "BEARISH_DISTRIBUTION"
                        or row.active_tactical_play in ("SUPPORT_DISTRIBUTE", "BULL_TRAP_FAKEOUT")
                        or (row.spoof_wall_active and row.spoof_wall_side == "BUY")
                        or (row.margin_crowding_score >= 60.0 and row.change_pct <= -2.5)
                    )
                )
            )
            if is_dist or p.unrealized_pnl_pct >= 3.0 or p.unrealized_pnl_pct <= -1.8:
                qty = _compute_bot_sell_qty(
                    pmeta.board, p.available_qty, max_lots=10, depth_lots=sum(l.lots for l in psnap.bids[:3])
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, p.symbol, pmeta.board)
                    tag = (
                        "主力派发离场"
                        if (
                            st_code == "HIGH_DISTRIBUTION"
                            or (row is not None and row.cvd_divergence == "BEARISH_DISTRIBUTION")
                        )
                        else ("躲避诱多/踩踏" if is_dist else "波段兑现")
                    )
                    reason = f"跟庄{tag}（{st_cn} / 浮盈{p.unrealized_pnl_pct:+.2f}%），退出 {q_lbl}"
                    o = await mgr.place_arena_order(bot, p.symbol, Side.SELL, OrderType.BEST_5_IOC, None, qty, reason)
                    bot.last_signal = f"{tag} {p.name} 成{_fmt_qty_cn(o.filled_quantity, p.symbol, pmeta.board)}"
                    bot.last_action_time = psnap.sim_time_str
                    return True

        # 2. Shadow Entry: pick highest Main-Force accumulation / breakout-retest / CVD bull-absorb candidate
        stage_bonus = {
            "BREAKOUT_RETEST": 2.8,
            "BOX_ACCUMULATION": 1.9,
            "TREND_MARKUP": 1.7,
            "GOLDEN_PIT_SHAKEOUT": 1.5,
            "DOWNTREND_REPAIR": 0.4,
            "HIGH_DISTRIBUTION": -5.0,
        }
        allowed_syms = set(self._candidate_symbols(mgr, bot))
        best: Optional[tuple[float, str, object, str]] = None
        for it in scanner.items:
            if it.symbol not in allowed_syms:
                continue
            snap = mgr.get_orderbook(it.symbol)
            if is_call_auction_phase(snap.session_phase) or snap.session_phase == SessionPhase.CLOSED:
                continue
            if snap.is_limit_up or snap.is_limit_down or not snap.asks:
                continue
            st_code, st_cn = _stage_of(it.symbol)
            if (
                st_code == "HIGH_DISTRIBUTION"
                or it.cvd_divergence == "BEARISH_DISTRIBUTION"
                or it.active_tactical_play in ("SUPPORT_DISTRIBUTE", "BULL_TRAP_FAKEOUT")
                or it.spoof_wall_active
            ):
                continue
            score = stage_bonus.get(st_code, 0.0)
            if it.cvd_divergence == "BULLISH_ABSORPTION":
                score += 2.5
            elif it.cvd_divergence == "ALIGNED_BULL":
                score += 0.9
            if it.iceberg_active_side == "BUY":
                score += 1.8
            elif it.iceberg_active_side == "SELL":
                score -= 1.6
            if it.active_tactical_play == "PRESS_ACCUMULATE":
                score += 1.8
            elif it.active_tactical_play == "SHAKEOUT_STOP_HUNT":
                score += 1.1
            if it.margin_crowding_score >= 65.0:
                score -= 2.2
            score += max(-1.0, min(1.5, snap.weibi_pct * 0.03))
            if best is None or score > best[0]:
                best = (score, it.symbol, it, st_cn)

        if best is not None:
            score, sym, row, st_cn = best
            meta = mgr.metas[sym]
            snap = mgr.get_orderbook(sym)
            ask1 = snap.asks[0]
            if score >= 1.5 or self._rng.random() < 0.4:
                qty = _compute_bot_buy_qty(
                    meta.board,
                    acct.available_cash,
                    budget_ratio=0.18,
                    price=ask1.price,
                    desired_lots=max(1, int(ask1.lots * 0.5)),
                    max_lots=8,
                )
                if qty > 0:
                    q_lbl = _fmt_qty_cn(qty, sym, meta.board)
                    tags = [st_cn]
                    if row.cvd_divergence == "BULLISH_ABSORPTION":
                        tags.append("底背离吸筹")
                    if row.iceberg_active_side == "BUY":
                        tags.append("买方冰山托单")
                    if row.tactical_play_cn and row.active_tactical_play != "NONE":
                        tags.append(row.tactical_play_cn)
                    reason = f"跟庄共振({'/'.join(tags)}，综合分{score:.1f})，隐蔽建仓 {q_lbl}"
                    o = await mgr.place_arena_order(bot, sym, Side.BUY, OrderType.LIMIT, ask1.price, qty, reason)
                    bot.last_signal = f"跟庄 {meta.name} 成{_fmt_qty_cn(o.filled_quantity, sym, meta.board)} ({st_cn})"
                    bot.last_action_time = snap.sim_time_str
                    return True
        return False
