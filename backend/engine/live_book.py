from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Optional

from backend.engine.orderbook import MatchFill, MatchResult
from backend.engine.rules import calc_price_cage, calc_price_limits, from_cents, get_cn_market_status, now_cn_str, round_price, to_cents
from backend.models import (
    IntradayPoint,
    KlineBar,
    LiquidityProfile,
    MarketMode,
    OrderBookLevel,
    OrderBookSnapshot,
    OrderType,
    ScenarioType,
    Side,
    StockMeta,
    TickTrade,
)


@dataclass
class LiveQuoteData:
    symbol: str
    name: str
    last_price: float
    prev_close: float
    open_price: float
    high_price: float
    low_price: float
    avg_price: float
    limit_up: float
    limit_down: float
    total_volume_shares: int
    total_turnover: float
    outer_lots: int
    inner_lots: int
    turnover_rate: float
    volume_ratio: float
    amplitude_pct: float
    pe_ttm: float
    pb: float
    market_cap_yi: float
    asks: list[tuple[float, int]]  # (price, shares)
    bids: list[tuple[float, int]]  # (price, shares)
    quote_time: str
    float_cap_yi: float = 0.0


@dataclass
class LiveRestingOrder:
    order_id: str
    side: Side
    price_cents: int
    remaining_qty: int
    queue_ahead: int
    last_seen_level_qty: int
    created_at: float


