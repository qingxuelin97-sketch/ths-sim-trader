"""Simulated market participants (counterparties).

Every class trades from finite cash and finite, T+1-locked holdings, pays fees
and is subject to the same regulator as the user.  Behaviour is grounded in
the evidence collected in `evidence.py`:

* RetailPopulation 散户 — see retail.py: typed accounts (超短/追涨/低吸/做T/长持)
  with personal costs, stop-loss and take-profit levels.  Strict T+1.
* QuantMM 量化做市 — quotes ladders around the micro-price/latent centre with a
  finite 底仓 (base inventory) and finite cash; pulls quotes after adverse
  sweeps; returns to base inventory before the close (底仓日内回转).
* QuantAlpha 量化短线 — trades queue imbalance and short-term dislocations,
  small sizes, inventory-limited.
* Institution 机构 — daily parent orders (metaorders) executed over hours with
  participation limits; partially informed (trade toward fundamental value).
* HotMoney 游资 — concentrated capital in hot names: ignition bursts, limit-up
  chasing and sealing, next-day exits.  Capital is finite, so seals can break;
  regulatory warnings make them back off.
"""
from __future__ import annotations

import heapq
import itertools
import math
import random
from array import array
from typing import TYPE_CHECKING, Optional

from . import evidence as ev
from . import rules as R
from .accounts import Account
from .book import BUY, SELL, Order
from .rules import Fees

if TYPE_CHECKING:
    from .market import StockMarket


def poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    L = math.exp(-lam)
    k, p = 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def lot_of(board: str) -> int:
    if board == "US":
        return 1
    return 200 if board == "STAR" else 100


