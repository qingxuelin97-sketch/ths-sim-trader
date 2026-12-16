from __future__ import annotations

import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.engine.rules import from_cents, to_cents
from backend.models import OrderBookLevel, OrderType, QueueOrderItem, Side


@dataclass
class BookEntry:
    entry_id: str
    side: Side
    price_cents: int
    visible_qty: int
    hidden_qty: int
    peak_size: int
    initial_qty: int
    owner: str  # "MKT" | "USER"
    timestamp: float
    user_order_id: Optional[str] = None
    agent_type: str = "MM"

    @property
    def remaining_qty(self) -> int:
        return self.visible_qty + self.hidden_qty

    @remaining_qty.setter
    def remaining_qty(self, val: int) -> None:
        # Used by call auction clear or direct trim
        diff = self.remaining_qty - val
        if diff <= 0:
            self.visible_qty += -diff
            return
        take_vis = min(self.visible_qty, diff)
        self.visible_qty -= take_vis
        rem = diff - take_vis
        if rem > 0:
            self.hidden_qty = max(0, self.hidden_qty - rem)
        if self.visible_qty == 0 and self.hidden_qty > 0:
            reload_qty = min(self.peak_size or self.hidden_qty, self.hidden_qty)
            self.visible_qty = reload_qty
            self.hidden_qty -= reload_qty

    @property
    def is_iceberg(self) -> bool:
        return self.hidden_qty > 0 or (self.peak_size > 0 and self.initial_qty > self.peak_size)


@dataclass
class PriceLevel:
    price_cents: int
    queue: deque[BookEntry] = field(default_factory=deque)
    total_qty: int = 0
    visible_total_qty: int = 0

    def append(self, entry: BookEntry) -> None:
        self.queue.append(entry)
        self.total_qty += entry.remaining_qty
        self.visible_total_qty += entry.visible_qty

    def recompute_totals(self) -> None:
        self.total_qty = sum(e.remaining_qty for e in self.queue)
        self.visible_total_qty = sum(e.visible_qty for e in self.queue)

    def remove_entry(self, entry_id: str) -> Optional[BookEntry]:
        for idx, item in enumerate(self.queue):
            if item.entry_id == entry_id:
                del self.queue[idx]
                self.recompute_totals()
                return item
        return None


@dataclass
class MatchFill:
    price_cents: int
    quantity: int
    maker_entry_id: str
    maker_owner: str
    maker_user_order_id: Optional[str]
    maker_agent_type: str
    hit_iceberg: bool = False


@dataclass
class MatchResult:
    fills: list[MatchFill] = field(default_factory=list)
    filled_qty: int = 0
    remaining_qty: int = 0
    resting_entry_id: Optional[str] = None
    resting_price_cents: Optional[int] = None
    queue_ahead: int = 0
    cancelled_qty: int = 0
    rejected: bool = False
    reject_reason: str = ""
    liquidity_note: str = ""
    benchmark_price_cents: int = 0
    stp_cancelled_orders: list[tuple[str, int, bool]] = field(default_factory=list)
    stp_decremented_incoming_qty: int = 0


