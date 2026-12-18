"""散户群体 —— 每个账户有自己的类型、持仓成本、止损线和止盈线。

对手盘里的「一群散户」不是一个整体：有人做超短，有人追涨，有人低吸，有人做T，
也有人买了就不管。他们在哪个价位买、在哪个价位割肉，决定了你拉升或打压时
会碰到多少卖盘和买盘。

依据（详见 evidence.py 的 [ ] 标记）：
* 处置效应：卖出倾向随浮盈浮亏呈 V 型，盈利一侧更陡 [BH-2012]；
  价格回到成本附近卖出倾向明显上升（回本就卖）[KAUSTIA-2010]；中国散户处置效应显著 [FENG-2005]。
* 关注度驱动买入：涨停、涨幅榜、消息、放量时个人投资者集中买入 [BARBER-2008]，[SW-2007]。
* 小账户追日内动量，大账户逆势 [JSZZ-2025]。
* 融资账户：维持担保比例低于 130% 时被券商强制平仓 [MARGIN-RULE]。
* 类型占比、止损/止盈区间、反应时间、犹豫概率：ASSUMPTION（RETAIL_TYPES），按常见交易习惯设定。

严格 T+1：当日买入的股份记在 new，次日才能卖。
"""
from __future__ import annotations

import bisect
import heapq
import itertools
import math
import random
from array import array
from typing import TYPE_CHECKING, Optional

from . import evidence as ev
from . import rules as R
from .agents import RETAIL_FEES, Agent, clip_price, lot_of, poisson, round_lots
from .book import BUY, SELL, Order

if TYPE_CHECKING:
    from .chips import ChipDist
    from .market import StockMarket

T_SHORT, T_MOM, T_DIP, T_T, T_HOLD, T_SCALP, T_SEAL_RUN, T_REBOUND, T_AMBUSH = range(9)
TYPE_CN = ("超短", "追涨", "低吸", "做T", "长持", "蹭车博一点", "排板抢跑", "翘板反抽", "底部潜伏")

# ASSUMPTION: account mix and personal thresholds.  stop/take are returns relative to
# the account's cost (超短/追涨/蹭车 use a trailing reference: max(cost, highest close since buying));
# react = mean reaction delay once a level is hit; hes = chance of not acting today (装死);
# act = relative weight in everyday (non-triggered) decisions.
RETAIL_TYPES = {
    T_SHORT:    dict(stop=(-0.04, -0.08), take=(0.03, 0.08), react=120.0,  hes=0.35, act=3.0),
    T_MOM:      dict(stop=(-0.07, -0.12), take=(0.10, 0.25), react=600.0,  hes=0.50, act=2.0),
    T_DIP:      dict(stop=(-0.15, -0.25), take=(0.06, 0.15), react=1800.0, hes=0.75, act=1.0),
    T_T:        dict(stop=(-0.15, -0.25), take=(0.08, 0.20), react=1200.0, hes=0.70, act=1.5),
    T_HOLD:     dict(stop=None,           take=(0.30, 0.80), react=3600.0, hes=0.85, act=0.2),
    # 主动与主力博弈的 4 类聪明/激进散户：
    T_SCALP:    dict(stop=(-0.025, -0.045), take=(0.025, 0.048), react=45.0,  hes=0.18, act=2.8),  # 蹭车博一点：吃一口就砸在主力脸上
    T_SEAL_RUN: dict(stop=(-0.03, -0.06),   take=(0.06, 0.14),   react=35.0,  hes=0.15, act=2.4),  # 排板抢跑/核按钮党：封单松动先跑
    T_REBOUND:  dict(stop=(-0.05, -0.09),   take=(0.03, 0.06),   react=90.0,  hes=0.25, act=2.0),  # 翘板反抽党：专博深水/开板反抽
    T_AMBUSH:   dict(stop=(-0.10, -0.16),   take=(0.05, 0.12),   react=150.0, hes=0.30, act=1.2),  # 底部潜伏派发党：借主力拉升派发筹码
}
MIX_HOT    = (0.10, 0.17, 0.13, 0.10, 0.22, 0.10, 0.07, 0.05, 0.06)
MIX_NORMAL = (0.04, 0.14, 0.20, 0.14, 0.34, 0.04, 0.02, 0.03, 0.05)
LARGE_SHARE = 0.08            # accounts with ~8× typical capital: contrarian [JSZZ-2025]
MARGIN_SHARE = {True: 0.05, False: 0.03}
MAINTENANCE_RATIO = 1.30      # [MARGIN-RULE]
CAPITULATE_PER_DAY = 0.02     # holders already past their stop who finally cut (忍痛割肉)
# Share of each type that actually keeps a stop-loss (ASSUMPTION; no public statistic). A-share retail
# mostly hold losers (disposition effect [ODEAN-1998] [FENG-2005]); disciplined stops are a short-term-trader habit.
# With every account of a type keeping a stop, trailing stops piled up just below the previous close
# after a down day and a small gap at the open set off a cascade to limit-down within a minute.
SHORT_EXIT_P = 0.45
SHORT_EXIT_MEAN_SEC = 2400.0
MORNING_BUY_RATIO = 0.7
STOP_USE = {T_SHORT: 0.55, T_MOM: 0.35, T_DIP: 0.12, T_T: 0.15, T_HOLD: 0.0,
            T_SCALP: 0.65, T_SEAL_RUN: 0.65, T_REBOUND: 0.45, T_AMBUSH: 0.25}
