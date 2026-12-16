"""Exchange surveillance applied identically to counterparties and the user.

Three layers:
  1. Account behaviour (every non-retail account incl. the user, per stock):
     虚假申报 (spoofing, top-5 and at limit price), 拉抬打压 (3-minute pump/dump),
     维持涨跌停 (sustaining a limit price), 开盘/收盘集合竞价异常, and the 2025
     programmatic-trading thresholds (300/s, 20000/day).
     Every standard requires *all* of its conditions at once (the exchanges'
     "同时存在下列情形"), so ordinary trading is never flagged; an account
     already under 重点监控 is checked against 80% of the thresholds,
     mirroring 第十八条 ("接近指标且反复多次").
  2. Graded measures per account (口头警示 → 书面警示 → 列为重点监控 →
     限制账户交易 for that stock), escalating only on repeat cases within a
     rolling 20-trading-day window ([SSE-STAR-MON] 第三十七、三十八条).
  3. Stock level at the close: 异常波动 (3-day cumulative close deviation) and
     严重异常波动 (10-day / 30-day) → public announcement, attention spike,
     and suspension for verification (停牌核查) after a severe case.
Plus pre-trade rules: ST daily buy cap (50万股) and trading restrictions.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .book import BUY, SELL, Fill, Order

if TYPE_CHECKING:
    from .engine import SimEngine
    from .market import StockMarket

MONITORED = ("U", "H", "I", "Q", "G")
WINDOW_DAYS = 20


@dataclass
class AcctMon:
    owner: str
    sym: str
    # spoofing (continuous, top-5)
    spoof_episodes: deque = field(default_factory=lambda: deque(maxlen=200))   # times
    orders_win: deque = field(default_factory=lambda: deque(maxlen=4000))      # (t, qty)
    cancels_win: deque = field(default_factory=lambda: deque(maxlen=4000))     # (t, qty)
    # at limit price
    limit_episodes: int = 0
    limit_order_qty: int = 0
    limit_cancel_qty: int = 0
    # pump / dump: (t, side, qty, price, amount)
    fills: deque = field(default_factory=lambda: deque(maxlen=4000))
    # sustain limit
    sustain_since: Optional[float] = None
    # auctions
    auction_qty: dict = field(default_factory=lambda: {BUY: 0, SELL: 0})
    close_qty: dict = field(default_factory=lambda: {BUY: 0, SELL: 0})
    # programmatic
    sec_counts: deque = field(default_factory=lambda: deque(maxlen=1000))
    day_count: int = 0
    instant_cancels: int = 0
    st_buy_today: int = 0
    flagged: set = field(default_factory=set)        # kinds already flagged today


class Regulator:
    def __init__(self, engine: "SimEngine") -> None:
        self.eng = engine
        self.mon: dict[tuple[str, str], AcctMon] = {}
        self._by_sym: dict[str, list[AcctMon]] = {}
        self.cases: list[dict[str, Any]] = []          # every surveillance case
        self.ledger: dict[str, list[int]] = {}         # owner -> list of day indexes with cases
        self.restrict: dict[tuple[str, str], int] = {} # (owner, sym) -> restricted until day (inclusive)
        self.announcements: list[dict[str, Any]] = []
        self.dev_hist: dict[str, list[float]] = {}     # sym -> daily close deviations
        self.alerts: deque = deque(maxlen=300)         # intraday 异动 (短线精灵)
        self.enabled = True
        self._last_alert: dict[tuple[str, str], float] = {}
        self._open_case: dict[tuple[str, str, str], dict] = {}
        self._hft: set = set()

    # ------------------------------------------------------------- helpers
    def _m(self, owner: str, sym: str) -> AcctMon:
        k = (owner, sym)
        x = self.mon.get(k)
        if x is None:
            x = AcctMon(owner, sym)
            self.mon[k] = x
            self._by_sym.setdefault(sym, []).append(x)
        return x

    @staticmethod
    def monitored(owner: str) -> bool:
        return owner[:1] in MONITORED

    def level_of(self, owner: str) -> int:
        """Current measure level (-1 none, 0 口头警示 … 3 限制账户交易)."""
        days = self.ledger.get(owner, [])
        d0 = self.eng.day_index - WINDOW_DAYS
        n = sum(1 for d in days if d > d0)
        return min(3, n - 1) if n > 0 else -1

    def sensitivity(self, owner: str) -> float:
        return 0.8 if self.level_of(owner) >= 2 else 1.0

    def is_restricted(self, owner: str, sym: str) -> Optional[int]:
        until = self.restrict.get((owner, sym))
        if until is not None and self.eng.day_index <= until:
            return until
        return None

    # -------------------------------------------------------- pre-trade rules
    def pre_trade(self, m: "StockMarket", owner: str, cls: str, side: int, qty: int) -> Optional[str]:
        until = self.is_restricted(owner, m.sym)
        if until is not None:
            return f"账户因异常交易被采取限制交易措施，第{until + 1}个交易日前不得交易该股票"
        if cls == "G" and side == SELL:
            r = self.holder_sale_check(m, owner, qty)
            if r:
                return r
        if m.spec.board == "ST" and side == BUY and cls != "R":
            mon = self._m(owner, m.sym)
            if mon.st_buy_today + qty > ev.ST_DAILY_BUY_CAP:
                return f"风险警示股票单账户当日累计买入不得超过{ev.ST_DAILY_BUY_CAP // 10000}万股"
        return None

    @staticmethod
    def holder_sale_check(m: "StockMarket", owner: str, qty: int) -> Optional[str]:
        """股东减持合规 [JIANCHI-2024]: 预披露、3 个月 1% 上限、控股股东破发/破净/分红不达标禁减."""
        ag = next((a for a in m.agents if getattr(a, "aid", None) == owner), None)
        if ag is None:
            return None
        if hasattr(ag, "may_sell_today"):
            r = ag.may_sell_today(m)
            if r:
                return f"大股东减持不合规：{r}"
            if ag.window_sold(m.day_index) + qty > ag.window_cap():
                return "大股东集中竞价减持超过任意连续3个月总股本1%的上限"
        elif getattr(ag, "info", {}).get("pre_ipo"):
            if ag.window_sold(m.day_index) + qty > ag.window_cap():
                return "首发前股份集中竞价减持超过任意连续3个月总股本1%的上限"
        return None

    # ------------------------------------------------------------- event hooks
    def on_order(self, m: "StockMarket", o: Order, otype: str) -> None:
        if not self.enabled or not self.monitored(o.owner):
            return
        mon = self._m(o.owner, m.sym)
        t = m.t
        mon.day_count += 1
        mon.sec_counts.append(t)
        if m.spec.board == "ST" and o.side == BUY:
            mon.st_buy_today += o.qty
        if m.phase == "CONTINUOUS":
            mon.orders_win.append((t, o.qty))
            if o.price == m.up or o.price == m.dn:
                mon.limit_order_qty += o.qty
        self._check_rate(m, mon)

    def after_rest(self, m: "StockMarket", o: Order) -> None:
        """Called once an order rests in the book (spoof size conditions)."""
        if not self.enabled or not self.monitored(o.owner) or m.phase != "CONTINUOUS":
            return
        notional = o.rem * o.price / 100.0
        if o.rem < 0.03 * ev.HUGE_QTY and notional < 0.03 * ev.HUGE_AMT:
            return                      # far too small to make the account's resting size "巨大"
        mon = self._m(o.owner, m.sym)
        s = self.sensitivity(o.owner)
        side = o.side
        if o.price in (m.up, m.dn):
            own = m.book.owner_qty_at(side, o.price, o.owner)
            tot = m.book.qty_at(side, o.price)
            if self._huge(own, own * o.price / 100.0, s) and tot > 0 and own / tot >= ev.HIGH_SHARE * s:
                mon.limit_episodes += 1
            return
        top = m.book.depth(side, 5)
        prices = {p for p, _, _ in top}
        if o.price not in prices:
            return
        own = sum(m.book.owner_qty_at(side, p, o.owner) for p in prices)
        tot = sum(q for _, q, _ in top)
        amt = own * o.price / 100.0
        if self._huge(own, amt, s) and tot > 0 and own / tot >= ev.HIGH_SHARE * s:
            mon.spoof_episodes.append(m.t)

    def on_cancel(self, m: "StockMarket", o: Order) -> None:
        if not self.enabled or not self.monitored(o.owner):
            return
        mon = self._m(o.owner, m.sym)
        t = m.t
        mon.day_count += 1
        mon.sec_counts.append(t)
        if t - o.ts < 1.0:
            mon.instant_cancels += 1
        if m.phase == "CONTINUOUS":
            mon.cancels_win.append((t, o.rem))
            if o.price in (m.up, m.dn):
                mon.limit_cancel_qty += o.rem
                if (mon.limit_episodes >= 2 and mon.limit_order_qty > 0
                        and mon.limit_cancel_qty / mon.limit_order_qty >= ev.CANCEL_RATIO_SPOOF):
                    self._case(m, o.owner, "涨跌停价虚假申报",
                               f"以涨跌停价大额申报{mon.limit_episodes}次后撤单，累计撤单占比"
                               f"{mon.limit_cancel_qty / mon.limit_order_qty:.0%}", "SSE-STAR-MON 第二十四条")
            self._check_spoof(m, mon)
        self._check_rate(m, mon)

    def on_fill(self, m: "StockMarket", f: Fill) -> None:
        if not self.enabled:
            return
        for o, side in ((f.buy, BUY), (f.sell, SELL)):
            if not self.monitored(o.owner):
                continue
            mon = self._m(o.owner, m.sym)
            amt = f.price / 100.0 * f.qty
            if m.phase == "CONTINUOUS":
                # 拉抬打压 concerns the account's own *aggressive* orders (申报成交推动价格)
                if f.aggressor == side:
                    mon.fills.append((m.t, side, f.qty, f.price, amt))
                    self._check_pump(m, mon, side)
            elif m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "PRE_OPEN"):
                mon.auction_qty[side] += f.qty
            elif m.phase in ("CLOSE_AUCTION", "CLOSED"):
                mon.close_qty[side] += f.qty

    def on_step(self, m: "StockMarket") -> None:
        if not self.enabled or m.phase != "CONTINUOUS":
            return
        # 维持涨跌停：处于涨跌停、单账户剩余申报巨大且占比较高，持续 10 分钟
        for lim, side in ((m.up, BUY), (m.dn, SELL)):
            at_limit = (side == BUY and m.sealed_up()) or (side == SELL and m.sealed_dn())
            tot = m.book.qty_at(side, lim) if at_limit else 0
            if tot <= 0:
                for mon in self._by_sym.get(m.sym, ()):
                    mon.sustain_since = None
                continue
            owners = {o.owner for o in m.book.levels[side].get(lim, ()) if self.monitored(o.owner)}
            for owner in owners:
                mon = self._m(owner, m.sym)
                own = m.book.owner_qty_at(side, lim, owner)
                s = self.sensitivity(owner)
                if self._huge(own, own * lim / 100.0, s) and own / tot >= ev.HIGH_SHARE * s:
                    if mon.sustain_since is None:
                        mon.sustain_since = m.t
                    elif m.t - mon.sustain_since >= ev.SUSTAIN_LIMIT_SEC:
                        self._case(m, owner, "维持涨跌幅限制价格",
                                   f"涨跌停价剩余申报{own // 100}手（占{own / tot:.0%}）持续超过10分钟",
                                   "SSE-STAR-MON 第三十条")
                        mon.sustain_since = m.t
                else:
                    mon.sustain_since = None
        self._intraday_alerts(m)

    # --------------------------------------------------------------- checks
    @staticmethod
    def _huge(qty: int, amt: float, s: float = 1.0) -> bool:
        return qty >= ev.HUGE_QTY * s or amt >= ev.HUGE_AMT * s

    @staticmethod
    def _large(qty: int, amt: float, s: float = 1.0) -> bool:
        return qty >= ev.LARGE_QTY * s or amt >= ev.LARGE_AMT * s

    def _check_spoof(self, m: "StockMarket", mon: AcctMon) -> None:
        t = m.t
        win = 1800.0
        eps = [x for x in mon.spoof_episodes if t - x <= win]
        if len(eps) < 3:
            return
        o_q = sum(q for tt, q in mon.orders_win if t - tt <= win)
        c_q = sum(q for tt, q in mon.cancels_win if t - tt <= win)
        if o_q > 0 and c_q / o_q >= ev.CANCEL_RATIO_SPOOF:
            self._case(m, mon.owner, "虚假申报",
                       f"30分钟内{len(eps)}次在最优5档大额申报（剩余申报巨大且占同向5档30%以上），"
                       f"累计撤单占比{c_q / o_q:.0%}", "SSE-STAR-MON 第二十三条")
            mon.spoof_episodes.clear()

    def _check_pump(self, m: "StockMarket", mon: AcctMon, side: int) -> None:
        t = m.t
        w = ev.PUMP_WINDOW_SEC
        fs = [x for x in mon.fills if t - x[0] <= w and x[1] == side]
        if len(fs) < 2:
            return
        q = sum(x[2] for x in fs)
        a = sum(x[4] for x in fs)
        s = self.sensitivity(mon.owner)
        if not self._large(q, a, s):
            return
        mkt_q = max(1, m.volume_over(w))
        if q / mkt_q < ev.HIGH_SHARE * s:
            return
        p0, p1 = fs[0][3], fs[-1][3]
        trend = (p1 > p0) if side == BUY else (p1 < p0)
        if not trend:
            return
        ref = None
        for tt, mid in m.mid_hist:
            if t - tt <= w:
                ref = mid
                break
        if ref is None or ref <= 0:
            return
        move = (m.mid_c() - ref) / ref
        thr = R.pump_move_threshold(m.spec.board) * s
        if (side == BUY and move >= thr) or (side == SELL and move <= -thr):
            kind = "拉抬股价" if side == BUY else "打压股价"
            self._case(m, mon.owner, kind,
                       f"3分钟内{'买入' if side == BUY else '卖出'}成交{q // 100}手（{a / 1e4:.0f}万元，占期间"
                       f"{q / mkt_q:.0%}），股价{'上涨' if side == BUY else '下跌'}{abs(move):.1%}",
                       "SSE-STAR-MON 第二十七条")
            mon.fills.clear()

    def _check_rate(self, m: "StockMarket", mon: AcctMon) -> None:
        t = m.t
        while mon.sec_counts and t - mon.sec_counts[0] > 1.0:
            mon.sec_counts.popleft()
        if len(mon.sec_counts) >= ev.HFT_PER_SEC:
            self._case(m, mon.owner, "瞬时申报速率异常",
                       f"1秒内申报+撤单{len(mon.sec_counts)}笔（≥300笔认定高频交易）", "程序化交易管理实施细则",
                       escalate=False)
        if mon.day_count >= ev.HFT_PER_DAY and (mon.owner, mon.sym) not in self._hft:
            self._hft.add((mon.owner, mon.sym))         # 认定一次，持续适用差异化监管
            self._case(m, mon.owner, "高频交易认定",
                       f"全日申报+撤单{mon.day_count}笔（≥20000笔认定高频交易），适用差异化监管",
                       "程序化交易管理实施细则", escalate=False)

    def auction_checks(self, m: "StockMarket", which: str) -> None:
        """Run after the opening (which='open') or closing ('close') call auction."""
        if not self.enabled:
            return
        total = max(1, m.volume if which == "open" else m.bars[240]["v"] if m.bars[240] else 1)
        if which == "open":
            ref = m.prev_close
            px = m.open or ref
            thr = R.open_auction_move_threshold(m.spec.board)
        else:
            ref = m.close_ref or m.prev_close
            px = m.last_or_prev()
            thr = R.close_auction_move_threshold(m.spec.board)
        move = (px - ref) / ref
        for (owner, sym), mon in self.mon.items():
            if sym != m.sym:
                continue
            qd = mon.auction_qty if which == "open" else mon.close_qty
            for side in (BUY, SELL):
                q = qd[side]
                if q <= 0:
                    continue
                s = self.sensitivity(owner)
                a = q * px / 100.0
                if self._large(q, a, s) and q / total >= ev.HIGH_SHARE * s and \
                        ((side == BUY and move >= thr * s) or (side == SELL and move <= -thr * s)):
                    kind = ("开盘集合竞价" if which == "open" else "收盘集合竞价") + ("拉抬" if side == BUY else "打压")
                    self._case(m, owner, kind,
                               f"{'开盘' if which == 'open' else '收盘'}集合竞价成交{q // 100}手（占{q / total:.0%}），"
                               f"价格变动{move:+.1%}", "SSE-STAR-MON 第二十六/二十八条")

    # --------------------------------------------------------------- measures
    def _case(self, m: "StockMarket", owner: str, kind: str, detail: str, basis: str,
              escalate: bool = True) -> None:
        """Open a surveillance case, or fold a repeat into the open one.

        Not too rigid: the same behaviour by the same account in the same stock
        within 30 minutes is one case (its repeat counter grows) — measures
        escalate only when the behaviour recurs later ([SSE-STAR-MON] 第三十八条
        “反复、连续实施” is what aggravates).
        """
        key = (owner, m.sym)
        mon = self._m(owner, m.sym)
        if kind in mon.flagged and kind not in ("虚假申报", "涨跌停价虚假申报", "拉抬股价", "打压股价",
                                                "维持涨跌幅限制价格"):
            return
        mon.flagged.add(kind)
        ck = (owner, m.sym, kind)
        last = self._open_case.get(ck)
        if last is not None and last["day"] == self.eng.day_index and m.t - last["_t"] < 1800.0:
            last["repeat"] = last.get("repeat", 1) + 1
            last["detail"] = detail
            last["time_last"] = R.clock_str(m.t)
            return
        level = -1
        measure = "记录在案"
        if escalate:
            self.ledger.setdefault(owner, []).append(self.eng.day_index)
            level = self.level_of(owner)
            measure = ev.MEASURES[level]
            if level >= 3:
                self.restrict[key] = self.eng.day_index + 3
                measure += f"（该股票限制交易至第{self.eng.day_index + 4}个交易日）"
        case = {
            "id": len(self.cases) + 1, "day": self.eng.day_index, "date": m.date, "time": R.clock_str(m.t),
            "owner": owner, "owner_cls": owner[:1], "symbol": m.sym, "name": m.spec.name,
            "kind": kind, "detail": detail, "basis": basis, "level": level, "measure": measure,
            "repeat": 1, "_t": m.t,
        }
        self._open_case[ck] = case
        self.cases.append(case)
        self.eng.on_regulatory_case(case)
        for a in m.agents:
            if getattr(a, "aid", None) == owner and level >= 0:
                a.on_measure(level, kind)

    # ------------------------------------------------------------ stock level
    def end_of_day(self, m: "StockMarket", bench_ret: float) -> Optional[dict]:
        """Close-price deviation monitoring; returns an announcement if triggered."""
        ret = m.last_or_prev() / m.prev_close - 1.0
        dev = ret - bench_ret
        h = self.dev_hist.setdefault(m.sym, [])
        h.append(dev)
        if len(h) > 40:
            del h[0]
        ann = None
        board = m.spec.board
        thr3 = ev.ABNORMAL_3D[board]
        c3 = sum(h[-3:])
        c10 = sum(h[-10:])
        c30 = sum(h[-30:])
        severe = (c10 >= ev.SEVERE_10D_UP or c10 <= ev.SEVERE_10D_DN or
                  c30 >= ev.SEVERE_30D_UP or c30 <= ev.SEVERE_30D_DN)
        if severe:
            ann = {"kind": "严重异常波动", "detail": f"10日累计偏离{c10:+.1%}，30日累计偏离{c30:+.1%}；"
                                                  f"公司停牌核查1个交易日", "suspend": True}
            h.clear()
        elif abs(c3) >= thr3:
            ann = {"kind": "异常波动", "detail": f"连续3个交易日收盘价涨跌幅偏离值累计{c3:+.1%}"
                                              f"（阈值±{thr3:.0%}），公告前五营业部买卖金额", "suspend": False}
            del h[-3:]
        if ann:
            ann.update({"day": self.eng.day_index, "date": m.date, "symbol": m.sym, "name": m.spec.name})
            self.announcements.append(ann)
        return ann

    def new_day(self) -> None:
        self._last_alert = {}
        for mon in self.mon.values():
            mon.limit_episodes = 0
            mon.limit_order_qty = 0
            mon.limit_cancel_qty = 0
            mon.sustain_since = None
            mon.auction_qty = {BUY: 0, SELL: 0}
            mon.close_qty = {BUY: 0, SELL: 0}
            mon.day_count = 0
            mon.sec_counts.clear()
            mon.instant_cancels = 0
            mon.st_buy_today = 0
            mon.flagged = set()
            mon.spoof_episodes.clear()
            mon.orders_win.clear()
            mon.cancels_win.clear()
            mon.fills.clear()

    # ------------------------------------------------------- 短线精灵式异动提示
    def _intraday_alerts(self, m: "StockMarket") -> None:
        t = m.t
        key_rate = (m.sym, "rate")
        r5 = m.ret_over(300.0)
        thr = 0.02 if m.spec.board in ("MAIN", "ST") else 0.03
        if abs(r5) >= thr and t - self._last_alert.get(key_rate, -1e9) > 300:
            self._last_alert[key_rate] = t
            self.alerts.append({"time": R.clock_str(t), "symbol": m.sym, "name": m.spec.name,
                                "kind": "快速拉升" if r5 > 0 else "快速下跌", "value": f"{r5:+.2%}"})
        key_seal = (m.sym, "seal")
        sealed = m.sealed_up()
        prev = self._last_alert.get(key_seal, 0.0)
        if sealed and prev != 1.0:
            self._last_alert[key_seal] = 1.0
            self.alerts.append({"time": R.clock_str(t), "symbol": m.sym, "name": m.spec.name,
                                "kind": "封涨停板", "value": f"{m.up / 100:.2f}"})
        elif not sealed and prev == 1.0 and m.limit_up_touched:
            self._last_alert[key_seal] = 0.0
            m.opened_board += 1
            self.alerts.append({"time": R.clock_str(t), "symbol": m.sym, "name": m.spec.name,
                                "kind": "打开涨停板", "value": f"{m.mid_c() / 100:.2f}"})
        key_dn = (m.sym, "dn")
        sd = m.sealed_dn()
        prev_d = self._last_alert.get(key_dn, 0.0)
        if sd and prev_d != 1.0:
            self._last_alert[key_dn] = 1.0
            self.alerts.append({"time": R.clock_str(t), "symbol": m.sym, "name": m.spec.name,
                                "kind": "封跌停板", "value": f"{m.dn / 100:.2f}"})
        elif not sd and prev_d == 1.0:
            self._last_alert[key_dn] = 0.0
            self.alerts.append({"time": R.clock_str(t), "symbol": m.sym, "name": m.spec.name,
                                "kind": "打开跌停板", "value": f"{m.mid_c() / 100:.2f}"})
