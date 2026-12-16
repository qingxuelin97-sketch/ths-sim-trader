from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from backend.engine.orderbook import LimitOrderBook, MatchFill
from backend.engine.rules import from_cents, to_cents
from backend.models import CallAuctionSnapshot, SessionPhase, Side


@dataclass
class AuctionClearResult:
    clearing_price_cents: int
    total_matched_shares: int
    unmatched_shares: int
    unmatched_side: str  # "BUY" | "SELL" | "NONE"
    user_fills: list[tuple[str, float, int]]  # (user_order_id, price, qty)


def compute_call_auction_equilibrium(
    book: LimitOrderBook,
    prev_close_cents: int,
    phase: SessionPhase,
    can_cancel: bool,
) -> CallAuctionSnapshot:
    """
    Exact SSE/SZSE Call Auction Equilibrium Price Algorithm (沪深交易所集合竞价撮合原则):
    1. Maximize executable volume: V(p) = min(cum_bid_qty(>= p), cum_ask_qty(<= p))
    2. Tie-breaker 1: Minimize absolute imbalance |cum_bid(>=p) - cum_ask(<=p)|
    3. Tie-breaker 2: Price closest to prev_close (or last_price)
    """
    candidate_prices = sorted(set(book.bids.keys()) | set(book.asks.keys()))
    if not candidate_prices:
        return CallAuctionSnapshot(
            active=True,
            phase=phase,
            can_cancel=can_cancel,
            ref_price=from_cents(prev_close_cents),
            matched_volume_lots=0,
            unmatched_volume_lots=0,
            unmatched_side="NONE",
        )

    # Precompute cumulative bid >= p and ask <= p
    best_p = prev_close_cents
    best_vol = 0
    best_imb = 10**18
    best_unmatched_side = "NONE"

    for p in candidate_prices:
        cum_bid = sum(lvl.total_qty for bp, lvl in book.bids.items() if bp >= p)
        cum_ask = sum(lvl.total_qty for ap, lvl in book.asks.items() if ap <= p)
        exec_vol = min(cum_bid, cum_ask)
        if exec_vol <= 0:
            continue
        imb = abs(cum_bid - cum_ask)
        better = False
        if exec_vol > best_vol:
            better = True
        elif exec_vol == best_vol:
            if imb < best_imb:
                better = True
            elif imb == best_imb and abs(p - prev_close_cents) < abs(best_p - prev_close_cents):
                better = True
        if better:
            best_p = p
            best_vol = exec_vol
            best_imb = imb
            if cum_bid > cum_ask:
                best_unmatched_side = "BUY"
            elif cum_ask > cum_bid:
                best_unmatched_side = "SELL"
            else:
                best_unmatched_side = "NONE"

    if best_vol == 0:
        return CallAuctionSnapshot(
            active=True,
            phase=phase,
            can_cancel=can_cancel,
            ref_price=from_cents(prev_close_cents),
            matched_volume_lots=0,
            unmatched_volume_lots=0,
            unmatched_side="NONE",
        )

    return CallAuctionSnapshot(
        active=True,
        phase=phase,
        can_cancel=can_cancel,
        ref_price=from_cents(best_p),
        matched_volume_lots=best_vol // 100,
        unmatched_volume_lots=best_imb // 100,
        unmatched_side=best_unmatched_side,  # type: ignore[arg-type]
    )


def execute_call_auction_clear(
    book: LimitOrderBook,
    prev_close_cents: int,
    phase: SessionPhase,
) -> AuctionClearResult:
    """
    Clear the Call Auction at 09:25:00 or 15:00:00:
    - All bids >= clearing_price and asks <= clearing_price execute at the single clearing_price,
      strictly prioritizing higher bids / lower asks and FIFO time priority within the clearing price!
    - Unmatched orders remain on the LimitOrderBook for continuous trading!
    """
    snap = compute_call_auction_equilibrium(book, prev_close_cents, phase, can_cancel=False)
    clear_p = to_cents(snap.ref_price)
    match_shares = snap.matched_volume_lots * 100
    user_fills: list[tuple[str, float, int]] = []

    if match_shares <= 0:
        return AuctionClearResult(
            clearing_price_cents=prev_close_cents,
            total_matched_shares=0,
            unmatched_shares=0,
            unmatched_side="NONE",
            user_fills=[],
        )

    # Consume eligible bids (highest price first, FIFO inside level) up to match_shares
    rem_buy = match_shares
    for bp in sorted(book.bids.keys(), reverse=True):
        if bp < clear_p or rem_buy <= 0:
            break
        lvl = book.bids[bp]
        while rem_buy > 0 and lvl.queue:
            head = lvl.queue[0]
            take = min(rem_buy, head.remaining_qty)
            head.remaining_qty -= take
            lvl.total_qty -= take
            rem_buy -= take
            if head.owner == "USER" and head.user_order_id:
                user_fills.append((head.user_order_id, from_cents(clear_p), take))
            if head.remaining_qty <= 0:
                lvl.queue.popleft()
                book.entries.pop(head.entry_id, None)
                if head.user_order_id:
                    book.user_order_to_entry.pop(head.user_order_id, None)
        if lvl.total_qty <= 0 or not lvl.queue:
            book.bids.pop(bp, None)

    # Consume eligible asks (lowest price first, FIFO inside level) up to match_shares
    rem_sell = match_shares
    for ap in sorted(book.asks.keys()):
        if ap > clear_p or rem_sell <= 0:
            break
        lvl = book.asks[ap]
        while rem_sell > 0 and lvl.queue:
            head = lvl.queue[0]
            take = min(rem_sell, head.remaining_qty)
            head.remaining_qty -= take
            lvl.total_qty -= take
            rem_sell -= take
            if head.owner == "USER" and head.user_order_id:
                user_fills.append((head.user_order_id, from_cents(clear_p), take))
            if head.remaining_qty <= 0:
                lvl.queue.popleft()
                book.entries.pop(head.entry_id, None)
                if head.user_order_id:
                    book.user_order_to_entry.pop(head.user_order_id, None)
        if lvl.total_qty <= 0 or not lvl.queue:
            book.asks.pop(ap, None)

    return AuctionClearResult(
        clearing_price_cents=clear_p,
        total_matched_shares=match_shares,
        unmatched_shares=snap.unmatched_volume_lots * 100,
        unmatched_side=snap.unmatched_side,
        user_fills=user_fills,
    )