class LimitOrderBook:
    """
    Institutional-Grade Price-Time Priority (FIFO) Limit Order Book for Chinese A-Shares.
    - Integer cent prices (zero float drift)
    - True Iceberg Order mechanics (only visible_qty shown on public book; reload moves to BACK of FIFO queue!)
    - Supports both Continuous Trading (no crossing) and Call Auction crossing queues
    - Exposes Level-2 individual order-by-order queue breakdown for Bid 1 / Ask 1
    """

    def __init__(self, symbol: str, limit_down: float, limit_up: float):
        self.symbol = symbol
        self.limit_down_cents = to_cents(limit_down)
        self.limit_up_cents = to_cents(limit_up)
        self.bids: dict[int, PriceLevel] = {}
        self.asks: dict[int, PriceLevel] = {}
        self.entries: dict[str, BookEntry] = {}
        self.user_order_to_entry: dict[str, str] = {}

    def update_limits(self, limit_down: float, limit_up: float) -> None:
        self.limit_down_cents = to_cents(limit_down)
        self.limit_up_cents = to_cents(limit_up)

    def clear_market_orders(self) -> None:
        to_remove = [eid for eid, e in self.entries.items() if e.owner != "USER"]
        for eid in to_remove:
            self.cancel_entry(eid)

    def clear_all(self) -> None:
        self.bids.clear()
        self.asks.clear()
        self.entries.clear()
        self.user_order_to_entry.clear()

    def _book_for_side(self, side: Side) -> dict[int, PriceLevel]:
        return self.bids if side == Side.BUY else self.asks

    def best_bid_cents(self) -> Optional[int]:
        return max(self.bids.keys()) if self.bids else None

    def best_ask_cents(self) -> Optional[int]:
        return min(self.asks.keys()) if self.asks else None

    def sorted_bid_prices(self) -> list[int]:
        return sorted(self.bids.keys(), reverse=True)

    def sorted_ask_prices(self) -> list[int]:
        return sorted(self.asks.keys())

    def _clamp_price(self, price_cents: int) -> int:
        return max(self.limit_down_cents, min(self.limit_up_cents, price_cents))

    def _make_entry(
        self,
        side: Side,
        price_cents: int,
        qty: int,
        owner: str,
        user_order_id: Optional[str],
        agent_type: str,
        display_qty: Optional[int] = None,
    ) -> BookEntry:
        eid = f"u_{uuid.uuid4().hex[:12]}" if owner == "USER" else f"m_{uuid.uuid4().hex[:12]}"
        if display_qty and 0 < display_qty < qty:
            vis = display_qty
            hid = qty - display_qty
            peak = display_qty
        else:
            vis = qty
            hid = 0
            peak = 0
        return BookEntry(
            entry_id=eid,
            side=side,
            price_cents=price_cents,
            visible_qty=vis,
            hidden_qty=hid,
            peak_size=peak,
            initial_qty=qty,
            owner=owner,
            timestamp=time.time(),
            user_order_id=user_order_id,
            agent_type=agent_type,
        )

    def add_passive_mkt_order(
        self,
        side: Side,
        price_cents: int,
        qty: int,
        agent_type: str = "MM",
        display_qty: Optional[int] = None,
        allow_cross: bool = False,
    ) -> Optional[str]:
        """Add passive liquidity (or auction order when allow_cross=True) directly to a price level."""
        if qty <= 0:
            return None
        if price_cents < self.limit_down_cents or price_cents > self.limit_up_cents:
            return None
        if not allow_cross:
            if side == Side.BUY:
                ba = self.best_ask_cents()
                if ba is not None and price_cents >= ba:
                    return None
            else:
                bb = self.best_bid_cents()
                if bb is not None and price_cents <= bb:
                    return None

        entry = self._make_entry(side, price_cents, qty, "MKT", None, agent_type, display_qty=display_qty)
        book = self._book_for_side(side)
        level = book.get(price_cents)
        if level is None:
            level = PriceLevel(price_cents=price_cents)
            book[price_cents] = level
        level.append(entry)
        self.entries[entry.entry_id] = entry
        return entry.entry_id

    def add_auction_user_order(
        self,
        side: Side,
        price_cents: int,
        qty: int,
        user_order_id: str,
        agent_type: str = "USER",
    ) -> MatchResult:
        """Accept a limit order directly into the crossing book during Call Auction (09:15-09:25 / 14:57-15:00)."""
        res = MatchResult(remaining_qty=qty)
        if price_cents < self.limit_down_cents or price_cents > self.limit_up_cents:
            res.rejected = True
            res.reject_reason = (
                f"集合竞价委托价 {from_cents(price_cents):.2f} 超出涨跌停 "
                f"[{from_cents(self.limit_down_cents):.2f}, {from_cents(self.limit_up_cents):.2f}]"
            )
            return res

        book = self._book_for_side(side)
        level = book.get(price_cents)
        if level is None:
            level = PriceLevel(price_cents=price_cents)
            book[price_cents] = level
        res.queue_ahead = level.total_qty
        entry = self._make_entry(side, price_cents, qty, "USER", user_order_id, agent_type)
        level.append(entry)
        self.entries[entry.entry_id] = entry
        self.user_order_to_entry[user_order_id] = entry.entry_id
        res.resting_entry_id = entry.entry_id
        res.resting_price_cents = price_cents
        res.benchmark_price_cents = price_cents
        res.liquidity_note = (
            f"已进入集合竞价委托簿 ¥{from_cents(price_cents):.2f}（同价队前 {res.queue_ahead // 100}手，待统一撮合）"
        )
        return res

    def cancel_entry(self, entry_id: str) -> Optional[BookEntry]:
        entry = self.entries.pop(entry_id, None)
        if entry is None:
            return None
        book = self._book_for_side(entry.side)
        level = book.get(entry.price_cents)
        if level is not None:
            level.remove_entry(entry_id)
            if level.total_qty <= 0 or not level.queue:
                book.pop(entry.price_cents, None)
        if entry.user_order_id:
            self.user_order_to_entry.pop(entry.user_order_id, None)
        return entry

    def cancel_user_order(self, user_order_id: str) -> Optional[BookEntry]:
        eid = self.user_order_to_entry.get(user_order_id)
        if not eid:
            return None
        return self.cancel_entry(eid)

    def trim_mkt_liquidity(self, side: Side, price_cents: int, reduce_qty: int, prefer_front: bool = False) -> int:
        """Simulate market participants cancelling quotes at a price level. Never cancels USER orders."""
        book = self._book_for_side(side)
        level = book.get(price_cents)
        if level is None or reduce_qty <= 0:
            return 0

        cancelled = 0
        indices = range(len(level.queue)) if prefer_front else range(len(level.queue) - 1, -1, -1)
        to_delete: list[str] = []
        for idx in indices:
            if cancelled >= reduce_qty:
                break
            entry = level.queue[idx]
            if entry.owner == "USER":
                continue
            take = min(entry.remaining_qty, reduce_qty - cancelled)
            entry.remaining_qty = entry.remaining_qty - take
            cancelled += take
            if entry.remaining_qty <= 0:
                to_delete.append(entry.entry_id)

        for eid in to_delete:
            self.entries.pop(eid, None)
            for i, q_item in enumerate(level.queue):
                if q_item.entry_id == eid:
                    del level.queue[i]
                    break
        level.recompute_totals()
        if level.total_qty <= 0 or not level.queue:
            book.pop(price_cents, None)
        return cancelled

    def _eligible_opposing_prices(
        self,
        side: Side,
        order_type: OrderType,
        limit_price_cents: Optional[int],
    ) -> list[int]:
        if side == Side.BUY:
            prices = self.sorted_ask_prices()
            if order_type in (OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT):
                return prices[:5]
            if order_type == OrderType.MARKET_IOC:
                return prices
            assert limit_price_cents is not None
            return [p for p in prices if p <= limit_price_cents]
        else:
            prices = self.sorted_bid_prices()
            if order_type in (OrderType.BEST_5_IOC, OrderType.BEST_5_LIMIT):
                return prices[:5]
            if order_type == OrderType.MARKET_IOC:
                return prices
            assert limit_price_cents is not None
            return [p for p in prices if p >= limit_price_cents]

    def preview_match(
        self,
        side: Side,
        order_type: OrderType,
        limit_price_cents: Optional[int],
        qty: int,
        stp_mode: str = "REJECT_NEW",
    ) -> dict[str, Any]:
        """
        Non-mutating pre-trade preview based on PUBLICLY VISIBLE orderbook depth
        (just like real traders cannot see hidden iceberg reserves before hitting them!).
        """
        opposing_book = self.asks if side == Side.BUY else self.bids
        eligible_prices = self._eligible_opposing_prices(side, order_type, limit_price_cents)

        if stp_mode == "REJECT_NEW":
            for p in eligible_prices:
                lvl = opposing_book.get(p)
                if lvl and any(e.owner == "USER" for e in lvl.queue):
                    return {
                        "self_trade": True,
                        "self_trade_price": from_cents(p),
                        "available_opposing_qty": 0,
                        "immediate_fill_qty": 0,
                        "resting_qty": 0,
                        "cancelled_qty": 0,
                        "est_avg_price": 0.0,
                        "est_worst_price": 0.0,
                        "benchmark_price": from_cents(eligible_prices[0]) if eligible_prices else 0.0,
                        "est_queue_ahead": 0,
                        "level_breakdown": [],
                    }

        def _non_user_vis(lvl: PriceLevel) -> int:
            return sum(e.visible_qty for e in lvl.queue if e.owner != "USER")

        total_avail = sum(
            _non_user_vis(opposing_book[p]) if stp_mode != "REJECT_NEW" else opposing_book[p].visible_total_qty
            for p in eligible_prices
        )
        benchmark_cents = eligible_prices[0] if eligible_prices else (
            limit_price_cents or (self.best_ask_cents() if side == Side.BUY else self.best_bid_cents()) or 0
        )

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
        for p in eligible_prices:
            if rem <= 0:
                break
            avail_here = opposing_book[p].visible_total_qty
            take = min(rem, avail_here)
            if take > 0:
                filled += take
                rem -= take
                notional_cents += take * p
                worst_cents = p
                breakdown.append({
                    "price": from_cents(p),
                    "filled_qty": take,
                    "filled_lots": take // 100,
                    "level_total_qty": avail_here,
                    "depleted": take >= avail_here,
                })

        resting_qty = 0
        cancelled_qty = 0
        est_queue_ahead = 0
        if rem > 0:
            if order_type in (OrderType.LIMIT, OrderType.ICEBERG):
                resting_qty = rem
                same_book = self._book_for_side(side)
                if limit_price_cents is not None and limit_price_cents in same_book:
                    est_queue_ahead = same_book[limit_price_cents].visible_total_qty
            elif order_type == OrderType.BEST_5_LIMIT:
                resting_qty = rem
                rest_p = worst_cents if worst_cents > 0 else (limit_price_cents or benchmark_cents)
                same_book = self._book_for_side(side)
                if rest_p and rest_p in same_book:
                    est_queue_ahead = same_book[rest_p].visible_total_qty
            else:
                cancelled_qty = rem

        avg_price = round((notional_cents / filled) / 100.0, 4) if filled > 0 else 0.0
        return {
            "self_trade": False,
            "available_opposing_qty": total_avail,
            "immediate_fill_qty": filled,
            "resting_qty": resting_qty,
            "cancelled_qty": cancelled_qty,
            "est_avg_price": avg_price,
            "est_worst_price": from_cents(worst_cents) if worst_cents else 0.0,
            "benchmark_price": from_cents(benchmark_cents) if benchmark_cents else 0.0,
            "est_queue_ahead": est_queue_ahead,
            "level_breakdown": breakdown,
        }

    def match_order(
        self,
        side: Side,
        order_type: OrderType,
        limit_price_cents: Optional[int],
        qty: int,
        owner: str = "MKT",
        user_order_id: Optional[str] = None,
        agent_type: str = "RETAIL",
        display_qty: Optional[int] = None,
        stp_mode: str = "REJECT_NEW",
    ) -> MatchResult:
        """
        Execute incoming order strictly against FIFO book liquidity (including Iceberg reloads & STP!).
        Never fabricates liquidity — if opposing volume is insufficient, unfilled remainder
        either rests in queue (LIMIT / ICEBERG / BEST_5_LIMIT) or cancels (IOC / FOK).
        """
        res = MatchResult(remaining_qty=qty)
        if qty <= 0:
            res.rejected = True
            res.reject_reason = "委托数量必须大于0"
            return res

        if limit_price_cents is not None:
            if limit_price_cents < self.limit_down_cents or limit_price_cents > self.limit_up_cents:
                res.rejected = True
                res.reject_reason = (
                    f"委托价格 {from_cents(limit_price_cents):.2f} 超出涨跌停范围 "
                    f"[{from_cents(self.limit_down_cents):.2f}, {from_cents(self.limit_up_cents):.2f}]"
                )
                return res

        opposing_book = self.asks if side == Side.BUY else self.bids
        eligible_prices = self._eligible_opposing_prices(side, order_type, limit_price_cents)
        res.benchmark_price_cents = (
            eligible_prices[0]
            if eligible_prices
            else (limit_price_cents or (self.best_ask_cents() if side == Side.BUY else self.best_bid_cents()) or 0)
        )

        if owner == "USER":
            if stp_mode == "REJECT_NEW":
                for p in eligible_prices:
                    lvl = opposing_book.get(p)
                    if lvl and any(e.owner == "USER" for e in lvl.queue):
                        res.rejected = True
                        res.reject_reason = f"自成交拦截：对手盘 {from_cents(p):.2f} 元存在您自己的挂单，请先撤单"
                        return res
            elif stp_mode == "CANCEL_RESTING":
                for p in list(eligible_prices):
                    lvl = opposing_book.get(p)
                    if not lvl:
                        continue
                    own_entries = [e for e in lvl.queue if e.owner == "USER"]
                    for oe in own_entries:
                        cqty = oe.remaining_qty
                        uid = oe.user_order_id
                        self.cancel_entry(oe.entry_id)
                        if uid and cqty > 0:
                            res.stp_cancelled_orders.append((uid, cqty, True))
                eligible_prices = self._eligible_opposing_prices(side, order_type, limit_price_cents)

        # FOK liquidity pre-check (includes real hidden reserve at eligible levels just like real exchanges!)
        if order_type == OrderType.LIMIT_FOK:
            total_avail = sum(opposing_book[p].total_qty for p in eligible_prices)
            if total_avail < qty:
                res.cancelled_qty = qty
                res.remaining_qty = 0
                side_label = "卖盘" if side == Side.BUY else "买盘"
                res.liquidity_note = (
                    f"FOK全部撤单：{side_label}可成交量仅 {total_avail // 100}手({total_avail}股)，"
                    f"不足委托 {qty // 100}手({qty}股)"
                )
                return res

        last_match_price: Optional[int] = None
        hit_any_iceberg = False
        for p in eligible_prices:
            if res.remaining_qty <= 0:
                break
            level = opposing_book.get(p)
            if level is None:
                continue

            while res.remaining_qty > 0 and level.queue:
                head = level.queue[0]
                if head.remaining_qty <= 0:
                    level.queue.popleft()
                    self.entries.pop(head.entry_id, None)
                    continue
                if owner == "USER" and head.owner == "USER":
                    if stp_mode == "DECREMENT_AND_CANCEL":
                        dec = min(res.remaining_qty, head.remaining_qty)
                        res.remaining_qty -= dec
                        res.cancelled_qty += dec
                        res.stp_decremented_incoming_qty += dec
                        head.remaining_qty = head.remaining_qty - dec
                        fully_gone = head.remaining_qty <= 0
                        if head.user_order_id and dec > 0:
                            res.stp_cancelled_orders.append((head.user_order_id, dec, fully_gone))
                        if fully_gone:
                            level.queue.popleft()
                            self.entries.pop(head.entry_id, None)
                            if head.user_order_id:
                                self.user_order_to_entry.pop(head.user_order_id, None)
                        continue
                    break

                # Consume ONLY the currently visible peak of head; if iceberg reloads, it loses queue priority!
                avail_slice = head.visible_qty if head.visible_qty > 0 else head.hidden_qty
                fill_qty = min(res.remaining_qty, avail_slice)
                if head.visible_qty >= fill_qty:
                    head.visible_qty -= fill_qty
                else:
                    rem_h = fill_qty - head.visible_qty
                    head.visible_qty = 0
                    head.hidden_qty = max(0, head.hidden_qty - rem_h)

                res.remaining_qty -= fill_qty
                res.filled_qty += fill_qty
                last_match_price = p
                is_ice = head.is_iceberg
                if is_ice:
                    hit_any_iceberg = True

                res.fills.append(
                    MatchFill(
                        price_cents=p,
                        quantity=fill_qty,
                        maker_entry_id=head.entry_id,
                        maker_owner=head.owner,
                        maker_user_order_id=head.user_order_id,
                        maker_agent_type=head.agent_type,
                        hit_iceberg=is_ice,
                    )
                )

                if head.remaining_qty <= 0:
                    level.queue.popleft()
                    self.entries.pop(head.entry_id, None)
                    if head.user_order_id:
                        self.user_order_to_entry.pop(head.user_order_id, None)
                elif head.visible_qty == 0 and head.hidden_qty > 0:
                    # Authentic Iceberg Reload: refresh visible slice and rotate to BACK of FIFO queue!
                    reload_qty = min(head.peak_size or head.hidden_qty, head.hidden_qty)
                    head.visible_qty = reload_qty
                    head.hidden_qty -= reload_qty
                    level.queue.rotate(-1)

            level.recompute_totals()
            if level.total_qty <= 0 or not level.queue:
                opposing_book.pop(p, None)

        # Handle unfilled remainder
        if res.remaining_qty > 0:
            side_label = "卖盘" if side == Side.BUY else "买盘"
            if order_type in (OrderType.LIMIT, OrderType.ICEBERG):
                assert limit_price_cents is not None
                rest_price = limit_price_cents
                same_book = self._book_for_side(side)
                level = same_book.get(rest_price)
                if level is None:
                    level = PriceLevel(price_cents=rest_price)
                    same_book[rest_price] = level
                res.queue_ahead = level.visible_total_qty
                use_disp = display_qty if order_type == OrderType.ICEBERG else None
                if order_type == OrderType.ICEBERG and (not use_disp or use_disp >= res.remaining_qty):
                    use_disp = max(100, (int(res.remaining_qty * 0.2) // 100) * 100)
                entry = self._make_entry(
                    side, rest_price, res.remaining_qty, owner, user_order_id, agent_type, display_qty=use_disp
                )
                level.append(entry)
                self.entries[entry.entry_id] = entry
                if user_order_id:
                    self.user_order_to_entry[user_order_id] = entry.entry_id
                res.resting_entry_id = entry.entry_id
                res.resting_price_cents = rest_price

                ice_tag = f"（冰山单明盘露{entry.visible_qty // 100}手/暗藏{entry.hidden_qty // 100}手）" if entry.hidden_qty > 0 else ""
                if res.filled_qty > 0:
                    res.liquidity_note = (
                        f"{side_label}量不足：已吃单 {res.filled_qty // 100}手，"
                        f"剩余 {res.remaining_qty // 100}手挂单 {from_cents(rest_price):.2f} 排队{ice_tag}"
                        f"（前方 {res.queue_ahead // 100}手）"
                    )
                elif side == Side.BUY and not self.asks and rest_price == self.limit_up_cents:
                    res.liquidity_note = (
                        f"涨停封板无卖盘：委托 {res.remaining_qty // 100}手进入涨停排板队列{ice_tag}"
                        f"（前方封单 {res.queue_ahead // 100}手）"
                    )
                elif side == Side.SELL and not self.bids and rest_price == self.limit_down_cents:
                    res.liquidity_note = (
                        f"跌停封死无买盘：委托 {res.remaining_qty // 100}手进入跌停卖出队列{ice_tag}"
                        f"（前方压单 {res.queue_ahead // 100}手）"
                    )
                else:
                    res.liquidity_note = (
                        f"未触及对手盘：挂单 {from_cents(rest_price):.2f} 排队{ice_tag}"
                        f"（同价前方 {res.queue_ahead // 100}手）"
                    )

            elif order_type == OrderType.BEST_5_LIMIT:
                rest_price = last_match_price or limit_price_cents or (
                    self.limit_up_cents if side == Side.BUY else self.limit_down_cents
                )
                rest_price = self._clamp_price(rest_price)
                same_book = self._book_for_side(side)
                level = same_book.get(rest_price)
                if level is None:
                    level = PriceLevel(price_cents=rest_price)
                    same_book[rest_price] = level
                res.queue_ahead = level.visible_total_qty
                entry = self._make_entry(side, rest_price, res.remaining_qty, owner, user_order_id, agent_type)
                level.append(entry)
                self.entries[entry.entry_id] = entry
                if user_order_id:
                    self.user_order_to_entry[user_order_id] = entry.entry_id
                res.resting_entry_id = entry.entry_id
                res.resting_price_cents = rest_price
                res.liquidity_note = (
                    f"五档{side_label}不足：即时成交 {res.filled_qty // 100}手，"
                    f"剩余 {res.remaining_qty // 100}手转为限价单 {from_cents(rest_price):.2f} 排队"
                )
            else:
                res.cancelled_qty = res.remaining_qty
                res.remaining_qty = 0
                if res.filled_qty == 0:
                    res.liquidity_note = (
                        f"{side_label}流动性枯竭/无对手盘：0股成交，全部 {res.cancelled_qty // 100}手已撤单"
                    )
                else:
                    res.liquidity_note = (
                        f"{side_label}深度不足：仅成交 {res.filled_qty // 100}手，"
                        f"剩余 {res.cancelled_qty // 100}手已自动撤单"
                    )
        else:
            ice_suffix = "（击中盘口隐藏冰山单）" if hit_any_iceberg else ""
            res.liquidity_note = f"对手盘流动性充足：全部 {res.filled_qty // 100}手即时成交{ice_suffix}"

        return res

    def get_queue_ahead(self, user_order_id: str) -> int:
        eid = self.user_order_to_entry.get(user_order_id)
        if not eid:
            return 0
        entry = self.entries.get(eid)
        if not entry:
            return 0
        level = self._book_for_side(entry.side).get(entry.price_cents)
        if not level:
            return 0
        ahead = 0
        for item in level.queue:
            if item.entry_id == eid:
                return ahead
            ahead += item.visible_qty
        return ahead

    def get_top_queue_orders(self, side: Side, limit: int = 16) -> list[QueueOrderItem]:
        """Level-2 individual order-by-order queue at Bid 1 or Ask 1 (同花顺买一/卖一逐笔委托队列)."""
        p = self.best_bid_cents() if side == Side.BUY else self.best_ask_cents()
        if p is None:
            return []
        level = self._book_for_side(side).get(p)
        if not level:
            return []
        out: list[QueueOrderItem] = []
        for entry in list(level.queue)[:limit]:
            if entry.visible_qty <= 0:
                continue
            out.append(
                QueueOrderItem(
                    lots=max(1, entry.visible_qty // 100),
                    shares=entry.visible_qty,
                    is_user=(entry.owner == "USER" and not (entry.user_order_id or "").startswith("BOT:")),
                    is_iceberg=entry.is_iceberg,
                    agent_type=entry.agent_type,
                )
            )
        return out

    def get_levels(self, levels: int = 10) -> tuple[list[OrderBookLevel], list[OrderBookLevel]]:
        """Return (asks_ascending, bids_descending) showing authentic PUBLIC visible depth."""
        def _build(book: dict[int, PriceLevel], sorted_prices: list[int]) -> list[OrderBookLevel]:
            out: list[OrderBookLevel] = []
            for p in sorted_prices[:levels]:
                lvl = book[p]
                if lvl.visible_total_qty <= 0:
                    continue
                my_vol = 0
                my_ahead = 0
                found_user = False
                running = 0
                hidden_sum = 0
                for entry in lvl.queue:
                    hidden_sum += entry.hidden_qty
                    if entry.owner == "USER" and not (entry.user_order_id or "").startswith("BOT:"):
                        if not found_user:
                            my_ahead = running
                            found_user = True
                        my_vol += entry.remaining_qty
                    running += entry.visible_qty
                out.append(
                    OrderBookLevel(
                        price=from_cents(p),
                        volume=lvl.visible_total_qty,
                        lots=lvl.visible_total_qty // 100,
                        hidden_volume=hidden_sum,
                        order_count=len(lvl.queue),
                        my_volume=my_vol,
                        my_queue_ahead=my_ahead if found_user else 0,
                    )
                )
            return out

        return _build(self.asks, self.sorted_ask_prices()), _build(self.bids, self.sorted_bid_prices())

    def total_side_volume(self, side: Side, top_n: Optional[int] = None) -> int:
        book = self._book_for_side(side)
        prices = self.sorted_bid_prices() if side == Side.BUY else self.sorted_ask_prices()
        if top_n is not None:
            prices = prices[:top_n]
        return sum(book[p].visible_total_qty for p in prices)

    def total_mkt_volume(self, side: Side) -> int:
        """Total remaining shares (visible + hidden) held by non-USER market participants on this side."""
        return sum(
            e.remaining_qty
            for e in self.entries.values()
            if e.owner != "USER" and e.side == side
        )