def round_lots(board: str, shares: float) -> int:
    if board == "US":
        return max(0, int(shares))
    lot = lot_of(board)
    if board in ("STAR", "BSE"):
        q = int(shares)
        return q if q >= lot else 0
    return int(shares // 100) * 100


def clip_price(m: "StockMarket", side: int, price: float) -> int:
    """Clip a desired price into [跌停, 涨停] and the price cage."""
    p = int(round(price))
    p = max(m.dn, min(m.up, p))
    if m.phase == "CONTINUOUS":
        lo, hi = R.price_cage(side, m.spec.board, m.book.best_bid(), m.book.best_ask(), m.last, m.prev_close)
        p = max(lo, min(hi, p))
    return max(1, p)


AGENT_FEES = Fees(commission_rate=0.00012, commission_min=0.0)
RETAIL_FEES = Fees(commission_rate=0.00025, commission_min=5.0)


class Agent:
    cls = "X"
    fees = AGENT_FEES

    def __init__(self, aid: str, cash: float, rng: random.Random) -> None:
        self.aid = aid
        self.acct = Account(aid, self.cls, cash)
        self.rng = rng
        self.live: dict[int, Order] = {}
        self.caution = 1.0          # <1 after regulatory warnings
        self.restricted = False

    # -- account interface used by the market --------------------------------
    def sellable(self, owner: str, sym: str) -> int:
        return self.acct.h(sym).sellable

    def reserve_buy(self, owner: str, amount: float) -> bool:
        return self.acct.reserve_buy(amount)

    def release_buy(self, owner: str, amount: float) -> None:
        self.acct.release_buy(amount)

    def reserve_sell(self, owner: str, sym: str, qty: int) -> bool:
        return self.acct.reserve_sell(sym, qty)

    def release_sell(self, owner: str, sym: str, qty: int) -> None:
        self.acct.release_sell(sym, qty)

    def settle_buy(self, owner: str, sym: str, qty: int, px: float, fee: float, reserved: float) -> None:
        self.acct.settle_buy(sym, qty, px, fee, reserved)

    def settle_sell(self, owner: str, sym: str, qty: int, px: float, fee: float) -> None:
        self.acct.settle_sell(sym, qty, px, fee)

    # -- notifications ------------------------------------------------------------
    def on_accept(self, o: Order) -> None:
        self.live[o.oid] = o

    def on_cage_release(self, o: Order) -> None:
        pass

    def on_done(self, o: Order, reason: str) -> None:
        self.live.pop(o.oid, None)

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        pass

    def on_phase(self, m: "StockMarket", old: str, new: str) -> None:
        pass

    def on_news(self, m: "StockMarket", jump: float) -> None:
        pass

    def on_day_start(self, m: "StockMarket") -> None:
        pass

    def on_day_end(self, m: "StockMarket") -> None:
        self.acct.roll_day()
        self.live.clear()

    def on_measure(self, level: int, kind: str) -> None:
        """Regulatory measure received (0 口头警示 … 3 限制交易)."""
        self.caution = min(self.caution, [0.7, 0.45, 0.3, 0.0][min(level, 3)])
        if level >= 3:
            self.restricted = True

    def step(self, m: "StockMarket", dt: float) -> None:
        pass

    # -- helpers -------------------------------------------------------------------
    def limit(self, m: "StockMarket", side: int, price: int, qty: int, tag: str = "") -> Optional[Order]:
        if qty <= 0 or self.restricted:
            return None
        r = m.submit(self, self.aid, self.cls, side, "LIMIT", price, qty, tag)
        return r.get("order") if r.get("ok") else None

    def cancel_tag(self, m: "StockMarket", tag: Optional[str] = None) -> None:
        for oid, o in list(self.live.items()):
            if tag is None or o.tag == tag:
                m.cancel(oid)

    def live_qty(self, side: int, tag: Optional[str] = None) -> int:
        return sum(o.rem for o in self.live.values() if o.side == side and (tag is None or o.tag == tag))


# =============================================================================
# 量化做市（底仓 T+0）
# =============================================================================

class QuantMM(Agent):
    cls = "Q"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, base_inv: int, cash: float,
                 touch_q: int, h0_c: float) -> None:
        super().__init__(aid, cash, rng)
        self.acct.h(m.sym).old = base_inv
        self.acct.h(m.sym).cost = base_inv * m.prev_close / 100.0
        self.base_inv = base_inv
        self.touch_q = touch_q
        self.h0 = h0_c
        self.levels = 5
        self.next_refresh = 0.0
        self.cool_until = {BUY: 0.0, SELL: 0.0}
        self.quoted_centre: Optional[float] = None

    def _inv(self, m: "StockMarket") -> int:
        h = self.acct.h(m.sym)
        return h.old + h.new

    def on_day_start(self, m: "StockMarket") -> None:
        # sim time restarts at 09:15 every day
        self.next_refresh = 0.0
        self.cool_until = {BUY: 0.0, SELL: 0.0}
        self.quoted_centre = None
        self._auction_done = False
        self._close_done = False

    def _auction_ladder(self, m: "StockMarket") -> None:
        """Opening call auction (last minutes before 09:25): two-sided depth around fair value.

        Quant and institutional orders near the consensus are what keep real opening gaps
        small (|gap| ≈ 0.2–1.5% of price, see data/real_targets.json)."""
        c = m.auction_anchor_c()
        step = max(1.0, 0.6 * self.h0)
        h = self.acct.h(m.sym)
        for j in range(1, 4):
            q = max(lot_of(m.spec.board), round_lots(m.spec.board, self.touch_q * (0.6 + 0.2 * j)))
            bp = max(m.dn, min(m.up, int(math.floor(c - j * step))))
            ap = max(m.dn, min(m.up, int(math.ceil(c + j * step))))
            if self.acct.free_cash > q * bp / 100.0 * 1.01:
                self.limit(m, BUY, bp, q, "auc")
            if h.sellable >= q:
                self.limit(m, SELL, ap, q, "auc")

    def _close_unwind(self, m: "StockMarket") -> None:
        """Closing call auction: return inventory to the base position (底仓日内回转)."""
        inv = self._inv(m)
        dev = inv - self.base_inv
        ref = m.auction_indicative[0] or m.last_or_prev()
        lot = lot_of(m.spec.board)
        if dev >= lot:
            q = min(round_lots(m.spec.board, dev), self.acct.h(m.sym).sellable)
            if q > 0:
                self.limit(m, SELL, max(m.dn, ref - 2), q, "moc")
        elif dev <= -lot:
            q = round_lots(m.spec.board, -dev)
            if q > 0 and self.acct.free_cash > q * ref / 100.0 * 1.01:
                self.limit(m, BUY, min(m.up, ref + 2), q, "moc")

    def on_phase(self, m: "StockMarket", old: str, new: str) -> None:
        if new == "CLOSE_AUCTION":
            pass

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        # adverse selection: our best quote swept → back off that side briefly
        if o.rem == 0 and o.tag == "lp" and self.rng.random() < 0.3:
            self.cool_until[o.side] = m.t + self.rng.uniform(1.0, 3.0)

    def step(self, m: "StockMarket", dt: float) -> None:
        if self.restricted:
            return
        if m.phase == "OPEN_AUCTION_NC" and not self._auction_done and m.t >= R.T_0925 - 150:
            self._auction_done = True
            self._auction_ladder(m)
            return
        if m.phase == "CLOSE_AUCTION" and not self._close_done:
            self._close_done = True
            self.cancel_tag(m)
            self._close_unwind(m)
            return
        if m.phase != "CONTINUOUS":
            return
        c = m.mm_centre_c()
        moved = self.quoted_centre is None or abs(c - self.quoted_centre) >= max(1.0, 0.35 * self.h0)
        if not moved and m.t < self.next_refresh:
            return
        self.next_refresh = m.t + self.rng.uniform(3.0, 6.0)
        self._requote(m, c)

    def _ladder(self, m: "StockMarket", c: float) -> dict[tuple[int, int], int]:
        rng = self.rng
        inv = self._inv(m)
        dev = (inv - self.base_inv) / max(1, self.base_inv)
        late = m.t > R.T_1457 - 600
        unit = max(1.0, self.h0)
        c_eff = c - max(-2.0, min(3.0, dev)) * unit * (3.0 if late else 2.0)
        bid_best, ask_best = m.book.best_bid(), m.book.best_ask()
        step = max(1.0, 0.6 * self.h0)
        h = self.acct.h(m.sym)
        sell_cap = h.old - h.frozen + sum(o.rem for o in self.live.values() if o.side == SELL)
        # inventory limits: stop accumulating beyond 2× base / below 0
        want_buy = max(0.15, 1.0 - 0.5 * max(0.0, dev)) + (2.0 * max(0.0, -dev) if late else 0.0)
        want_sell = max(0.15, 1.0 + 0.5 * min(0.0, dev)) + (2.0 * max(0.0, dev) if late else 0.0)
        if self.acct.free_cash < 0.1 * self.base_inv * m.mid_c() / 100.0:
            want_buy *= 0.3
        out: dict[tuple[int, int], int] = {}
        tot = {BUY: [0, 0.0], SELL: [0, 0.0]}
        # 合规风控：单边最优5档内剩余申报低于“巨大”标准的 60%
        cap_q = 0.6 * ev.HUGE_QTY * self.caution
        cap_a = 0.6 * ev.HUGE_AMT * self.caution
        for k in range(self.levels):
            q = int(self.touch_q * (1.0 + 0.7 * k) * rng.uniform(0.7, 1.3) * self.caution)
            if m.t >= self.cool_until[BUY]:
                pb = int(math.floor(c_eff - self.h0 - k * step))
                if ask_best is not None:
                    pb = min(pb, ask_best - 1)
                pb = max(m.dn, min(m.up, pb))
                qb = round_lots(m.spec.board, q * want_buy)
                if qb > 0 and tot[BUY][0] + qb <= cap_q and tot[BUY][1] + qb * pb / 100.0 <= cap_a:
                    out[(BUY, pb)] = out.get((BUY, pb), 0) + qb
                    tot[BUY][0] += qb
                    tot[BUY][1] += qb * pb / 100.0
            if m.t >= self.cool_until[SELL] and sell_cap > 0:
                pa = int(math.ceil(c_eff + self.h0 + k * step))
                if bid_best is not None:
                    pa = max(pa, bid_best + 1)
                pa = max(m.dn, min(m.up, pa))
                qa = min(sell_cap, round_lots(m.spec.board, q * want_sell))
                if qa > 0 and tot[SELL][0] + qa <= cap_q and tot[SELL][1] + qa * pa / 100.0 <= cap_a:
                    out[(SELL, pa)] = out.get((SELL, pa), 0) + qa
                    sell_cap -= qa
                    tot[SELL][0] += qa
                    tot[SELL][1] += qa * pa / 100.0
        return out

    def _unwind(self, m: "StockMarket") -> None:
        """Inventory far from base: work it back with small marketable clips."""
        h = self.acct.h(m.sym)
        dev = (h.old + h.new - self.base_inv) / max(1, self.base_inv)
        bid, ask = m.book.best_bid(), m.book.best_ask()
        clip = round_lots(m.spec.board, self.touch_q * 0.5)
        if dev > 1.5 and bid is not None and h.sellable > 0:
            q = min(clip, h.sellable)
            if q > 0:
                self.limit(m, SELL, clip_price(m, SELL, bid), q, "unwind")
        elif dev < -0.7 and ask is not None:
            q = min(clip, round_lots(m.spec.board, self.acct.free_cash * 0.5 / max(0.01, ask / 100.0)))
            if q > 0:
                self.limit(m, BUY, clip_price(m, BUY, ask), q, "unwind")
        self.cancel_tag(m, "unwind")

    def _requote(self, m: "StockMarket", c: float) -> None:
        self.quoted_centre = c
        self._unwind(m)
        want = self._ladder(m, c)
        # keep resting orders that still match the desired ladder (queue priority is valuable)
        for oid, o in list(self.live.items()):
            if o.tag != "lp":
                continue
            key = (o.side, o.price)
            q = want.get(key)
            if q is not None and 0.5 * q <= o.rem <= 1.5 * q:
                del want[key]
            else:
                m.cancel(oid)
        for (side, px), q in want.items():
            self.limit(m, side, px, q, "lp")


