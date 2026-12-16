"""Simulated market participants (counterparties).

Every class trades from finite cash and finite, T+1-locked holdings, pays fees
and is subject to the same regulator as the user.  Behaviour is grounded in
the evidence collected in `evidence.py`:

* RetailPopulation 散户 — tens of thousands of small accounts.  Strict T+1:
  only shares bought before today can be sold.  Low baseline activity; volume
  rises only when they herd (追涨杀跌 / attention / magnet near limits) or do T
  against an existing base position (高抛低吸).  Disposition effect on sells.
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
    return 200 if board == "STAR" else 100


def round_lots(board: str, shares: float) -> int:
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
# 散户
# =============================================================================

class RetailPopulation(Agent):
    """Tens of thousands of retail accounts held in compact arrays.

    Each account is a real, separate owner (id 'R<i>') for matching, T+1 and
    regulation.  `g` (granularity) > 1 lets one simulated account stand for a
    small cohort in very high-turnover stocks, keeping the event rate bounded.
    """
    cls = "R"
    fees = RETAIL_FEES

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, n: int, g: float,
                 daily_amount_target: float) -> None:
        super().__init__(aid, 0.0, rng)
        self.n = n
        self.g = g
        P = m.prev_close / 100.0
        self.cash = array("d", [0.0]) * n
        self.fcash = array("d", [0.0]) * n
        self.old = array("q", [0]) * n
        self.new = array("q", [0]) * n
        self.frz = array("q", [0]) * n
        self.cost = array("d", [0.0]) * n
        self.tstate = array("b", [0]) * n      # 0 none, 1 卖出待接回, 2 买入待卖出
        self.tref = array("d", [0.0]) * n
        board = m.spec.board
        lot = lot_of(board)
        for i in range(n):
            self.cash[i] = rng.lognormvariate(math.log(60_000.0 * g), 1.0)
            if rng.random() < 0.72:
                val = rng.lognormvariate(math.log(50_000.0 * g), 1.0)
                sh = max(lot, round_lots(board, val / P))
                self.old[i] = sh
                self.cost[i] = P * math.exp(rng.gauss(0.02, 0.14))
        self.mean_amt = 34_000.0 * g
        t_cont = R.T_1457 - R.T_0930
        # decisions per second at activity multiplier 1 (see evidence.TURNOVER_SHARE_TARGET)
        # decisions/s at activity 1; most retail orders rest passively, ~half end up filled
        self.base_rate = 2.0 * daily_amount_target / (0.75 * self.mean_amt * t_cont)
        self.expiry: list[tuple[float, int]] = []
        self.open_T: list[int] = []
        self._owner_ix: dict[str, int] = {}
        self.ref_price: float = P
        self.activity_log = {"base": 0, "herd": 0, "T": 0, "magnet": 0}

    def ix(self, owner: str) -> int:
        i = self._owner_ix.get(owner)
        if i is None:
            i = int(owner[1:])
            self._owner_ix[owner] = i
        return i

    # account interface ---------------------------------------------------------
    def sellable(self, owner: str, sym: str) -> int:
        i = self.ix(owner)
        return self.old[i] - self.frz[i]

    def reserve_buy(self, owner: str, amount: float) -> bool:
        i = self.ix(owner)
        if amount > self.cash[i] - self.fcash[i] + 1e-6:
            return False
        self.fcash[i] += amount
        return True

    def release_buy(self, owner: str, amount: float) -> None:
        i = self.ix(owner)
        self.fcash[i] = max(0.0, self.fcash[i] - amount)

    def reserve_sell(self, owner: str, sym: str, qty: int) -> bool:
        i = self.ix(owner)
        if qty > self.old[i] - self.frz[i]:
            return False
        self.frz[i] += qty
        return True

    def release_sell(self, owner: str, sym: str, qty: int) -> None:
        i = self.ix(owner)
        self.frz[i] = max(0, self.frz[i] - qty)

    def settle_buy(self, owner: str, sym: str, qty: int, px: float, fee: float, reserved: float) -> None:
        i = self.ix(owner)
        self.fcash[i] = max(0.0, self.fcash[i] - reserved)
        self.cash[i] -= qty * px + fee
        tot = self.old[i] + self.new[i]
        self.cost[i] = (self.cost[i] * tot + qty * px + fee) / (tot + qty)
        self.new[i] += qty

    def settle_sell(self, owner: str, sym: str, qty: int, px: float, fee: float) -> None:
        i = self.ix(owner)
        self.frz[i] = max(0, self.frz[i] - qty)
        self.old[i] -= qty
        self.cash[i] += qty * px - fee

    def on_day_end(self, m: "StockMarket") -> None:
        for i in range(self.n):
            if self.new[i]:
                self.old[i] += self.new[i]
                self.new[i] = 0
            self.frz[i] = 0
            self.fcash[i] = 0.0
            self.tstate[i] = 0
        self.live.clear()
        self.expiry = []
        self.open_T = []

    def on_day_start(self, m: "StockMarket") -> None:
        self.ref_price = m.prev_close / 100.0

    # behaviour -------------------------------------------------------------------
    def _pick_buyer(self, min_amt: float) -> int:
        rng = self.rng
        for _ in range(8):
            i = rng.randrange(self.n)
            if self.cash[i] - self.fcash[i] >= min_amt:
                return i
        return -1

    def _pick_seller(self, px: float, loss_accept: float) -> int:
        rng = self.rng
        for _ in range(14):
            i = rng.randrange(self.n)
            s = self.old[i] - self.frz[i]
            if s <= 0:
                continue
            gain = px >= self.cost[i]
            if gain or rng.random() < loss_accept:       # disposition effect [FENG-2005]
                return i
        return -1

    def activity(self, m: "StockMarket") -> tuple[float, float, float, float, float]:
        """Return (total multiplier, base, herd, T, magnet) components.

        Baseline activity is low; it rises only with herding (momentum, attention,
        big prints), with T trading against an intraday excursion, and with the
        magnet effect near the price limits ([CHEN-2019]).
        """
        sig5 = m.sigma * math.sqrt(300.0 / 14400.0)
        r5 = m.ret_over(300.0)
        herd = 0.6 * math.tanh(abs(r5) / max(1e-6, sig5))
        herd += 0.3 * max(0.0, m.attention - 1.0)
        big = 0.0
        for rec in itertools.islice(reversed(m.tape), 12):
            if m.t - rec[0] > 120:
                break
            if rec[3] != 0 and rec[1] * rec[2] / 100.0 >= ev.LARGE_ORDER_MAX:
                big += 0.2
        herd += min(0.8, big)
        p = m.mid_c() / 100.0
        ref = m.vwap() if m.volume > 0 else self.ref_price
        exc = abs(math.log(p / max(1e-6, ref)))
        t_do = 0.35 * min(3.0, exc / max(1e-6, 0.5 * m.sigma))
        prox = m.limit_proximity()
        mag = 0.0
        if prox > ev.MAGNET_ONSET:
            mag = 3.0 * (prox - ev.MAGNET_ONSET) / (1.0 - ev.MAGNET_ONSET)
        elif prox < -ev.MAGNET_ONSET:
            mag = 2.0 * (-prox - ev.MAGNET_ONSET) / (1.0 - ev.MAGNET_ONSET)
        base = 0.35
        # 抄底 / 止盈：偏离市场共识越远，逆势资金越多（潜在流动性随偏离增加 [DONIER-2015]）
        dev = abs(m.consensus_gap()) / max(1e-6, m.sigma)
        self._contra = 0.6 * max(0.0, dev - 0.4)
        base += self._contra
        tot = base + herd + t_do + mag
        return tot, base, herd, t_do, mag

    def step(self, m: "StockMarket", dt: float) -> None:
        if m.phase == "CLOSED":
            return
        rng = self.rng
        self._expire(m)
        if m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
            self._auction_orders(m, dt)
            return
        if m.phase == "PRE_OPEN":
            return
        if m.phase == "CLOSE_AUCTION":
            n = poisson(rng, self.base_rate * 0.6 * dt)
            for _ in range(n):
                self._decide(m, "base", close_auction=True)
            return
        tot, base, herd, t_do, mag = self.activity(m)
        lam = self.base_rate * m.u_shape() * tot * dt
        n = poisson(rng, lam)
        for _ in range(n):
            x = rng.random() * tot
            if x < base:
                kind = "base"
            elif x < base + herd:
                kind = "herd"
            elif x < base + herd + t_do:
                kind = "T"
            else:
                kind = "magnet"
            self.activity_log[kind] += 1
            self._decide(m, kind)
        self._close_T(m, dt)

    def _auction_orders(self, m: "StockMarket", dt: float) -> None:
        """Opening call auction: retail orders around the expected open."""
        rng = self.rng
        lam = self.base_rate * 0.25 * dt * (1.0 + 0.5 * (m.attention - 1.0))
        exp_open = m.centre_c()
        for _ in range(poisson(rng, lam)):
            side = BUY if rng.random() < 0.5 + 0.15 * math.tanh(30 * (exp_open / m.prev_close - 1)) else SELL
            px = exp_open * math.exp(rng.gauss(0.0, 0.5 * m.sigma)) + (side * 0.002 * exp_open)
            px = max(m.dn, min(m.up, int(round(px))))
            if rng.random() < 0.06 * m.attention and side == BUY and m.spec.hot:
                px = m.up                       # 竞价抢筹挂涨停
            self._place(m, side, px, "base", passive=True)

    def _decide(self, m: "StockMarket", kind: str, close_auction: bool = False) -> None:
        rng = self.rng
        sig5 = m.sigma * math.sqrt(300.0 / 14400.0)
        r5 = m.ret_over(300.0)
        p_mid = m.mid_c()
        ref = (m.vwap() if m.volume > 0 else self.ref_price) * 100.0
        prox = m.limit_proximity()
        if kind == "base":
            contra_w = getattr(self, "_contra", 0.0)
            if rng.random() < contra_w / (0.35 + contra_w):
                # 逆势（抄底/止盈）：方向与偏离相反，几乎全是挂单——散户为趋势资金提供流动性
                # (Kaniel, Saar & Titman 2008)
                side = SELL if m.consensus_gap() > 0 else BUY
                urgency = 0.03
            else:
                # 流动性需求（调仓、用钱、随手买卖）：方向随机，相当部分用对手价
                pb = 0.5 + 0.06 * math.tanh(m.attention - 1.0)
                side = BUY if rng.random() < pb else SELL
                bid, ask = m.book.best_bid(), m.book.best_ask()
                one_tick = bid is not None and ask is not None and ask - bid == 1 and m.tick_bps() > 4.0
                urgency = 0.5 if one_tick else 0.35
        elif kind == "herd":
            # 跟风：方向随近 5 分钟走势（追涨杀跌），但并非一边倒
            pb = 0.5 + 0.25 * math.tanh(r5 / max(1e-6, sig5))
            side = BUY if rng.random() < pb else SELL
            urgency = 0.6
        elif kind == "T":
            side = SELL if p_mid > ref else BUY
            urgency = 0.05
        else:
            side = BUY if prox > 0 else SELL
            if prox < 0 and rng.random() < 0.25:
                side = BUY                      # 跌停附近也有抄底资金
            urgency = 0.85
        if close_auction:
            urgency = 0.0
        self._place(m, side, None, kind, passive=rng.random() > urgency)

    def _place(self, m: "StockMarket", side: int, px: Optional[int], kind: str, passive: bool) -> None:
        rng = self.rng
        board = m.spec.board
        lot = lot_of(board)
        bid, ask = m.book.best_bid(), m.book.best_ask()
        tick = 1
        if px is None:
            if m.phase != "CONTINUOUS":
                ref = m.last_or_prev()
                px = int(round(ref * math.exp(rng.gauss(0, 0.002))))
            else:
                cen = m.centre_c()
                far = max(3.0, 6.0 * m.calib_h0(), cen * 0.6 * m.sigma)
                panic = kind == "magnet"
                if side == BUY:
                    if m.sealed_up():
                        px = m.up
                    elif not passive and ask is not None and (ask <= cen + far or panic):
                        px = ask + (rng.randrange(0, 3) if rng.random() < 0.3 else 0)
                    else:
                        px = self._passive_price(m, BUY, bid, ask)
                else:
                    if m.sealed_dn():
                        px = m.dn
                    elif not passive and bid is not None and (bid >= cen - far or panic):
                        px = bid - (rng.randrange(0, 3) if rng.random() < 0.3 else 0)
                    else:
                        px = self._passive_price(m, SELL, bid, ask)
            px = clip_price(m, side, px)
        p = px / 100.0
        if side == BUY:
            amt = rng.lognormvariate(math.log(self.mean_amt / 1.38), 0.8)
            i = self._pick_buyer(max(lot * p, 1.0) * 1.003 + 5)
            if i < 0:
                return
            free = self.cash[i] - self.fcash[i] - 6.0
            amt = min(amt, free * (0.3 + 0.7 * rng.random()))
            q = round_lots(board, amt / p)
            if q <= 0:
                q = lot if free >= lot * p * 1.001 else 0
            if q <= 0:
                return
            if kind == "T":
                if self.old[i] <= 0:
                    return
                q = min(q, max(lot, round_lots(board, self.old[i] * 0.5)))
        else:
            loss_acc = 0.45
            if kind in ("magnet", "herd"):
                loss_acc = 0.8                 # 杀跌 / 恐慌
            if kind == "T":
                loss_acc = 0.7
            if m.sealed_up():
                # a strong seal keeps holders from selling (they expect a premium tomorrow)
                loss_acc *= 0.3
                if rng.random() < self._seal_hold_prob(m):
                    return
            i = self._pick_seller(p, loss_acc)
            if i < 0:
                return
            s = self.old[i] - self.frz[i]
            if kind == "T":
                q = round_lots(board, s * (0.3 + 0.3 * rng.random()))
            else:
                q = s if rng.random() < 0.45 else round_lots(board, s * (0.3 + 0.7 * rng.random()))
            q = min(q, s)
            if q <= 0:
                q = s if s < lot else 0
            if q <= 0:
                return
        owner = f"R{i}"
        r = m.submit(self, owner, "R", side, "LIMIT", px, q, kind)
        o = r.get("order") if r.get("ok") else None
        if o is not None and o.rem > 0 and o.oid in m.book.orders:
            life = rng.expovariate(1.0 / 3600.0) if kind != "T" else rng.expovariate(1.0 / 4800.0)
            heapq.heappush(self.expiry, (m.t + 20.0 + life, o.oid))
        if kind == "T" and o is not None:
            if self.tstate[i] == 0:
                self.tstate[i] = 1 if side == SELL else 2
                self.tref[i] = p
                self.open_T.append(i)

    def _passive_price(self, m: "StockMarket", side: int, bid: Optional[int], ask: Optional[int]) -> int:
        """Price for a resting (non-marketable) retail order.  Never crosses the opposite best."""
        px = self._passive_raw(m, side, bid, ask)
        if side == BUY and ask is not None:
            px = min(px, ask - 1)
        elif side == SELL and bid is not None:
            px = max(px, bid + 1)
        return px

    def _passive_raw(self, m: "StockMarket", side: int, bid: Optional[int], ask: Optional[int]) -> int:
        rng = self.rng
        mid = m.mid_c()
        cen = m.centre_c()
        gap = max(1.0, 2.0 * m.calib_h0())
        hole = bid is None or ask is None or (ask - bid) > 6 * gap
        if side == BUY:
            best = bid if bid is not None else int(cen - gap)
            if hole and best < cen - 3 * gap:
                # 盘口真空（价差出现空洞）：新挂单补到合理价附近（价差内），而不是继续向下挂
                return int(cen - rng.uniform(0.5, 2.0) * gap)
            if ask is not None and bid is not None and ask - bid > 1 and rng.random() < 0.15:
                return bid + rng.randrange(1, ask - bid)          # price-improving
            x = rng.random()
            if x < 0.42:
                return best
            if x < 0.85:
                d_bps = rng.expovariate(1.0 / max(1.0, 0.18 * m.sigma * 1e4))
                return best - max(1, int(round(mid * d_bps / 1e4)))
            d = mid * rng.uniform(0.005, 0.03)
            px = int((mid - d) // 10) * 10
            return max(m.dn, px)
        best = ask if ask is not None else int(cen + gap)
        if hole and best > cen + 3 * gap:
            return int(cen + rng.uniform(0.5, 2.0) * gap)
        if ask is not None and bid is not None and ask - bid > 1 and rng.random() < 0.15:
            return ask - rng.randrange(1, ask - bid)
        x = rng.random()
        if x < 0.42:
            return best
        if x < 0.85:
            d_bps = rng.expovariate(1.0 / max(1.0, 0.18 * m.sigma * 1e4))
            return best + max(1, int(round(mid * d_bps / 1e4)))
        d = mid * rng.uniform(0.005, 0.03)
        px = int(math.ceil((mid + d) / 10.0)) * 10
        return min(m.up, px)

    def _seal_hold_prob(self, m: "StockMarket") -> float:
        st = m.seal_strength()
        return 0.95 if st > 2.0 else (0.8 if st > 1.0 else 0.4)

    def _expire(self, m: "StockMarket") -> None:
        rng = self.rng
        weakening = m.sealed_up() and m.seal_weakening()
        if weakening:
            # 封单松动：排队买单加速撤离 — threshold-type cascade
            for oid, o in list(self.live.items()):
                if o.side == BUY and o.price == m.up and rng.random() < 0.08:
                    m.cancel(oid)
        while self.expiry and self.expiry[0][0] <= m.t:
            _, oid = heapq.heappop(self.expiry)
            o = self.live.get(oid)
            if o is None:
                continue
            if m.cancel(oid) and m.phase == "CONTINUOUS" and rng.random() < 0.35:
                # 追价重挂
                i = self.ix(o.owner)
                self._replace_chase(m, o, i)

    def _replace_chase(self, m: "StockMarket", o: Order, i: int) -> None:
        side = o.side
        px = m.book.best(side)
        if px is None:
            return
        px = clip_price(m, side, px)
        if side == BUY:
            q = min(o.rem, round_lots(m.spec.board, (self.cash[i] - self.fcash[i] - 6.0) / (px / 100.0)))
        else:
            q = min(o.rem, self.old[i] - self.frz[i])
        if q > 0:
            r = m.submit(self, o.owner, "R", side, "LIMIT", px, q, o.tag)
            no = r.get("order") if r.get("ok") else None
            if no is not None and no.oid in m.book.orders:
                heapq.heappush(self.expiry, (m.t + 30.0 + self.rng.expovariate(1 / 1200.0), no.oid))

    def _close_T(self, m: "StockMarket", dt: float) -> None:
        """Accounts with an open T try to close it once price moved their way."""
        if not self.open_T or m.phase != "CONTINUOUS":
            return
        rng = self.rng
        k = min(len(self.open_T), max(1, poisson(rng, len(self.open_T) * dt / 600.0)))
        p = m.mid_c() / 100.0
        for _ in range(k):
            j = rng.randrange(len(self.open_T))
            i = self.open_T[j]
            st = self.tstate[i]
            if st == 0:
                continue
            good = (st == 1 and p <= self.tref[i] * (1 - 0.35 * m.sigma)) or \
                   (st == 2 and p >= self.tref[i] * (1 + 0.35 * m.sigma))
            late = m.t > R.T_1457 - 900
            if not (good or (late and rng.random() < 0.3)):
                continue
            board = m.spec.board
            # T 回补 / 卖出底仓：挂在本方最优价等待（耐心单），不追价
            if st == 1:
                px = clip_price(m, BUY, m.book.best_bid() or m.mid_c())
                q = round_lots(board, min((self.cash[i] - self.fcash[i] - 6.0) / (px / 100.0),
                                          self.old[i] * 0.6 + 100))
                side = BUY
            else:
                px = clip_price(m, SELL, m.book.best_ask() or m.mid_c())
                q = min(self.old[i] - self.frz[i], round_lots(board, self.new[i] + 100))
                side = SELL
            self.tstate[i] = 0
            if q > 0:
                self.activity_log["T"] += 1
                m.submit(self, f"R{i}", "R", side, "LIMIT", px, q, "T")
        self.open_T = [i for i in self.open_T if self.tstate[i] != 0]

    def holdings_total(self) -> tuple[int, int]:
        return sum(self.old), sum(self.new)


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

    def on_phase(self, m: "StockMarket", old: str, new: str) -> None:
        if new == "CLOSE_AUCTION":
            pass

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        # adverse selection: our best quote swept → back off that side briefly
        if o.rem == 0 and o.tag == "lp" and self.rng.random() < 0.3:
            self.cool_until[o.side] = m.t + self.rng.uniform(1.0, 3.0)

    def step(self, m: "StockMarket", dt: float) -> None:
        if m.phase != "CONTINUOUS" or self.restricted:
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
        if rng.random() > min(1.0, self.rate * dt):
            return
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if bid is None or ask is None:
            return
        h = self.acct.h(m.sym)
        inv = h.old + h.new
        dev = (inv - self.base_inv) / max(1, self.base_inv)
        late = m.t > R.T_1457 - 900
        i1 = m.imbalance(1)
        i5 = m.imbalance(5)
        sig = 0.7 * i1 + 0.3 * i5
        trig = ev.QUANT_IMBALANCE_TRIGGER
        cen = m.centre_c()
        mid = (bid + ask) / 2.0
        sig5 = m.sigma * math.sqrt(300.0 / 14400.0)
        disl = (mid - cen) / cen / max(1e-6, sig5)
        side = 0
        passive = False
        if sig > trig and rng.random() < (sig - trig) / (1 - trig) * 1.5:
            side = BUY                      # queue imbalance → next tick likely up [GB-2016]
        elif sig < -trig and rng.random() < (-sig - trig) / (1 - trig) * 1.5:
            side = SELL
        elif abs(disl) > 0.8 and rng.random() < min(0.9, 0.3 * abs(disl)):
            # mean reversion toward the latent centre, *revealed as limit orders*
            # (latent liquidity becomes visible rather than taking liquidity)
            side = SELL if disl > 0 else BUY
            passive = True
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
        if side == SELL:
            qty = min(qty, self.acct.h(m.sym).sellable)
        else:
            qty = min(qty, int(self.acct.free_cash / (m.last_or_prev() / 100.0) * 0.95))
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

    def on_day_start(self, m: "StockMarket") -> None:
        self.state = "IDLE"
        self.state_until = 0.0
        self.seal_since = None
        self.exit_plan = self.acct.h(m.sym).old > 0
        self.burst_budget = 0.0

    def _active(self, m: "StockMarket") -> bool:
        return (m.spec.hot or m.attention > 2.2 or abs(m.day_return()) > 0.05) and not self.restricted

    def step(self, m: "StockMarket", dt: float) -> None:
        rng = self.rng
        h = self.acct.h(m.sym)
        if m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
            # 隔日：若昨日买入，竞价阶段先挂出部分
            if self.exit_plan and h.sellable > 0 and m.t > R.T_0920 and rng.random() < 0.05 * dt:
                px = clip_price(m, SELL, m.centre_c() * (1 - 0.004))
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
        prox = m.limit_proximity()
        r3 = m.ret_over(180.0)
        free = self.acct.free_cash
        price = m.mid_c() / 100.0
        sig3 = m.sigma * math.sqrt(180.0 / 14400.0)
        r30 = m.ret_over(1800.0)
        if self.state == "IDLE":
            rate = 0.0015 * dt * max(1.0, m.attention) * self.caution
            # ignition (拉升)：注意力高、局部动量向上、尚未接近涨停
            if -0.3 < prox < 0.8 and r3 > 0.3 * sig3 and rng.random() < rate:
                self.state = "IGNITE"
                self.state_until = m.t + rng.uniform(60, 180)
                self.burst_budget = min(free * 0.2, m.amount_over(180.0) * rng.uniform(0.2, 0.5) + 1e6)
            # 打板：逼近涨停、动量强
            elif prox > 0.86 and r3 > 0 and rng.random() < 0.03 * dt * self.caution:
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
                    self.burst_budget -= q * price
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
    cls = "U"
    fees = Fees()

    def __init__(self, account: Account, on_event) -> None:
        super().__init__(account.aid, 0.0, random.Random(0))
        self.acct = account
        self.on_event = on_event

    def on_accept(self, o: Order) -> None:
        self.live[o.oid] = o
        self.on_event("accept", o, 0, 0)

    def on_done(self, o: Order, reason: str) -> None:
        self.live.pop(o.oid, None)
        self.on_event(reason, o, 0, 0)

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        self.on_event("fill", o, qty, price)

    def on_day_end(self, m: "StockMarket") -> None:
        self.live = {k: v for k, v in self.live.items() if v.oid in m.book.orders}