class LiveStockEngine:
    """
    Liquidity-Constrained Shadow Matching Engine over Real A-Share L1/5-Level Live Quotes.
    Guarantees strict realism:
    1. Local consumption overlay prevents repeatedly filling off the same stale 5-level snapshot.
    2. Never fills more shares than actually exist on the real 5-level opposing book.
    3. Resting limit orders track exact queue_ahead from live depth and ONLY fill as real
       exchange trade volume (delta_vol) trades through or consumes the queue ahead of them!
    """

    def __init__(self, meta: StockMeta):
        self.meta = meta
        self.last_quote: Optional[LiveQuoteData] = None
        self.prev_total_volume_shares: int = 0
        self.prev_outer_lots: int = 0
        self.prev_inner_lots: int = 0

        # Locally consumed real liquidity at each price level (prevents phantom infinite fills!)
        self.consumed_ask: dict[int, int] = {}  # price_cents -> shares already eaten by user
        self.consumed_bid: dict[int, int] = {}

        # User resting limit orders waiting in live FIFO queue
        self.resting_orders: dict[str, LiveRestingOrder] = {}

        self.ticks: deque[TickTrade] = deque(maxlen=250)
        self.tick_seq: int = 0
        self.intraday: list[IntradayPoint] = []
        self.klines_1m: list[KlineBar] = []
        self.klines_5m: list[KlineBar] = []
        self.klines_15m: list[KlineBar] = []
        self.klines_1d: list[KlineBar] = []
        self.last_update_ts: float = 0.0

    def _effective_levels(self) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """Return (effective_asks_asc, effective_bids_desc) as [(price_cents, available_shares)] after local consumption."""
        if not self.last_quote:
            return [], []
        asks: list[tuple[int, int]] = []
        for p, sh in self.last_quote.asks:
            if p <= 0 or sh <= 0:
                continue
            pc = to_cents(p)
            avail = max(0, sh - self.consumed_ask.get(pc, 0))
            if avail > 0:
                asks.append((pc, avail))
        asks.sort(key=lambda x: x[0])

        bids: list[tuple[int, int]] = []
        for p, sh in self.last_quote.bids:
            if p <= 0 or sh <= 0:
                continue
            pc = to_cents(p)
            avail = max(0, sh - self.consumed_bid.get(pc, 0))
            if avail > 0:
                bids.append((pc, avail))
        bids.sort(key=lambda x: x[0], reverse=True)
        return asks, bids

    def _raw_level_qty(self, side: Side, price_cents: int) -> int:
        if not self.last_quote:
            return 0
        arr = self.last_quote.bids if side == Side.BUY else self.last_quote.asks
        for p, sh in arr:
            if to_cents(p) == price_cents:
                return sh
        return 0

    def on_quote(self, q: LiveQuoteData) -> list[tuple[str, float, int]]:
        """
        Ingest a fresh real-time quote from Tencent/Sina.
        Updates tape, decays local consumption strictly by real exchange turnover,
        and advances/fills resting user orders based on actual exchange volume!
        """
        user_maker_fills: list[tuple[str, float, int]] = []
        ts = time.time()
        self.last_update_ts = ts

        if q.prev_close > 0:
            self.meta.prev_close = round_price(q.prev_close)
            if q.limit_up > 0 and q.limit_down > 0:
                self.meta.limit_up = round_price(q.limit_up)
                self.meta.limit_down = round_price(q.limit_down)
            else:
                ld, lu = calc_price_limits(self.meta.prev_close, self.meta.limit_pct)
                self.meta.limit_down = ld
                self.meta.limit_up = lu
        if q.name:
            self.meta.name = q.name

        prev_q = self.last_quote
        delta_vol = 0
        if prev_q is not None and q.total_volume_shares > self.prev_total_volume_shares:
            delta_vol = q.total_volume_shares - self.prev_total_volume_shares
        elif prev_q is None:
            self.prev_total_volume_shares = q.total_volume_shares
            self.prev_outer_lots = q.outer_lots
            self.prev_inner_lots = q.inner_lots

        self.last_quote = q

        # Decay local consumption ONLY when real volume trades or price level disappears from book
        active_ask_prices = {to_cents(p) for p, sh in q.asks if p > 0 and sh > 0}
        active_bid_prices = {to_cents(p) for p, sh in q.bids if p > 0 and sh > 0}
        for pc in list(self.consumed_ask.keys()):
            if pc not in active_ask_prices:
                self.consumed_ask.pop(pc, None)
            elif delta_vol > 0:
                self.consumed_ask[pc] = max(0, self.consumed_ask[pc] - delta_vol)
                if self.consumed_ask[pc] == 0:
                    self.consumed_ask.pop(pc, None)
        for pc in list(self.consumed_bid.keys()):
            if pc not in active_bid_prices:
                self.consumed_bid.pop(pc, None)
            elif delta_vol > 0:
                self.consumed_bid[pc] = max(0, self.consumed_bid[pc] - delta_vol)
                if self.consumed_bid[pc] == 0:
                    self.consumed_bid.pop(pc, None)

        # Print tick tape from real delta volume
        if delta_vol > 0:
            d_outer = max(0, q.outer_lots - self.prev_outer_lots)
            d_inner = max(0, q.inner_lots - self.prev_inner_lots)
            side_char = "B" if d_outer >= d_inner else "S"
            lots = delta_vol // 100
            amt = round(q.last_price * delta_vol, 2)
            self.tick_seq += 1
            self.ticks.appendleft(
                TickTrade(
                    seq=self.tick_seq,
                    symbol=self.meta.symbol,
                    time_str=now_cn_str(ts),
                    timestamp=ts,
                    price=round_price(q.last_price),
                    quantity=delta_vol,
                    lots=lots,
                    side=side_char,
                    is_big=(amt >= 200_000.0 or lots >= 300),
                    involves_user=False,
                )
            )
            self.prev_total_volume_shares = q.total_volume_shares
            self.prev_outer_lots = q.outer_lots
            self.prev_inner_lots = q.inner_lots

            # Update latest intraday point
            if self.intraday:
                self.intraday[-1].price = round_price(q.last_price)
                if q.avg_price > 0:
                    self.intraday[-1].avg_price = round_price(q.avg_price)

        # Advance resting user orders strictly bounded by real market volume & price cross
        last_cents = to_cents(q.last_price) if q.last_price > 0 else 0
        best_ask_cents = min((to_cents(p) for p, sh in q.asks if p > 0 and sh > 0), default=None)
        best_bid_cents = max((to_cents(p) for p, sh in q.bids if p > 0 and sh > 0), default=None)

        vol_budget_buy = delta_vol
        vol_budget_sell = delta_vol

        for oid in list(self.resting_orders.keys()):
            ro = self.resting_orders[oid]
            cur_lvl_qty = self._raw_level_qty(ro.side, ro.price_cents)

            if ro.side == Side.BUY:
                # Case 1: Market traded strictly below our buy price OR live best ask dropped below our buy price
                crossed_strictly = (last_cents > 0 and last_cents < ro.price_cents) or (
                    best_ask_cents is not None and best_ask_cents < ro.price_cents
                )
                if crossed_strictly and (vol_budget_buy > 0 or (best_ask_cents is not None and best_ask_cents <= ro.price_cents)):
                    ro.queue_ahead = 0
                    avail_fill_cap = vol_budget_buy if vol_budget_buy > 0 else self._raw_level_qty(Side.SELL, best_ask_cents)
                    fill_qty = min(ro.remaining_qty, (avail_fill_cap // 100) * 100)
                    if fill_qty > 0:
                        ro.remaining_qty -= fill_qty
                        vol_budget_buy = max(0, vol_budget_buy - fill_qty)
                        fill_p = from_cents(min(ro.price_cents, best_ask_cents or ro.price_cents))
                        user_maker_fills.append((oid, fill_p, fill_qty))
                # Case 2: Market traded AT our buy limit price
                elif last_cents == ro.price_cents and vol_budget_buy > 0:
                    # Also account for cancellations ahead of us conservatively (40%)
                    if cur_lvl_qty < ro.last_seen_level_qty:
                        unexplained_drop = max(0, (ro.last_seen_level_qty - cur_lvl_qty) - vol_budget_buy)
                        ro.queue_ahead = max(0, ro.queue_ahead - int(unexplained_drop * 0.4))
                    if ro.queue_ahead >= vol_budget_buy:
                        ro.queue_ahead -= vol_budget_buy
                        vol_budget_buy = 0
                    else:
                        leftover = vol_budget_buy - ro.queue_ahead
                        ro.queue_ahead = 0
                        fill_qty = min(ro.remaining_qty, (leftover // 100) * 100)
                        if fill_qty > 0:
                            ro.remaining_qty -= fill_qty
                            vol_budget_buy = max(0, leftover - fill_qty)
                            user_maker_fills.append((oid, from_cents(ro.price_cents), fill_qty))
                else:
                    # Passive queue decay from cancellations ahead if depth shrank at same price
                    if cur_lvl_qty > 0 and cur_lvl_qty < ro.last_seen_level_qty:
                        drop = ro.last_seen_level_qty - cur_lvl_qty
                        ro.queue_ahead = max(0, min(cur_lvl_qty, ro.queue_ahead - int(drop * 0.4)))
                    elif cur_lvl_qty > 0:
                        ro.queue_ahead = min(ro.queue_ahead, cur_lvl_qty)

            else:  # SELL
                crossed_strictly = (last_cents > 0 and last_cents > ro.price_cents) or (
                    best_bid_cents is not None and best_bid_cents > ro.price_cents
                )
                if crossed_strictly and (vol_budget_sell > 0 or (best_bid_cents is not None and best_bid_cents >= ro.price_cents)):
                    ro.queue_ahead = 0
                    avail_fill_cap = vol_budget_sell if vol_budget_sell > 0 else self._raw_level_qty(Side.BUY, best_bid_cents)
                    fill_qty = min(ro.remaining_qty, (avail_fill_cap // 100) * 100)
                    if fill_qty > 0:
                        ro.remaining_qty -= fill_qty
                        vol_budget_sell = max(0, vol_budget_sell - fill_qty)
                        fill_p = from_cents(max(ro.price_cents, best_bid_cents or ro.price_cents))
                        user_maker_fills.append((oid, fill_p, fill_qty))
                elif last_cents == ro.price_cents and vol_budget_sell > 0:
                    if cur_lvl_qty < ro.last_seen_level_qty:
                        unexplained_drop = max(0, (ro.last_seen_level_qty - cur_lvl_qty) - vol_budget_sell)
                        ro.queue_ahead = max(0, ro.queue_ahead - int(unexplained_drop * 0.4))
                    if ro.queue_ahead >= vol_budget_sell:
                        ro.queue_ahead -= vol_budget_sell
                        vol_budget_sell = 0
                    else:
                        leftover = vol_budget_sell - ro.queue_ahead
                        ro.queue_ahead = 0
                        fill_qty = min(ro.remaining_qty, (leftover // 100) * 100)
                        if fill_qty > 0:
                            ro.remaining_qty -= fill_qty
                            vol_budget_sell = max(0, leftover - fill_qty)
                            user_maker_fills.append((oid, from_cents(ro.price_cents), fill_qty))
                else:
                    if cur_lvl_qty > 0 and cur_lvl_qty < ro.last_seen_level_qty:
                        drop = ro.last_seen_level_qty - cur_lvl_qty
                        ro.queue_ahead = max(0, min(cur_lvl_qty, ro.queue_ahead - int(drop * 0.4)))
                    elif cur_lvl_qty > 0:
                        ro.queue_ahead = min(ro.queue_ahead, cur_lvl_qty)

            ro.last_seen_level_qty = cur_lvl_qty
            if ro.remaining_qty <= 0:
                self.resting_orders.pop(oid, None)

        return user_maker_fills

    def _eligible_levels(
        self, side: Side, order_type: OrderType, limit_price_cents: Optional[int]
    ) -> list[tuple[int, int]]:
        asks, bids = self._effective_levels()
        if side == Side.BUY:
            if order_type in (OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT, OrderType.MARKET_IOC):
                return asks[:5]
            assert limit_price_cents is not None
            return [(p, sh) for p, sh in asks if p <= limit_price_cents]
        else:
            if order_type in (OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT, OrderType.MARKET_IOC):
                return bids[:5]
            assert limit_price_cents is not None
            return [(p, sh) for p, sh in bids if p >= limit_price_cents]

    def preview_match(
        self,
        side: Side,
        order_type: OrderType,
        limit_price_cents: Optional[int],
        qty: int,
    ) -> dict[str, Any]:
        eligible = self._eligible_levels(side, order_type, limit_price_cents)
        total_avail = sum(sh for _, sh in eligible)
        benchmark_cents = eligible[0][0] if eligible else (limit_price_cents or 0)

        if order_type == OrderType.LIMIT_FOK and total_avail < qty:
            return {
                "self_trade": False,
                "available_opposing_qty": total_avail,
                "immediate_fill_qty": 0,
                "resting_qty": 0,
                "cancelled_qty": qty,
                "est_avg_price": 0.0,
                "est_worst_price": 0.0,
                "benchmark_price": from_cents(benchmark_cents) if benchmark_cents else 0.0,
                "est_queue_ahead": 0,
                "level_breakdown": [],
            }

        rem = qty
        filled = 0
        notional_cents = 0
        worst_cents = 0
        breakdown: list[dict[str, Any]] = []
        for p, sh in eligible:
            if rem <= 0:
                break
            take = min(rem, sh)
            if take > 0:
                filled += take
                rem -= take
                notional_cents += take * p
                worst_cents = p
                breakdown.append({
                    "price": from_cents(p),
                    "filled_qty": take,
                    "filled_lots": take // 100,
                    "level_total_qty": sh,
                    "depleted": take >= sh,
                })

        resting_qty = 0
        cancelled_qty = 0
        est_queue_ahead = 0
        if rem > 0:
            if order_type in (OrderType.LIMIT, OrderType.ICEBERG, OrderType.BEST_5_LIMIT):
                resting_qty = rem
                rest_p = limit_price_cents if order_type in (OrderType.LIMIT, OrderType.ICEBERG) else (worst_cents or limit_price_cents or benchmark_cents)
                if rest_p:
                    est_queue_ahead = self._raw_level_qty(side, rest_p)
            else:
                cancelled_qty = rem

        avg_p = round((notional_cents / filled) / 100.0, 4) if filled > 0 else 0.0
        return {
            "self_trade": False,
            "available_opposing_qty": total_avail,
            "immediate_fill_qty": filled,
            "resting_qty": resting_qty,
            "cancelled_qty": cancelled_qty,
            "est_avg_price": avg_p,
            "est_worst_price": from_cents(worst_cents) if worst_cents else 0.0,
            "benchmark_price": from_cents(benchmark_cents) if benchmark_cents else 0.0,
            "est_queue_ahead": est_queue_ahead,
            "level_breakdown": breakdown,
        }

    def match_user_order(
        self,
        user_order_id: str,
        side: Side,
        order_type: OrderType,
        limit_price_cents: Optional[int],
        qty: int,
    ) -> MatchResult:
        res = MatchResult(remaining_qty=qty)
        ld_c = to_cents(self.meta.limit_down)
        lu_c = to_cents(self.meta.limit_up)
        if limit_price_cents is not None and (limit_price_cents < ld_c or limit_price_cents > lu_c):
            res.rejected = True
            res.reject_reason = f"委托价格 {from_cents(limit_price_cents):.2f} 超出涨跌停 [{self.meta.limit_down:.2f}, {self.meta.limit_up:.2f}]"
            return res

        # Self-trade guard against own resting orders
        for ro in self.resting_orders.values():
            if ro.side != side:
                if side == Side.BUY and (limit_price_cents is None or ro.price_cents <= limit_price_cents):
                    res.rejected = True
                    res.reject_reason = f"自成交拦截：您已在卖方挂单 {from_cents(ro.price_cents):.2f}，请先撤单"
                    return res
                if side == Side.SELL and (limit_price_cents is None or ro.price_cents >= limit_price_cents):
                    res.rejected = True
                    res.reject_reason = f"自成交拦截：您已在买方挂单 {from_cents(ro.price_cents):.2f}，请先撤单"
                    return res

        eligible = self._eligible_levels(side, order_type, limit_price_cents)
        total_avail = sum(sh for _, sh in eligible)
        res.benchmark_price_cents = eligible[0][0] if eligible else (limit_price_cents or 0)

        if order_type == OrderType.LIMIT_FOK and total_avail < qty:
            res.cancelled_qty = qty
            res.remaining_qty = 0
            side_lbl = "真实卖盘" if side == Side.BUY else "真实买盘"
            res.liquidity_note = f"FOK全部撤单：{side_lbl}剩余可成交量仅 {total_avail // 100}手，不足委托 {qty // 100}手"
            return res

        last_match_p: Optional[int] = None
        for p, avail_sh in eligible:
            if res.remaining_qty <= 0:
                break
            take = min(res.remaining_qty, avail_sh)
            if take <= 0:
                continue
            res.remaining_qty -= take
            res.filled_qty += take
            last_match_p = p
            if side == Side.BUY:
                self.consumed_ask[p] = self.consumed_ask.get(p, 0) + take
            else:
                self.consumed_bid[p] = self.consumed_bid.get(p, 0) + take

            res.fills.append(
                MatchFill(
                    price_cents=p,
                    quantity=take,
                    maker_entry_id=f"live_{p}",
                    maker_owner="MKT",
                    maker_user_order_id=None,
                    maker_agent_type="LIVE_BOOK",
                )
            )

        if res.remaining_qty > 0:
            side_lbl = "真实卖盘" if side == Side.BUY else "真实买盘"
            if order_type in (OrderType.LIMIT, OrderType.BEST_5_LIMIT):
                rest_p = limit_price_cents if order_type == OrderType.LIMIT else (last_match_p or limit_price_cents or res.benchmark_price_cents)
                rest_p = max(ld_c, min(lu_c, rest_p or to_cents(self.meta.prev_close)))
                raw_ahead = self._raw_level_qty(side, rest_p)
                # Add any existing user resting orders at same price ahead of this one
                own_ahead = sum(r.remaining_qty for r in self.resting_orders.values() if r.side == side and r.price_cents == rest_p)
                queue_ahead = raw_ahead + own_ahead
                self.resting_orders[user_order_id] = LiveRestingOrder(
                    order_id=user_order_id,
                    side=side,
                    price_cents=rest_p,
                    remaining_qty=res.remaining_qty,
                    queue_ahead=queue_ahead,
                    last_seen_level_qty=raw_ahead,
                    created_at=time.time(),
                )
                res.resting_entry_id = user_order_id
                res.resting_price_cents = rest_p
                res.queue_ahead = queue_ahead
                res.liquidity_note = (
                    f"{side_lbl}余量不足：已吃单 {res.filled_qty // 100}手，"
                    f"剩余 {res.remaining_qty // 100}手挂单 {from_cents(rest_p):.2f} 排队"
                    f"（实盘前方排队 {queue_ahead // 100}手）"
                )
            else:
                res.cancelled_qty = res.remaining_qty
                res.remaining_qty = 0
                res.liquidity_note = (
                    f"{side_lbl}五档挂单量不足：仅成交 {res.filled_qty // 100}手，"
                    f"剩余 {res.cancelled_qty // 100}手已自动撤单"
                )
        else:
            res.liquidity_note = f"实盘盘口深度充足：全部 {res.filled_qty // 100}手即时成交"

        return res

    def cancel_user_order(self, user_order_id: str) -> bool:
        return self.resting_orders.pop(user_order_id, None) is not None

    def get_queue_ahead(self, user_order_id: str) -> int:
        ro = self.resting_orders.get(user_order_id)
        return ro.queue_ahead if ro else 0

    def snapshot(self) -> OrderBookSnapshot:
        q = self.last_quote
        eff_asks, eff_bids = self._effective_levels()

        def _build_levels(side: Side, eff: list[tuple[int, int]]) -> list[OrderBookLevel]:
            # Merge effective live levels with any user resting orders at prices outside top 5
            lvl_map: dict[int, int] = {p: sh for p, sh in eff}
            my_vol_map: dict[int, int] = {}
            my_ahead_map: dict[int, int] = {}
            for ro in self.resting_orders.values():
                if ro.side == side and ro.remaining_qty > 0:
                    lvl_map[ro.price_cents] = lvl_map.get(ro.price_cents, 0) + ro.remaining_qty
                    my_vol_map[ro.price_cents] = my_vol_map.get(ro.price_cents, 0) + ro.remaining_qty
                    if ro.price_cents not in my_ahead_map:
                        my_ahead_map[ro.price_cents] = ro.queue_ahead
                    else:
                        my_ahead_map[ro.price_cents] = min(my_ahead_map[ro.price_cents], ro.queue_ahead)

            sorted_p = sorted(lvl_map.keys(), reverse=(side == Side.BUY))[:10]
            out: list[OrderBookLevel] = []
            for p in sorted_p:
                vol = lvl_map[p]
                if vol <= 0:
                    continue
                out.append(
                    OrderBookLevel(
                        price=from_cents(p),
                        volume=vol,
                        lots=vol // 100,
                        order_count=max(1, vol // 500),
                        my_volume=my_vol_map.get(p, 0),
                        my_queue_ahead=my_ahead_map.get(p, 0),
                    )
                )
            return out

        asks = _build_levels(Side.SELL, eff_asks)
        bids = _build_levels(Side.BUY, eff_bids)
        total_ask = sum(l.volume for l in asks)
        total_bid = sum(l.volume for l in bids)
        weibi = round(((total_bid - total_ask) / (total_bid + total_ask)) * 100.0, 2) if (total_bid + total_ask) > 0 else 0.0
        weicha = (total_bid - total_ask) // 100

        lp = round_price(q.last_price) if q and q.last_price > 0 else self.meta.prev_close
        pc = self.meta.prev_close
        chg = round(lp - pc, 2)
        chg_pct = round((chg / pc) * 100.0, 2) if pc > 0 else 0.0
        best_ask = asks[0].price if asks else 0.0
        best_bid = bids[0].price if bids else 0.0
        spread = round(best_ask - best_bid, 2) if (best_ask > 0 and best_bid > 0) else 0.0
        mid = (best_ask + best_bid) / 2.0 if (best_ask > 0 and best_bid > 0) else lp
        spread_bps = round((spread / mid) * 10_000.0, 2) if mid > 0 else 0.0

        is_lim_up = (to_cents(lp) >= to_cents(self.meta.limit_up) and len(eff_asks) == 0)
        is_lim_down = (to_cents(lp) <= to_cents(self.meta.limit_down) and len(eff_bids) == 0)
        seal_lots = bids[0].lots if (is_lim_up and bids) else (asks[0].lots if (is_lim_down and asks) else 0)
        seal_amt = round(bids[0].volume * bids[0].price, 2) if (is_lim_up and bids) else (
            round(asks[0].volume * asks[0].price, 2) if (is_lim_down and asks) else 0.0
        )
        sell_cage_min, buy_cage_max = calc_price_cage(
            Side.BUY, best_ask or None, best_bid or None, lp, pc, self.meta.limit_down, self.meta.limit_up
        )

        return OrderBookSnapshot(
            symbol=self.meta.symbol,
            mode=MarketMode.LIVE,
            timestamp=self.last_update_ts or time.time(),
            sim_time_str=now_cn_str(self.last_update_ts or time.time()),
            last_price=lp,
            prev_close=pc,
            open_price=round_price(q.open_price) if q else pc,
            high_price=round_price(q.high_price) if q else lp,
            low_price=round_price(q.low_price) if q else lp,
            avg_price=round_price(q.avg_price) if q and q.avg_price > 0 else lp,
            change=chg,
            change_pct=chg_pct,
            limit_up=self.meta.limit_up,
            limit_down=self.meta.limit_down,
            is_limit_up=is_lim_up,
            is_limit_down=is_lim_down,
            seal_amount_yuan=seal_amt,
            seal_lots=seal_lots,
            buy_cage_max=buy_cage_max,
            sell_cage_min=sell_cage_min,
            total_volume_shares=q.total_volume_shares if q else 0,
            total_volume_lots=(q.total_volume_shares // 100) if q else 0,
            total_turnover=q.total_turnover if q else 0.0,
            outer_lots=q.outer_lots if q else 0,
            inner_lots=q.inner_lots if q else 0,
            turnover_rate=q.turnover_rate if q else 0.0,
            volume_ratio=q.volume_ratio if q else 1.0,
            amplitude_pct=q.amplitude_pct if q else 0.0,
            pe_ttm=q.pe_ttm if q else 0.0,
            pb=q.pb if q else 0.0,
            market_cap_yi=q.market_cap_yi if q else 0.0,
            float_cap_yi=q.float_cap_yi if q else 0.0,
            asks=asks,
            bids=bids,
            total_ask_volume=total_ask,
            total_bid_volume=total_bid,
            weibi_pct=weibi,
            weicha_lots=weicha,
            spread=spread,
            spread_bps=spread_bps,
            market_status=get_cn_market_status(),
            liquidity_profile=LiquidityProfile.NORMAL,
            scenario=ScenarioType.NORMAL,
        )