# =============================================================================
# 量化短线（盘口失衡 / 偏离回归）
# =============================================================================

class QuantAlpha(Agent):
    cls = "Q"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, base_inv: int, cash: float,
                 clip_q: int, rate: float) -> None:
        super().__init__(aid, cash, rng)
        self.acct.h(m.sym).old = base_inv
        self.acct.h(m.sym).cost = base_inv * m.prev_close / 100.0
        self.base_inv = base_inv
        self.clip_q = clip_q
        self.rate = rate

    def step(self, m: "StockMarket", dt: float) -> None:
        if m.phase != "CONTINUOUS" or self.restricted:
            return
        rng = self.rng
        _, reg_p = m.session_regime()
        eff_rate = self.rate * (0.6 + 0.4 * reg_p["watch"])
        if rng.random() > min(1.0, eff_rate * dt):
            return
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if bid is None or ask is None:
            return
        h = self.acct.h(m.sym)
        inv = h.old + h.new
        dev = (inv - self.base_inv) / max(1, self.base_inv)
        late = m.t > R.T_1457 - 900
        # Anti-spoofing: use credibility-weighted book imbalance blended with real aggressive trade flow
        i1 = m.imbalance(1, credible=True)
        i5 = m.imbalance(5, credible=True)
        tfi = m.trade_flow_imbalance(60.0)
        sig = 0.50 * i1 + 0.20 * i5 + 0.30 * tfi
        sp_buy = m.spoof_pressure(BUY)
        sp_sell = m.spoof_pressure(SELL)
        trig = ev.QUANT_IMBALANCE_TRIGGER
        cen = m.centre_c()
        mid = (bid + ask) / 2.0
        sig5 = m.sigma * math.sqrt(300.0 / 14400.0)
        disl = (mid - cen) / cen / max(1e-6, sig5)
        side = 0
        passive = False
        # Anti-spoofing fade: lone unconfirmed giant bid wall -> ignore buy chase or lightly fade into it
        if sp_buy > 0.65 and tfi <= 0.15:
            if rng.random() < 0.18 * sp_buy:
                side = SELL
        elif sp_sell > 0.65 and tfi >= -0.15:
            if rng.random() < 0.18 * sp_sell:
                side = BUY
        elif sig > trig and tfi >= -0.05 and rng.random() < (sig - trig) / (1 - trig) * 1.35:
            side = BUY                      # credible queue imbalance + trade confirmation [GB-2016]
        elif sig < -trig and tfi <= 0.05 and rng.random() < (-sig - trig) / (1 - trig) * 1.35:
            side = SELL
        elif abs(disl) > 0.8 and rng.random() < min(0.9, 0.3 * abs(disl)):
            # mean reversion toward the latent centre
            side = SELL if disl > 0 else BUY
            passive = ask - bid > 1
        if late:
            if dev > 0.05:
                side, passive = SELL, False
            elif dev < -0.05:
                side, passive = BUY, False
            elif side != 0 and rng.random() < 0.7:
                side = 0
        if side == 0:
            return
        self.cancel_tag(m, "qr")
        if side == BUY:
            if dev > 0.6 and not late:
                return
            if passive:
                px = min(ask - 1, max(bid + 1, int(math.floor(cen)))) if ask - bid > 1 else bid
                q = round_lots(m.spec.board, self.clip_q * (1 + int(abs(disl))) * self.caution)
                q = min(q, round_lots(m.spec.board, self.acct.free_cash * 0.3 / max(0.01, px / 100.0)))
                if q > 0:
                    self.limit(m, BUY, clip_price(m, BUY, px), q, "qr")
                return
            q = min(m.book.qty_at(SELL, ask), self.clip_q)
            q = round_lots(m.spec.board, q * self.caution)
            if q > 0:
                self.limit(m, BUY, clip_price(m, BUY, ask), q, "qa")
        else:
            sellable = h.old - h.frozen
            if sellable <= 0 or (dev < -0.6 and not late):
                return
            if passive:
                px = max(bid + 1, min(ask - 1, int(math.ceil(cen)))) if ask - bid > 1 else ask
                q = min(sellable, round_lots(m.spec.board, self.clip_q * (1 + int(abs(disl))) * self.caution))
                if q > 0:
                    self.limit(m, SELL, clip_price(m, SELL, px), q, "qr")
                return
            q = min(m.book.qty_at(BUY, bid), self.clip_q, sellable)
            q = round_lots(m.spec.board, q * self.caution) if q >= lot_of(m.spec.board) else 0
            if q > 0:
                self.limit(m, SELL, clip_price(m, SELL, bid), q, "qa")
        # unfilled aggressive leftovers are cancelled immediately (IOC behaviour, high cancel ratio)
        self.cancel_tag(m, "qa")