BIAS_TAU_SEC = 1200.0         # persistent distance from consensus draws latent liquidity in


class RetailPopulation(Agent):
    """Tens of thousands of retail accounts held in compact arrays.

    Each account is a separate owner ('R<i>') for matching, T+1 and regulation.
    `g` (granularity) > 1 lets one simulated account stand for a small cohort in very
    high-turnover stocks, keeping the event rate bounded.
    """

    # In the browser each account stands for `scale` real ones (same aggregate cash and shares), so its
    # orders are sized like one real account's and a decided sale or buy goes in as several chunks.
    scale = 1.0
    # Orders per unit of turnover relative to the default (retail_split): k× as many, 1/k the size.
    split = 1.0
    _rest: Optional[dict] = None            # account -> [kind, shares or chunks left] for chunked decisions

    cls = "R"
    fees = RETAIL_FEES

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, n: int, g: float,
                 daily_amount_target: float, chips: Optional["ChipDist"] = None) -> None:
        super().__init__(aid, 0.0, rng)
        self.n = n
        self.g = g
        P = m.prev_close / 100.0
        board = m.spec.board
        lot = lot_of(board)
        self.cash = array("d", [0.0]) * n
        self.fcash = array("d", [0.0]) * n
        self.old = array("q", [0]) * n
        self.new = array("q", [0]) * n
        self.frz = array("q", [0]) * n
        self.cost = array("d", [0.0]) * n
        self.typ = array("b", [0]) * n
        self.large = array("b", [0]) * n
        self.stop = array("d", [0.0]) * n        # e.g. -0.08; 0 = no stop
        self.take = array("d", [0.0]) * n
        self.hi = array("d", [0.0]) * n          # highest close since buying (trailing stops)
        self.bday = array("l", [-99]) * n        # day index of the last buy
        self.margin = array("b", [0]) * n
        self.debt = array("d", [0.0]) * n
        self.tstate = array("b", [0]) * n        # 做T: 0 none, 1 卖出待接回, 2 买入待卖出
        self.tref = array("d", [0.0]) * n
        mix = MIX_HOT if m.spec.hot else MIX_NORMAL
        cum = list(itertools.accumulate(mix))
        costs = None
        if chips is not None:
            from .chips import sample_costs
            costs = sample_costs(chips, rng, n)
        sig = m.sigma
        for i in range(n):
            t = bisect.bisect_left(cum, rng.random() * cum[-1])
            self.typ[i] = t
            big = rng.random() < LARGE_SHARE
            self.large[i] = 1 if big else 0
            scale = 8.0 if big else 1.0
            self.cash[i] = rng.lognormvariate(math.log(60_000.0 * g * scale), 1.0)
            p = RETAIL_TYPES[t]
            self.stop[i] = rng.uniform(*p["stop"]) if (p["stop"] and rng.random() < STOP_USE[t]) else 0.0
            self.take[i] = rng.uniform(*p["take"])
            hold_p = {
                T_SHORT: 0.50, T_MOM: 0.65, T_DIP: 0.70, T_T: 0.95, T_HOLD: 0.90,
                T_SCALP: 0.45, T_SEAL_RUN: 0.40, T_REBOUND: 0.45, T_AMBUSH: 0.85,
            }[t]
            if rng.random() < hold_p:
                val = rng.lognormvariate(math.log(50_000.0 * g * scale), 1.0)
                sh = max(lot, round_lots(board, val / (P * m.fx_rate)))
                self.old[i] = sh
                if t in (T_SHORT, T_SCALP, T_SEAL_RUN):
                    c = P * math.exp(rng.gauss(0.0, 0.55 * sig))
                    if rng.random() < 0.35:
                        self.bday[i] = -1
                elif t == T_AMBUSH:
                    c = P * rng.uniform(0.92, 1.01)                  # 底部潜伏，成本贴近现价下方
                elif costs is not None:
                    c = max(0.05, costs[i])
                else:
                    c = P * math.exp(rng.gauss(0.02, 0.14))
                self.cost[i] = c
                self.hi[i] = max(c, P)
                if rng.random() < MARGIN_SHARE[bool(m.spec.hot)] and t != T_HOLD:
                    lev = rng.uniform(1.3, 1.9)
                    self.margin[i] = 1
                    self.debt[i] = (1.0 - 1.0 / lev) * c * m.fx_rate * sh
        self.mean_amt = 34_000.0 * g
        t_cont = R.T_1457 - R.T_0930
        self.base_rate = 2.0 * daily_amount_target / (0.75 * self.mean_amt * t_cont)
        self.expiry: list[tuple[float, int]] = []
        self.open_T: list[int] = []
        self._owner_ix: dict[str, int] = {}
        self.ref_price: float = P
        self.day = 0
        self.activity_log = {"base": 0, "herd": 0, "T": 0, "magnet": 0, "stop": 0, "breakeven": 0,
                             "take": 0, "short_exit": 0, "forced": 0, "dip_bid": 0,
                             "scalp": 0, "rebound": 0, "ambush_dump": 0, "nuclear": 0}
        # price-level triggers (rebuilt every morning) and the reaction queue
        self.stop_px: list[int] = []
        self.stop_ix: list[int] = []
        self.be_px: list[int] = []
        self.be_ix: list[int] = []
        self.tp_px: list[int] = []
        self.tp_ix: list[int] = []
        self.lo_seen = m.prev_close
        self.hi_seen = m.prev_close
        self.react: list[tuple[float, int, int, str]] = []
        self._seq = 0  # tie-breaker saved with the reaction queue
        self.down_days = 0
        self._dip_done = False
        self._contra = 0.0
        self._sig20 = m.sigma * math.sqrt(20.0)
        self._gap_ewma = 0.0
        # 狼来了群体记忆与脱敏（连续假拉升骗炮后，追涨意愿显著衰减、抢跑兑现比例暴增）
        self.trust = 1.0
        self._spike_peak = 0.0
        self._spike_base = 0.0
        self._spike_t = -1e9
        self._by_type: list[list[int]] = [[] for _ in range(9)]
        for i in range(n):
            self._by_type[self.typ[i]].append(i)

    # account interface -----------------------------------------------------------
    def ix(self, owner: str) -> int:
        i = self._owner_ix.get(owner)
        if i is None:
            i = int(owner[1:])
            self._owner_ix[owner] = i
        return i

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
        if R.is_us_symbol(sym):
            self.old[i] += qty
        else:
            self.new[i] += qty
        self.bday[i] = self.day
        self.hi[i] = max(self.hi[i], px)

    def settle_sell(self, owner: str, sym: str, qty: int, px: float, fee: float) -> None:
        i = self.ix(owner)
        self.frz[i] = max(0, self.frz[i] - qty)
        self.old[i] -= qty
        net = qty * px - fee
        self.cash[i] += net
        if self.margin[i] and self.debt[i] > 0:
            repay = min(self.debt[i], max(0.0, net))
            self.debt[i] -= repay
            self.cash[i] -= repay
        if self.old[i] + self.new[i] <= 0:
            self.cost[i] = 0.0
            self.hi[i] = 0.0
            # Outstanding debt after liquidation is covered by free cash, never erased.
            cover = min(self.debt[i], max(0.0, self.cash[i] - self.fcash[i]))
            self.cash[i] -= cover
            self.debt[i] -= cover
        if self.debt[i] <= 0:
            self.margin[i] = 0

    # day cycle -------------------------------------------------------------------
    def on_day_end(self, m: "StockMarket") -> None:
        close = m.last_or_prev() / 100.0
        for i in range(self.n):
            if self.new[i]:
                self.old[i] += self.new[i]
                self.new[i] = 0
            self.frz[i] = 0
            self.fcash[i] = 0.0
            self.tstate[i] = 0
            if self.old[i] and close > self.hi[i]:
                self.hi[i] = close
        self.live.clear()
        self.expiry = []
        self.open_T = []
        self.react = []
        self.down_days = self.down_days + 1 if close < m.prev_close / 100.0 else 0
        self.trust = min(1.0, self.trust + 0.08)   # slow overnight recovery of crowd trust
        self._spike_peak = 0.0
        self._spike_base = 0.0
        self._spike_t = -1e9
        self.day += 1

    def on_day_start(self, m: "StockMarket") -> None:
        self.day = m.day_index
        self.ref_price = m.prev_close / 100.0
        self._dip_done = False
        self._build_triggers(m)
        self._morning_queue(m)

    def on_promoted(self, m: "StockMarket") -> None:
        """Joined mid-session from the whole-market layer: what happened earlier today already happened.

        Levels inside today's range so far count as already crossed, and morning actions scheduled
        before now are dropped (they took place in the whole-market layer)."""
        lo = m.low if m.low is not None else m.last_or_prev()
        hi = m.high if m.high is not None else m.last_or_prev()
        self.lo_seen = min(self.lo_seen, lo)
        self.hi_seen = max(self.hi_seen, hi)
        self.react = [x for x in self.react if x[0] > m.t]
        heapq.heapify(self.react)

    def _build_triggers(self, m: "StockMarket") -> None:
        """Price levels at which holders act today (cents): stop-loss, break-even, take-profit."""
        P = m.prev_close / 100.0
        st, be, tp = [], [], []
        rng = self.rng
        for i in range(self.n):
            if self.old[i] <= 0:
                continue
            c = self.cost[i]
            t = self.typ[i]
            if self.stop[i] < 0:
                ref = max(c, self.hi[i]) if t in (T_SHORT, T_MOM, T_SCALP) else c
                sp = ref * (1.0 + self.stop[i])
                if sp < P:
                    st.append((int(sp * 100), i))
                elif rng.random() < CAPITULATE_PER_DAY * (1 + self.down_days):
                    self._schedule(m, R.T_0930 + rng.uniform(0, 4 * 3600), i, "stop")
            if c > P * 1.03:                      # 被套：回到成本附近就想走 [KAUSTIA-2010]
                be.append((int(c * 100), i))
            tp_px = c * (1.0 + self.take[i])
            if tp_px > P:
                tp.append((int(tp_px * 100), i))
        st.sort()
        be.sort()
        tp.sort()
        self.stop_px = [x[0] for x in st]
        self.stop_ix = [x[1] for x in st]
        self.be_px = [x[0] for x in be]
        self.be_ix = [x[1] for x in be]
        self.tp_px = [x[0] for x in tp]
        self.tp_ix = [x[1] for x in tp]
        self.lo_seen = m.prev_close
        self.hi_seen = m.prev_close

    def _morning_queue(self, m: "StockMarket") -> None:
        """Decided before the open: 超短/蹭车/排板抢跑 next-day exits, overnight buy decisions of short-term
        traders, and margin calls (强制平仓).

        ASSUMPTION (calibrated with tools/calib_range.py): 45% of yesterday's short-term buys exit today,
        spread over the morning (mean 40 min); 80% leaving within ~10 minutes queued sells of 24–29% of a
        small cap's daily volume before 09:30 and drove an opening dump on most days (real first-5-minute
        volume is 11.7% of the day, buys and sells together).  Short-term traders with cash also decide
        overnight to buy (≈70% of the exit volume, tilted by the opening gap), so the open is two-sided."""
        rng = self.rng
        P = m.prev_close / 100.0
        exit_sh = 0
        for typ in (T_SHORT, T_SCALP, T_SEAL_RUN):
            for i in self._by_type[typ]:
                if self.old[i] > 0 and self.bday[i] == self.day - 1 and rng.random() < SHORT_EXIT_P:
                    kind = "nuclear" if (typ == T_SEAL_RUN and m.open_anchor_c < m.prev_close * 0.99) else "short_exit"
                    mean = 300.0 if kind == "nuclear" else SHORT_EXIT_MEAN_SEC
                    self._schedule(m, R.T_0930 + rng.expovariate(1.0 / mean), i, kind)
                    exit_sh += self.old[i]
        # overnight buy decisions (mirror of the exits), more when the stock opens up
        gap = m.open_anchor_c / max(1, m.prev_close) - 1.0
        want = exit_sh * MORNING_BUY_RATIO * max(0.3, min(1.7, 1.0 + 25.0 * gap))
        pool = self._by_type[T_SHORT] + self._by_type[T_MOM] + self._by_type[T_SCALP] + self._by_type[T_REBOUND]
        got, tries = 0.0, 0
        while got < want and pool and tries < 4 * len(pool):
            tries += 1
            i = pool[rng.randrange(len(pool))]
            if self.old[i] > 0 or self.cash[i] < 5000.0:
                continue
            got += self.cash[i] * 0.6 / max(0.01, P * m.fx_rate)
            self._schedule(m, R.T_0930 + rng.expovariate(1.0 / SHORT_EXIT_MEAN_SEC), i, "mbuy")
        for i in range(self.n):
            if self.margin[i] and self.debt[i] > 0 and self.old[i] > 0:
                if P * m.fx_rate * self.old[i] / self.debt[i] < MAINTENANCE_RATIO and rng.random() < 0.7:
                    self._schedule(m, R.T_0930 + rng.uniform(0, 600), i, "forced")

    def _rep(self, board: str, s: int) -> int:
        """Shares of the one real account a (browser) account stands for."""
        if self.scale <= 1.0 or s <= 0:
            return s
        return min(s, max(lot_of(board), round_lots(board, s / self.scale)))

    def _schedule(self, m: "StockMarket", t: float, i: int, kind: str) -> None:
        heapq.heappush(self.react, (t, self._seq, i, kind))
        self._seq += 1

    def _trigger(self, m: "StockMarket", i: int, kind: str) -> None:
        p = RETAIL_TYPES[self.typ[i]]
        _, reg_p = m.session_regime()
        # 午盘冷清期大部分散户未盯盘，犹豫装死率上升、反应延迟显著拉长
        hes = min(0.95, max(0.05, p["hes"] + reg_p["hes_add"]))
        if kind == "stop":
            hes = hes * (0.5 if self.down_days >= 2 or m.limit_proximity() < -ev.MAGNET_ONSET else 1.0)
        elif kind == "take" and self.typ[i] in (T_SCALP, T_AMBUSH):
            hes *= 0.6                                    # 蹭车党与潜伏盘兑现果断，不犹豫
        if self.rng.random() < hes:
            return                                       # 犹豫，今天不动（装死）
        delay = self.rng.expovariate(1.0 / max(10.0, p["react"] * reg_p["react"]))
        self._schedule(m, m.t + delay, i, kind)

    def _scan_levels(self, m: "StockMarket") -> None:
        if m.last is None:
            return
        p = m.last
        if p < self.lo_seen:
            a = bisect.bisect_left(self.stop_px, p)
            b = bisect.bisect_left(self.stop_px, self.lo_seen)
            for k in range(a, b):
                self._trigger(m, self.stop_ix[k], "stop")
            self.lo_seen = p
        if p > self.hi_seen:
            a = bisect.bisect_right(self.be_px, self.hi_seen)
            b = bisect.bisect_right(self.be_px, p)
            for k in range(a, b):
                self._trigger(m, self.be_ix[k], "breakeven")
            a = bisect.bisect_right(self.tp_px, self.hi_seen)
            b = bisect.bisect_right(self.tp_px, p)
            for k in range(a, b):
                self._trigger(m, self.tp_ix[k], "take")
            self.hi_seen = p

    def _run_reactions(self, m: "StockMarket") -> None:
        rng = self.rng
        board = m.spec.board
        lot = lot_of(board)
        while self.react and self.react[0][0] <= m.t:
            _, _, i, kind = heapq.heappop(self.react)
            if kind == "mbuy":
                self._morning_buy(m, i)
                continue
            s = self.old[i] - self.frz[i]
            left = None
            if kind == "cont":                     # next chunk of a decided sale (browser accounts)
                rest = (self._rest or {}).pop(i, None)
                if not rest or s <= 0:
                    continue
                kind, left = rest[0], int(rest[1])
            if s <= 0:
                continue
            bid, ask = m.book.best_bid(), m.book.best_ask()
            if kind == "nuclear":
                # 核按钮：竞价弱势/炸板次日直接砸买一甚至更低抢跑
                px = (bid if bid is not None else m.last_or_prev()) - rng.randrange(1, 5)
                q = s
            elif kind == "short_exit":
                if m.sealed_up():
                    continue                              # 连板预期，继续持有
                strong = m.last_or_prev() >= m.prev_close * 1.02
                if (strong or rng.random() < 0.4) and ask is not None:
                    px = ask + (rng.randrange(0, 3) if strong else 0)   # 冲高挂卖
                else:
                    px = (bid if bid is not None else m.last_or_prev()) - rng.randrange(0, 2)
                q = s
            elif kind in ("stop", "forced"):
                ref = bid if bid is not None else m.last_or_prev()
                if m.sealed_dn():
                    px = m.dn
                elif kind == "forced" or self.typ[i] in (T_SHORT, T_SCALP, T_SEAL_RUN) or (self.typ[i] == T_MOM and rng.random() < 0.5):
                    px = ref - rng.randrange(0, 2)                # 割肉：直接卖给买盘
                else:
                    px = ref + 1 + rng.randrange(0, 3)            # 挂在卖盘，等反弹出
                q = s if (kind == "forced" or rng.random() < 0.5) else max(lot, round_lots(board, s * 0.5))
            elif kind == "breakeven":
                c = int(math.ceil(self.cost[i] * 100))
                px = max(c, (bid + 1) if bid is not None else c)
                q = s if rng.random() < 0.6 else max(lot, round_lots(board, s * 0.5))
            else:  # take
                if self.typ[i] in (T_SCALP, T_AMBUSH) and bid is not None:
                    px = bid                                      # 蹭车党/潜伏盘不挂卖等成交，直接砸在主力买盘上！
                else:
                    px = (ask if ask is not None else m.last_or_prev()) + (rng.randrange(0, 3) if rng.random() < 0.4 else 0)
                q = s if (self.typ[i] in (T_SCALP, T_AMBUSH) or rng.random() < 0.4) else max(lot, round_lots(board, s * 0.5))
            q = min(q, s) if left is None else min(left, s)
            chunk = min(q, self._rep(board, s)) if self.scale > 1.0 else q
            if self.scale > 1.0 and q - chunk >= lot:
                if self._rest is None:
                    self._rest = {}
                self._rest[i] = [kind, q - chunk]
                self._schedule(m, m.t + rng.expovariate(1.0 / 120.0), i, "cont")
            q = chunk
            if q < lot and q != s:
                continue
            px = clip_price(m, SELL, px)
            self.activity_log[kind] = self.activity_log.get(kind, 0) + 1
            r = m.submit(self, f"R{i}", "R", SELL, "LIMIT", px, q, kind)
            o = r.get("order") if r.get("ok") else None
            if o is not None and o.rem > 0 and o.oid in m.book.orders:
                heapq.heappush(self.expiry, (m.t + 60.0 + rng.expovariate(1.0 / 2400.0), o.oid))

    def _morning_buy(self, m: "StockMarket", i: int) -> None:
        """An overnight buy decision of a short-term trader: at the ask (or one tick under it) with part of
        the account's free cash."""
        rng = self.rng
        board = m.spec.board
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if ask is None or m.sealed_up():
            return
        px = ask if rng.random() < 0.6 else max(bid or ask - 1, ask - 1)
        free = self.cash[i] - self.fcash[i] - 6.0
        p_cny = px / 100.0 * m.fx_rate
        q = round_lots(board, free / self.scale * rng.uniform(0.3, 0.8) / max(0.01, p_cny))
        if self.scale > 1.0:
            if self._rest is None:
                self._rest = {}
            n_left = self._rest.pop(-1 - i, None)
            n_left = int(round(self.scale)) - 1 if n_left is None else n_left
            if n_left > 0:
                self._rest[-1 - i] = n_left - 1
                self._schedule(m, m.t + rng.expovariate(1.0 / SHORT_EXIT_MEAN_SEC), i, "mbuy")
        if q <= 0:
            return
        px = clip_price(m, BUY, px)
        self.activity_log["mbuy"] = self.activity_log.get("mbuy", 0) + 1
        r = m.submit(self, f"R{i}", "R", BUY, "LIMIT", px, q, "mbuy")
        o = r.get("order") if r.get("ok") else None
        if o is not None and o.rem > 0 and o.oid in m.book.orders:
            heapq.heappush(self.expiry, (m.t + 60.0 + rng.expovariate(1.0 / 1200.0), o.oid))

    def _dip_bids(self, m: "StockMarket") -> None:
        """低吸：开盘后在心理价位预埋买单——前一日收盘下方若干个波动、整数关口、近 20 日低点。"""
        rng = self.rng
        P = m.prev_close / 100.0
        lows = [b["low"] for b in m.history[-20:]] if m.history else []
        low20 = min(lows) if lows else None
        sig = m.sigma
        pool = self._by_type[T_DIP]
        if not pool:
            return
        k = poisson(rng, 0.06 * len(pool) * self.scale * self.split)
        for _ in range(k):
            i = pool[rng.randrange(len(pool))]
            free = self.cash[i] - self.fcash[i] - 6.0
            x = rng.random()
            if x < 0.5:
                px = P * (1.0 - rng.uniform(1.5, 4.0) * sig)
            elif x < 0.8:
                step = 1.0 if P >= 20 else 0.5 if P >= 5 else 0.1
                px = math.floor(P * (1.0 - rng.uniform(0.01, 0.06)) / step) * step   # 整数关口
            elif low20 is not None and low20 < P:
                px = low20 * (1.0 + rng.uniform(-0.005, 0.01))                       # 前低
            else:
                continue
            pc = int(round(px * 100))
            if pc <= m.dn or pc >= m.prev_close:
                continue
            amt = min(free, rng.lognormvariate(math.log(self.mean_amt * (3.0 if self.large[i] else 1.0)), 0.7))
            q = round_lots(m.spec.board, amt / (pc / 100.0))
            if q <= 0:
                continue
            r = m.submit(self, f"R{i}", "R", BUY, "LIMIT", pc, q, "dip")
            if r.get("ok"):
                self.activity_log["dip_bid"] += 1

    # behaviour -------------------------------------------------------------------
    def _track_trust(self, m: "StockMarket") -> None:
        """狼来了脱敏：盘中脉冲急拉后迅速回吐套人，降低该股散户的跟风信任度。"""
        p = m.mid_c() / 100.0
        r10 = m.ret_over(600.0)
        if r10 > max(0.022, 1.5 * m.sigma * math.sqrt(600.0 / 14400.0)) and m.t - self._spike_t > 600.0:
            self._spike_t = m.t
            self._spike_base = p / math.exp(r10)
            self._spike_peak = p
        elif self._spike_peak > 0:
            if p > self._spike_peak:
                self._spike_peak = p
            elif m.t - self._spike_t <= 1500.0:
                gain = self._spike_peak - self._spike_base
                if gain > 0 and (self._spike_peak - p) / gain >= 0.62:
                    # Failed spike (骗炮): crowd remembers and becomes skeptical!
                    self.trust = max(0.35, self.trust * 0.80)
                    self._spike_peak = 0.0
            else:
                self._spike_peak = 0.0

    def _adversarial_step(self, m: "StockMarket", dt: float) -> None:
        """Active adversarial retail cohorts: 蹭车党, 翘板反抽党, 底部潜伏派发党."""
        _, reg_p = m.session_regime()
        watch = reg_p["watch"]
        if watch <= 0:
            return
        rng = self.rng
        r3 = m.ret_over(180.0)
        r10 = m.ret_over(600.0)
        day_r = m.day_return()
        bid, ask = m.book.best_bid(), m.book.best_ask()
        # 1) 蹭车博一点党：早盘/尾盘看到真实点火(>1.2%且伴随主动买流)立刻冲入抢跑，并在+3%左右快速砸盘兑现
        if r3 > 0.012 and m.trade_flow_imbalance(60.0) > 0.2 and not m.sealed_up():
            k = poisson(rng, 0.25 * watch * self.trust * dt)
            for _ in range(min(3, k)):
                self.activity_log["scalp"] += 1
                self._place(m, BUY, None, "scalp", passive=False, prefer=(T_SCALP,))
        # 2) 底部潜伏派发党：急拉 >+3.5% 或连续放量冲高时，借主力拉升主动把底部筹码砸给买盘
        if day_r > 0.035 and r10 > 0.015 and bid is not None:
            dump_mult = 1.0 + (1.0 - self.trust) * 1.5
            k = poisson(rng, 0.30 * watch * dump_mult * dt)
            for _ in range(min(4, k)):
                self.activity_log["ambush_dump"] += 1
                self._place(m, SELL, bid, "ambush_dump", passive=False, prefer=(T_AMBUSH, T_SCALP))
        # 3) 翘板反抽党：盘中从高点回落 >4% 或炸板深水/逼近跌停时博大长腿反抽
        hi = (m.high or m.prev_close) / 100.0
        cur = m.mid_c() / 100.0
        drop_from_hi = (cur - hi) / max(0.01, hi)
        if (drop_from_hi < -0.04 or m.opened_board > 0 or m.limit_proximity() < -0.75) and ask is not None:
            k = poisson(rng, 0.20 * watch * dt)
            for _ in range(min(3, k)):
                self.activity_log["rebound"] += 1
                self._place(m, BUY, None, "rebound", passive=(rng.random() < 0.4), prefer=(T_REBOUND,))

    def _pick(self, prefer: tuple[int, ...] = (), need_cash: float = 0.0, need_shares: bool = False,
              px: float = 0.0, large_bias: float = 0.0) -> int:
        """Random account, weighted by type activity, optionally restricted to some types."""
        rng = self.rng
        for _ in range(14):
            if prefer and rng.random() < 0.8:
                pool = self._by_type[prefer[rng.randrange(len(prefer))]]
                if not pool:
                    continue
                i = pool[rng.randrange(len(pool))]
            else:
                i = rng.randrange(self.n)
                if rng.random() > RETAIL_TYPES[self.typ[i]]["act"] / 3.0:
                    continue
            if large_bias and not self.large[i] and rng.random() < large_bias:
                continue
            if need_cash and self.cash[i] - self.fcash[i] < need_cash:
                continue
            if need_shares:
                if self.old[i] - self.frz[i] <= 0:
                    continue
                # V 型处置效应：浮盈浮亏越大越愿意卖，盈利一侧更陡 [BH-2012]
                c = self.cost[i]
                if c > 0 and px > 0:
                    r = px / c - 1.0
                    s20 = max(0.02, self._sig20)
                    h = 1.0 + 2.0 * max(0.0, r) / s20 + 0.8 * max(0.0, -r) / s20
                    if rng.random() > min(1.0, h / 7.0):
                        continue
            return i
        return -1

    def activity(self, m: "StockMarket") -> tuple[float, float, float, float, float]:
        """(total, base, herd, T, magnet): modulated by 4-session regime and crowd trust (狼来了)."""
        _, reg_p = m.session_regime()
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
        # 午盘冷清期大幅抑制无脑跟风，且狼来了脱敏后追涨热情减弱
        herd *= reg_p["herd"] * self.trust
        p = m.mid_c() / 100.0
        ref = m.vwap() if m.volume > 0 else self.ref_price
        exc = abs(math.log(p / max(1e-6, ref)))
        t_do = 0.15 * min(2.0, exc / max(1e-6, 0.7 * m.sigma))       # 做T：日内偏离均价越远越活跃
        prox = m.limit_proximity()
        mag = 0.0
        if prox > ev.MAGNET_ONSET:
            mag = 3.0 * (prox - ev.MAGNET_ONSET) / (1.0 - ev.MAGNET_ONSET) * (0.5 + 0.5 * reg_p["watch"])
        elif prox < -ev.MAGNET_ONSET:
            mag = 1.2 * (-prox - ev.MAGNET_ONSET) / (1.0 - ev.MAGNET_ONSET)
        base = 0.35
        dev = abs(m.consensus_gap()) / max(1e-6, m.sigma)
        self._contra = 0.6 * max(0.0, dev - 0.4)
        base += self._contra
        tot = base + herd + t_do + mag
        return tot, base, herd, t_do, mag

    def step(self, m: "StockMarket", dt: float) -> None:
        if m.phase == "CLOSED":
            return
        rng = self.rng
        self._sig20 = m.sigma * math.sqrt(20.0)
        if m.phase == "CONTINUOUS":
            a = math.exp(-dt / BIAS_TAU_SEC)
            self._gap_ewma = a * self._gap_ewma + (1.0 - a) * m.consensus_gap()
            self._track_trust(m)
        self._expire(m)
        if m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
            self._auction_orders(m, dt)
            return
        if m.phase == "PRE_OPEN":
            return
        if m.phase == "CLOSE_AUCTION":
            n = poisson(rng, self.base_rate * ev.CLOSE_AUCTION_RETAIL_RATE * dt)
            for _ in range(n):
                self._decide(m, "base", close_auction=True)
            return
        if not self._dip_done:
            self._dip_done = True
            self._dip_bids(m)
        self._scan_levels(m)
        self._run_reactions(m)
        self._adversarial_step(m, dt)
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
        """Opening call auction: retail orders around the expected open; 超短/排板抢跑 act aggressively."""
        rng = self.rng
        lam = self.base_rate * 0.25 * dt * (1.0 + 0.5 * (m.attention - 1.0))
        exp_open = m.auction_anchor_c()
        for _ in range(poisson(rng, lam)):
            side = BUY if rng.random() < 0.5 + 0.15 * math.tanh(30 * (exp_open / m.prev_close - 1)) else SELL
            px = exp_open * math.exp(rng.gauss(0.0, 0.25 * m.sigma)) + (side * 0.001 * exp_open)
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
        prefer: tuple[int, ...] = ()
        large_bias = 0.0
        if kind == "base":
            contra_w = self._contra
            if rng.random() < contra_w / (0.35 + contra_w):
                # 逆势（抄底/止盈）：方向与偏离相反，几乎全是挂单；大账户为主 [JSZZ-2025]
                side = SELL if m.consensus_gap() > 0 else BUY
                urgency = 0.03
                large_bias = 0.7
                prefer = (T_DIP, T_T)
            else:
                # 流动性需求：方向随潜在流动性倾斜（价格低于共识时潜在买家更多）[DONIER-2015]
                scale = max(2.0 / max(1.0, m.mid_c()), 0.1 * m.sigma)
                gap_z = m.consensus_gap() / scale
                pb = 0.5 + 0.06 * math.tanh(m.attention - 1.0) - ev.LATENT_FLOW_TILT * math.tanh(gap_z)
                pb -= ev.LATENT_FLOW_TILT * math.tanh(self._gap_ewma / scale)
                side = BUY if rng.random() < pb else SELL
                bid, ask = m.book.best_bid(), m.book.best_ask()
                one_tick = bid is not None and ask is not None and ask - bid == 1 and m.tick_bps() > 4.0
                urgency = 0.5 if one_tick else 0.35
        elif kind == "herd":
            # 跟风：受狼来了信任度影响；信任度低时冲高反而偏卖
            pb = 0.5 + 0.25 * self.trust * math.tanh(r5 / max(1e-6, sig5))
            side = BUY if rng.random() < pb else SELL
            urgency = 0.6
            prefer = (T_SHORT, T_MOM, T_SCALP)
        elif kind == "T":
            # 高抛低吸：挂在离现价有一段距离的位置，等冲高或回落时成交
            side = SELL if p_mid > ref else BUY
            prefer = (T_T,)
            if not close_auction and m.phase == "CONTINUOUS":
                off = rng.uniform(0.5, 1.5) * sig5 * p_mid
                px = int(round(p_mid + off)) if side == SELL else int(round(p_mid - off))
                bid, ask = m.book.best_bid(), m.book.best_ask()
                if side == SELL and bid is not None:
                    px = max(px, bid + 1)
                if side == BUY and ask is not None:
                    px = min(px, ask - 1)
                self._place(m, side, clip_price(m, side, px), kind, passive=True, prefer=prefer)
                return
            urgency = 0.05
        else:
            side = BUY if prox > 0 else SELL
            if prox < 0 and rng.random() < 0.4:
                side = BUY                      # 跌停附近也有抄底资金
            urgency = 0.85
            prefer = (T_SHORT, T_MOM) if side == BUY else ()
        if close_auction:
            urgency = 0.0
        self._place(m, side, None, kind, passive=rng.random() > urgency, prefer=prefer, large_bias=large_bias)

    def _place(self, m: "StockMarket", side: int, px: Optional[int], kind: str, passive: bool,
               prefer: tuple[int, ...] = (), large_bias: float = 0.0) -> None:
        rng = self.rng
        board = m.spec.board
        lot = lot_of(board)
        bid, ask = m.book.best_bid(), m.book.best_ask()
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
        p_cny = p * m.fx_rate
        if side == BUY:
            amt = rng.lognormvariate(math.log(self.mean_amt / 1.38), 0.8)
            i = self._pick(prefer, need_cash=max(lot * p_cny, 1.0) * 1.003 + 5, large_bias=large_bias)
            if i < 0:
                return
            if self.large[i]:
                amt *= 3.0
            free = self.cash[i] - self.fcash[i] - 6.0
            amt = min(amt, free / self.scale * (0.3 + 0.7 * rng.random()))
            q = round_lots(board, amt / max(0.01, p_cny))
            if q <= 0:
                q = lot if free >= lot * p_cny * 1.001 else 0
            if q <= 0:
                return
            if kind == "T":
                if self.old[i] <= 0:
                    return
                q = min(q, max(lot, round_lots(board, self.old[i] / self.scale * 0.5)))
        else:
            if m.sealed_up() and rng.random() < self._seal_hold_prob(m):
                return                          # 封单坚决：持有人等明天溢价
            i = self._pick(prefer, need_shares=True, px=p_cny, large_bias=large_bias)
            if i < 0:
                return
            s = self.old[i] - self.frz[i]
            s_one = self._rep(board, s)
            if kind == "T":
                q = round_lots(board, s_one * (0.15 + 0.25 * rng.random()))
            else:
                val = rng.lognormvariate(math.log(self.mean_amt / 1.38), 0.8) * (3.0 if self.large[i] else 1.0)
                q = s_one if (s_one * p_cny <= val or rng.random() < 0.08) else round_lots(board, val / max(0.01, p_cny))
            q = min(q, s)
            if q <= 0:
                q = s if s < lot else 0
            if q <= 0:
                return
        owner = f"R{i}"
        r = m.submit(self, owner, "R", side, "LIMIT", px, q, kind)
        o = r.get("order") if r.get("ok") else None
        if o is not None and o.rem > 0 and o.oid in m.book.orders:
            life = rng.expovariate(1.0 / 3600.0) if kind != "T" else rng.expovariate(1.0 / 1500.0)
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

    def _p_best(self, m: "StockMarket") -> float:
        """Share of passive orders joining the best quote.  Large-tick stocks (5-min σ ≈ 1–2 ticks)
        queue at the touch; small-tick stocks spread over many price levels (placement density
        decays away from the best, [BMP-2002])."""
        sig5_ticks = m.mid_c() * m.sigma * math.sqrt(300.0 / 14400.0)
        return min(0.42, max(0.08, 0.42 * math.sqrt(2.0 / max(2.0, sig5_ticks))))

    def _passive_raw(self, m: "StockMarket", side: int, bid: Optional[int], ask: Optional[int]) -> int:
        rng = self.rng
        mid = m.mid_c()
        cen = m.centre_c()
        gap = max(1.0, 2.0 * m.calib_h0())
        hole = bid is None or ask is None or (ask - bid) > 6 * gap
        p_best = self._p_best(m)
        if side == BUY:
            best = bid if bid is not None else int(cen - gap)
            if hole and best < cen - 3 * gap:
                return int(cen - rng.uniform(0.5, 2.0) * gap)
            if ask is not None and bid is not None and ask - bid > 1 and rng.random() < 0.15:
                return bid + rng.randrange(1, ask - bid)
            x = rng.random()
            if x < p_best:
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
        if x < p_best:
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
            if st == 1:
                px = clip_price(m, BUY, m.book.best_bid() or m.mid_c())
                q = round_lots(board, min((self.cash[i] - self.fcash[i] - 6.0) / self.scale / (px / 100.0),
                                          self.old[i] / self.scale * 0.6 + 100))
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

    # diagnostics (offline only) ------------------------------------------------------
    def type_summary(self, price: float) -> dict:
        out = {}
        for t in range(len(TYPE_CN)):
            idx = [i for i in self._by_type[t] if self.old[i] + self.new[i] > 0]
            sh = sum(self.old[i] + self.new[i] for i in idx)
            prof = sum(1 for i in idx if self.cost[i] <= price)
            out[TYPE_CN[t]] = {"accounts": len(self._by_type[t]), "holders": len(idx), "shares": sh,
                              "profit_pct": round(prof / max(1, len(idx)) * 100, 1)}
        return out
