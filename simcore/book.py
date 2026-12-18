"""Price-time priority limit order book with continuous matching and call auctions.

All prices are integer cents, all quantities are shares.  Every resting order
belongs to an owner id so fills can be settled against finite accounts.
"""
from __future__ import annotations

import bisect
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Optional

BUY, SELL = 1, -1


class Order:
    __slots__ = ("oid", "owner", "cls", "side", "price", "qty", "rem", "ts", "tag")

    def __init__(self, oid: int, owner: str, cls: str, side: int, price: int, qty: int, ts: float,
                 tag: str = "") -> None:
        self.oid = oid
        self.owner = owner      # account id
        self.cls = cls          # participant class: R 散户, Q 量化, I 机构, H 游资, U 本账户
        self.side = side
        self.price = price
        self.qty = qty
        self.rem = qty
        self.ts = ts
        self.tag = tag          # strategy tag (e.g. 'seal', 'lp', 'T')


@dataclass
class Fill:
    price: int
    qty: int
    buy: Order
    sell: Order
    aggressor: int          # BUY / SELL / 0 for auction prints
    ts: float


class LimitOrderBook:
    def __init__(self) -> None:
        self.levels: dict[int, dict[int, deque]] = {BUY: {}, SELL: {}}
        self.totals: dict[int, dict[int, int]] = {BUY: {}, SELL: {}}
        self.px: dict[int, list[int]] = {BUY: [], SELL: []}   # ascending
        self.orders: dict[int, Order] = {}
        self.version = 0          # bumped on every change; lets callers cache book-derived signals

    # -- inspection -------------------------------------------------------
    def best(self, side: int) -> Optional[int]:
        p = self.px[side]
        if not p:
            return None
        return p[-1] if side == BUY else p[0]

    def best_bid(self) -> Optional[int]:
        return self.best(BUY)

    def best_ask(self) -> Optional[int]:
        return self.best(SELL)

    def qty_at(self, side: int, price: int) -> int:
        return self.totals[side].get(price, 0)

    def depth(self, side: int, n: int = 5) -> list[tuple[int, int, int]]:
        """[(price, qty, order_count)] from the touch outwards."""
        prices = self.px[side]
        seq = reversed(prices) if side == BUY else iter(prices)
        out = []
        for p in seq:
            out.append((p, self.totals[side][p], len(self.levels[side][p])))
            if len(out) >= n:
                break
        return out

    def depth_qty(self, side: int, n: int = 5) -> int:
        return sum(q for _, q, _ in self.depth(side, n))

    def owner_qty_at(self, side: int, price: int, owner: str) -> int:
        dq = self.levels[side].get(price)
        if not dq:
            return 0
        return sum(o.rem for o in dq if o.owner == owner)

    def queue_ahead(self, oid: int) -> int:
        o = self.orders.get(oid)
        if o is None:
            return 0
        ahead = 0
        for x in self.levels[o.side].get(o.price, ()):
            if x.oid == oid:
                break
            ahead += x.rem
        return ahead

    def mid(self) -> Optional[float]:
        b, a = self.best_bid(), self.best_ask()
        if b is None or a is None:
            return None
        return (a + b) / 2.0

    # -- mutation -----------------------------------------------------------
    def _insert_level(self, side: int, price: int) -> deque:
        lv = self.levels[side].get(price)
        if lv is None:
            lv = deque()
            self.levels[side][price] = lv
            self.totals[side][price] = 0
            bisect.insort(self.px[side], price)
        return lv

    def _drop_level(self, side: int, price: int) -> None:
        del self.levels[side][price]
        del self.totals[side][price]
        p = self.px[side]
        i = bisect.bisect_left(p, price)
        if i < len(p) and p[i] == price:
            p.pop(i)

    def rest(self, o: Order) -> None:
        self.version += 1
        lv = self._insert_level(o.side, o.price)
        lv.append(o)
        self.totals[o.side][o.price] += o.rem
        self.orders[o.oid] = o

    def cancel(self, oid: int) -> Optional[Order]:
        o = self.orders.pop(oid, None)
        if o is None:
            return None
        self.version += 1
        lv = self.levels[o.side].get(o.price)
        if lv is not None:
            try:
                lv.remove(o)
            except ValueError:
                pass
            self.totals[o.side][o.price] -= o.rem
            if not lv:
                self._drop_level(o.side, o.price)
        return o

    def reduce(self, oid: int, new_rem: int) -> None:
        o = self.orders.get(oid)
        if o is None or new_rem >= o.rem:
            return
        if new_rem <= 0:
            self.cancel(oid)
            return
        self.version += 1
        self.totals[o.side][o.price] -= (o.rem - new_rem)
        o.rem = new_rem

    def expire_all(self) -> list[Order]:
        self.version += 1
        out = list(self.orders.values())
        self.levels = {BUY: {}, SELL: {}}
        self.totals = {BUY: {}, SELL: {}}
        self.px = {BUY: [], SELL: []}
        self.orders = {}
        return out

    # -- continuous matching ---------------------------------------------------
    def available_to(self, side: int, limit: Optional[int], max_levels: Optional[int] = None,
                     exclude_owner: Optional[str] = None) -> int:
        """Opposite-side quantity an incoming order of `side` could take up to `limit`."""
        opp = -side
        prices = self.px[opp]
        seq = iter(prices) if side == BUY else reversed(prices)
        tot = 0
        for i, p in enumerate(seq):
            if max_levels is not None and i >= max_levels:
                break
            if limit is not None and ((side == BUY and p > limit) or (side == SELL and p < limit)):
                break
            tot += self.totals[opp][p]
            if exclude_owner is not None:
                tot -= sum(o.rem for o in self.levels[opp][p] if o.owner == exclude_owner)
        return tot

    def match(self, o: Order, limit: Optional[int], ts: float, max_levels: Optional[int] = None,
              stp_cancels: Optional[list] = None) -> list[Fill]:
        """Match incoming order `o` against the opposite side.

        limit=None means no price constraint (callers always pass a protective
        limit for market orders).  Self-trade prevention cancels the resting
        order of the same owner (reported via stp_cancels).
        """
        fills: list[Fill] = []
        self.version += 1
        opp = -o.side
        levels_used = 0
        while o.rem > 0:
            p = self.best(opp)
            if p is None:
                break
            if limit is not None and ((o.side == BUY and p > limit) or (o.side == SELL and p < limit)):
                break
            if max_levels is not None and levels_used >= max_levels:
                break
            lv = self.levels[opp][p]
            while o.rem > 0 and lv:
                r = lv[0]
                if r.owner == o.owner:
                    lv.popleft()
                    self.totals[opp][p] -= r.rem
                    self.orders.pop(r.oid, None)
                    if stp_cancels is not None:
                        stp_cancels.append(r)
                    continue
                q = min(o.rem, r.rem)
                o.rem -= q
                r.rem -= q
                self.totals[opp][p] -= q
                if o.side == BUY:
                    fills.append(Fill(p, q, o, r, BUY, ts))
                else:
                    fills.append(Fill(p, q, r, o, SELL, ts))
                if r.rem == 0:
                    lv.popleft()
                    self.orders.pop(r.oid, None)
            if not lv:
                self._drop_level(opp, p)
            levels_used += 1
        return fills

    # -- call auction -------------------------------------------------------------
    def auction_equilibrium(self, ref: int, lo: int, hi: int) -> tuple[Optional[int], int, int]:
        """Return (price, matched_volume, demand-supply) by the SSE/SZSE call-auction rule.

        1. maximise executable volume; 2. minimise the unmatched remainder at that
        price; 3. choose the price closest to the reference (previous close).
        O(n log n) with prefix sums over the price levels.
        """
        bids = self.px[BUY]
        asks = self.px[SELL]
        if not bids or not asks or bids[-1] < asks[0]:
            return None, 0, 0
        lo_c, hi_c = max(lo, asks[0]), min(hi, bids[-1])
        cands = sorted({p for p in bids if lo_c <= p <= hi_c} | {p for p in asks if lo_c <= p <= hi_c})
        if not cands:
            return None, 0, 0
        bt = self.totals[BUY]
        at = self.totals[SELL]
        # demand(p) = sum bids >= p ; supply(p) = sum asks <= p
        bid_desc = sorted(bids, reverse=True)
        demand_at = {}
        cum = 0
        j = 0
        for p in reversed(cands):
            while j < len(bid_desc) and bid_desc[j] >= p:
                cum += bt[bid_desc[j]]
                j += 1
            demand_at[p] = cum
        supply_at = {}
        cum = 0
        j = 0
        for p in cands:
            while j < len(asks) and asks[j] <= p:
                cum += at[asks[j]]
                j += 1
            supply_at[p] = cum
        best = None
        best_key = None
        for p in cands:
            d, s_ = demand_at[p], supply_at[p]
            vol = min(d, s_)
            key = (vol, -abs(d - s_), -abs(p - ref))
            if best_key is None or key > best_key:
                best_key = key
                best = (p, vol, d - s_)
        assert best is not None
        return best

    def auction_uncross(self, price: int, ts: float, stp_cancels: Optional[list] = None) -> list[Fill]:
        fills: list[Fill] = []
        self.version += 1
        while True:
            b = self.best(BUY)
            a = self.best(SELL)
            if b is None or a is None or b < price or a > price:
                break
            bl = self.levels[BUY][b]
            al = self.levels[SELL][a]
            bo, ao = bl[0], al[0]
            if bo.owner == ao.owner:
                # Self-trade prevention in call auction: cancel the newer order
                cancel_buy = bo.ts >= ao.ts
                if cancel_buy:
                    bl.popleft()
                    self.totals[BUY][b] -= bo.rem
                    self.orders.pop(bo.oid, None)
                    if not bl:
                        self._drop_level(BUY, b)
                    if stp_cancels is not None:
                        stp_cancels.append(bo)
                else:
                    al.popleft()
                    self.totals[SELL][a] -= ao.rem
                    self.orders.pop(ao.oid, None)
                    if not al:
                        self._drop_level(SELL, a)
                    if stp_cancels is not None:
                        stp_cancels.append(ao)
                continue
            q = min(bo.rem, ao.rem)
            bo.rem -= q
            ao.rem -= q
            self.totals[BUY][b] -= q
            self.totals[SELL][a] -= q
            fills.append(Fill(price, q, bo, ao, 0, ts))
            if bo.rem == 0:
                bl.popleft()
                self.orders.pop(bo.oid, None)
                if not bl:
                    self._drop_level(BUY, b)
            if ao.rem == 0:
                al.popleft()
                self.orders.pop(ao.oid, None)
                if not al:
                    self._drop_level(SELL, a)
        return fills

    def owner_orders(self, owner: str) -> Iterable[Order]:
        return [o for o in self.orders.values() if o.owner == owner]