# =============================================================================
# 机构（母单拆分执行）
# =============================================================================

class Institution(Agent):
    cls = "I"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, holding: int, cash: float) -> None:
        super().__init__(aid, cash, rng)
        self.acct.h(m.sym).old = holding
        self.acct.h(m.sym).cost = holding * m.prev_close / 100.0
        self.parent: Optional[dict] = None
        self.next_child = 0.0

    def assign_parent(self, m: "StockMarket", side: int, qty: int, start: float, duration: float,
                      urgency: float = 0.4, reason: str = "调仓") -> None:
        # symmetric size cap: a parent never exceeds 60% of the smaller of stock and cash,
        # so buy and sell programmes have the same size distribution (no built-in sell bias)
        px = m.last_or_prev() / 100.0
        h = self.acct.h(m.sym)
        cap = int(0.6 * min(h.total, self.acct.free_cash / px))
        qty = min(qty, cap)
        if side == SELL:
            qty = min(qty, h.sellable)
        else:
            qty = min(qty, int(self.acct.free_cash / px * 0.95))
        qty = round_lots(m.spec.board, qty)
        if qty <= 0:
            return
        self.parent = {"side": side, "qty": qty, "done": 0, "start": start, "end": start + duration,
                       "urgency": urgency, "reason": reason}
        self.next_child = start

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        if self.parent is not None and o.side == self.parent["side"]:
            self.parent["done"] += qty

    def on_news(self, m: "StockMarket", jump: float) -> None:
        if abs(jump) < 0.6 * m.sigma or m.phase != "CONTINUOUS" or self.rng.random() > 0.6:
            return
        side = BUY if jump > 0 else SELL
        q = int(m.V * self.rng.uniform(0.004, 0.015) * min(4.0, abs(jump) / m.sigma))
        self.cancel_tag(m, None)
        self.assign_parent(m, side, q, m.t, self.rng.uniform(900, 2700), urgency=0.75, reason="消息")

    def on_day_end(self, m: "StockMarket") -> None:
        super().on_day_end(m)
        self.parent = None

    def on_day_start(self, m: "StockMarket") -> None:
        self.next_child = 0.0

    def _value_liquidity(self, m: "StockMarket") -> None:
        """No parent order: provide value liquidity when price strays from fundamentals.

        The further the price is from value, the more is offered (V-shaped latent
        liquidity, [DONIER-2015]); each child stays below the "较大" threshold.
        """
        rng = self.rng
        self.next_child = m.t + rng.uniform(30.0, 120.0)
        self.cancel_tag(m, "value")
        lm = math.log(max(1.0, m.mid_c()) / 100.0)
        gap = (m.fv - lm) / max(1e-6, m.sigma)
        if abs(gap) < 0.8 or rng.random() > min(0.9, 0.3 + 0.15 * abs(gap)):
            return
        side = BUY if gap > 0 else SELL
        px_est = max(0.01, m.mid_c() / 100.0)
        cap = min(int(0.9 * ev.LARGE_QTY), int(0.9 * ev.LARGE_AMT / px_est))
        style_w = {"large": 1.0, "mid": 0.6, "small": 0.25}[m.spec.style]
        total = int(m.V * rng.uniform(0.001, 0.003) * min(6.0, abs(gap)) ** 1.5 * style_w)
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if side == BUY:
            total = min(total, int(self.acct.free_cash / px_est * 0.5))
        else:
            total = min(total, self.acct.h(m.sym).sellable)
        passive = abs(gap) < 2.5
        if passive:
            # 合规：被动挂单合计低于“巨大”标准的 60%（避免被认定为虚假申报）
            total = min(total, int(0.6 * ev.HUGE_QTY), int(0.6 * ev.HUGE_AMT / px_est))
            px = (bid if bid is not None else int(m.mid_c())) if side == BUY else \
                 (ask if ask is not None else int(m.mid_c()) + 1)
            q = round_lots(m.spec.board, total)
            if q > 0:
                self.limit(m, side, clip_price(m, side, px), q, "value")
            return
        # strongly mispriced: take liquidity in IOC slices at the *current* opposite best
        n = 0
        while total > 0 and n < 5:
            q = round_lots(m.spec.board, min(total, cap))
            opp = m.book.best(-side)
            if q <= 0 or opp is None:
                break
            self.limit(m, side, clip_price(m, side, opp), q, "value")
            self.cancel_tag(m, "value")
            total -= q
            n += 1

    def step(self, m: "StockMarket", dt: float) -> None:
        p = self.parent
        if m.phase != "CONTINUOUS" or self.restricted or m.t < self.next_child:
            return
        if p is None:
            self._value_liquidity(m)
            return
        rng = self.rng
        self.next_child = m.t + rng.uniform(15.0, 60.0)
        rem = p["qty"] - p["done"]
        if rem <= 0 or m.t > p["end"] + 1800:
            self.cancel_tag(m, None)
            self.parent = None
            return
        frac_time = min(1.0, (m.t - p["start"]) / max(1.0, p["end"] - p["start"]))
        behind = frac_time - p["done"] / p["qty"]
        self.cancel_tag(m, None)
        # participation-capped child
        recent = max(m.volume_over(120.0), int(m.V / 240.0))
        child = min(rem, int(recent * rng.uniform(0.10, 0.25)))
        child = max(child, min(rem, lot_of(m.spec.board)))
        # 算法交易合规：单笔子单低于“较大”标准，避免触发异常交易监控
        px_est = max(0.01, m.mid_c() / 100.0)
        child = min(child, int(0.9 * ev.LARGE_QTY), int(0.9 * ev.LARGE_AMT / px_est))
        child = round_lots(m.spec.board, child * self.caution) or (rem if rem < lot_of(m.spec.board) else 0)
        if child <= 0:
            return
        aggressive = rng.random() < p["urgency"] + max(0.0, behind) * 1.5
        side = p["side"]
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if side == BUY:
            if aggressive and ask is not None:
                px = ask
            else:
                px = bid if bid is not None else int(m.mid_c())
        else:
            if self.acct.h(m.sym).sellable <= 0:
                self.parent = None
                return
            child = min(child, self.acct.h(m.sym).sellable)
            if aggressive and bid is not None:
                px = bid
            else:
                px = ask if ask is not None else int(m.mid_c()) + 1
        self.limit(m, side, clip_price(m, side, px), child, "child")


# =============================================================================
# 游资
# =============================================================================

class HotMoney(Agent):
    cls = "H"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, cash: float) -> None:
        super().__init__(aid, cash, rng)
        if m.spec.hot and rng.random() < 0.5:
            # 昨日已建仓（隔日卖出）
            P = m.prev_close / 100.0
            q = round_lots(m.spec.board, cash * rng.uniform(0.05, 0.15) / P)
            self.acct.h(m.sym).old = q
            self.acct.h(m.sym).cost = q * P * rng.uniform(0.92, 1.03)
        self.state = "IDLE"
        self.state_until = 0.0
        self.ignite_target = 0
        self.seal_since: Optional[float] = None
        self.exit_plan = False
        self.burst_budget = 0.0
        self._auc_exit_done = False

    def on_day_start(self, m: "StockMarket") -> None:
        self.state = "IDLE"
        self.state_until = 0.0
        self.seal_since = None
        self.exit_plan = self.acct.h(m.sym).old > 0
        self.burst_budget = 0.0
        self._auc_exit_done = False

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        if o.tag == "ignite" and o.side == BUY:
            self.burst_budget = max(0.0, self.burst_budget - qty * price / 100.0)

    def _active(self, m: "StockMarket") -> bool:
        """在场才操作：当日进场（engine._plan_day），或盘中突发异动时临时杀入。"""
        if self.restricted:
            return False
        if getattr(m, "hot_today", m.spec.hot):
            return True
        return getattr(m, "hot_late_entry", False) and m.attention > 3.0 and abs(m.day_return()) > 0.06

    def step(self, m: "StockMarket", dt: float) -> None:
        rng = self.rng
        h = self.acct.h(m.sym)
        if m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
            # 隔日：若昨日买入，竞价阶段先挂出部分（仅挂一次，避免反复挂单）
            if self.exit_plan and not self._auc_exit_done and h.sellable > 0 and m.t > R.T_0920 and rng.random() < 0.05 * dt:
                self._auc_exit_done = True
                px = clip_price(m, SELL, m.auction_anchor_c() * (1 - 0.004))
                self.limit(m, SELL, px, round_lots(m.spec.board, h.sellable * 0.3) or h.sellable, "exit")
            return
        if m.phase != "CONTINUOUS" or self.restricted:
            return
        # next-day exit (隔日超短): sell into strength, or bail out if weak
        if self.exit_plan and h.sellable > 0:
            if m.sealed_up() and m.seal_strength() > 1.5:
                pass                                # 连板，继续持有
            elif rng.random() < 0.08 * dt:
                bid = m.book.best_bid()
                if bid is not None:
                    q = round_lots(m.spec.board, h.sellable * rng.uniform(0.2, 0.5)) or h.sellable
                    weak = m.day_return() < 0.0
                    px = bid if weak else (m.book.best_ask() or bid)
                    self.limit(m, SELL, clip_price(m, SELL, px), q, "exit")
        if not self._active(m):
            return
        _, reg_p = m.session_regime()
        hot_session_mult = reg_p["hot"]
        # 5-level stock surveillance (小黑屋/重点监控) chills relay hot money
        tier = m.eng.regulator.stock_tier_level(m.sym)
        tier_mult = 1.0 if tier <= 1 else (0.35 if tier == 2 else 0.15)
        prox = m.limit_proximity()
        r3 = m.ret_over(180.0)
        free = self.acct.free_cash
        price = m.mid_c() / 100.0
        sig3 = m.sigma * math.sqrt(180.0 / 14400.0)
        r30 = m.ret_over(1800.0)
        if self.state == "IDLE":
            rate = 0.0015 * dt * max(1.0, m.attention) * self.caution * hot_session_mult * tier_mult
            # ignition (拉升)：集中在早盘/尾盘窗口，午盘冷清期极少强行点火
            if -0.3 < prox < 0.8 and r3 > 0.3 * sig3 and rng.random() < rate:
                self.state = "IGNITE"
                self.state_until = m.t + rng.uniform(60, 180)
                self.burst_budget = min(free * 0.2, m.amount_over(180.0) * rng.uniform(0.2, 0.5) + 1e6)
            # 打板：逼近涨停、动量强
            elif prox > 0.86 and r3 > 0 and rng.random() < 0.03 * dt * self.caution * hot_session_mult * tier_mult:
                self.state = "CHASE"
            # 低吸：热门股盘中急跌
            elif r30 < -2.0 * m.sigma * math.sqrt(1800.0 / 14400.0) and rng.random() < rate:
                bid = m.book.best_bid()
                if bid is not None:
                    q = round_lots(m.spec.board, free * rng.uniform(0.05, 0.15) / price)
                    if q > 0:
                        self.limit(m, BUY, clip_price(m, BUY, bid), q, "dip")
        if self.state == "IGNITE":
            if m.t > self.state_until or self.burst_budget <= 0:
                self.state = "IDLE"
                return
            if rng.random() < 0.25 * dt * 4:
                ask = m.book.best_ask()
                if ask is None:
                    return
                amt = min(self.burst_budget, free) * rng.uniform(0.15, 0.35)
                q = round_lots(m.spec.board, amt / price)
                if q > 0:
                    px = clip_price(m, BUY, ask + rng.randrange(0, 4))
                    self.limit(m, BUY, px, q, "ignite")
                    self.cancel_tag(m, "ignite")
        elif self.state == "CHASE":
            q = round_lots(m.spec.board, free * rng.uniform(0.3, 0.6) / (m.up / 100.0))
            if q > 0:
                self.limit(m, BUY, m.up, q, "seal")
                self.seal_since = m.t
            self.state = "SEAL"
        elif self.state == "SEAL":
            my_seal = self.live_qty(BUY, "seal")
            if my_seal <= 0:
                self.state = "IDLE"
                return
            if m.sealed_up() and m.seal_weakening() and rng.random() < 0.06 * dt * 4:
                self.cancel_tag(m, "seal")           # 撤单跑路 → 炸板风险
                self.state = "IDLE"
                return
            # regulatory awareness: 维持涨跌停 standard (巨大 & ≥30% & ≥10 min)
            if self.caution < 1.0 and self.seal_since is not None and m.t - self.seal_since > 300:
                limit_q = m.book.qty_at(BUY, m.up)
                if my_seal * m.up / 100.0 >= ev.HUGE_AMT * 0.9 or my_seal >= limit_q * ev.HIGH_SHARE:
                    self.cancel_tag(m, "seal")
                    self.state = "IDLE"


# =============================================================================
# 本账户（用户）
# =============================================================================

class UserAgent(Agent):
    """All of the person's role accounts in one stock (owner id → that role's Account).

    Orders carry the role's own account id (U.MF / U.PF / …), so a fill settles
    into the account that placed it; the market treats them as separate accounts
    (no self-trade prevention between them), the regulator as 关联账户.
    """
    cls = "U"
    fees = Fees()

    def __init__(self, accounts, on_event) -> None:
        super().__init__("U", 0.0, random.Random(0))
        if isinstance(accounts, Account):
            one = accounts
            self._resolve = lambda owner: one
            self.acct = one
        else:
            self._resolve = accounts
        self.on_event = on_event

    # -- account interface: route by order owner ------------------------------------
    def sellable(self, owner: str, sym: str) -> int:
        return self._resolve(owner).h(sym).sellable

    def reserve_buy(self, owner: str, amount: float) -> bool:
        return self._resolve(owner).reserve_buy(amount)

    def release_buy(self, owner: str, amount: float) -> None:
        self._resolve(owner).release_buy(amount)

    def reserve_sell(self, owner: str, sym: str, qty: int) -> bool:
        return self._resolve(owner).reserve_sell(sym, qty)

    def release_sell(self, owner: str, sym: str, qty: int) -> None:
        self._resolve(owner).release_sell(sym, qty)

    def settle_buy(self, owner: str, sym: str, qty: int, px: float, fee: float, reserved: float) -> None:
        self._resolve(owner).settle_buy(sym, qty, px, fee, reserved)

    def settle_sell(self, owner: str, sym: str, qty: int, px: float, fee: float) -> None:
        self._resolve(owner).settle_sell(sym, qty, px, fee)

    def on_accept(self, o: Order) -> None:
        self.live[o.oid] = o
        self.on_event("accept", o, 0, 0)

    def on_cage_release(self, o: Order) -> None:
        self.on_event("cage_released", o, 0, 0)

    def on_done(self, o: Order, reason: str) -> None:
        self.live.pop(o.oid, None)
        self.on_event(reason, o, 0, 0)

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        self.on_event("fill", o, qty, price)

    def on_day_end(self, m: "StockMarket") -> None:
        # accounts are rolled (T+1) once per day by the engine, not per stock
        self.live = {k: v for k, v in self.live.items() if v.oid in m.book.orders}

    def on_measure(self, level: int, kind: str) -> None:
        pass                                   # measures against the person are enforced in pre_trade


def __getattr__(name: str):
    """Backward-compatible export: the retail population lives in retail.py."""
    if name == "RetailPopulation":
        from .retail import RetailPopulation
        return RetailPopulation
    raise AttributeError(name)
