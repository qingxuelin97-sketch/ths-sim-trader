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
    # sustain limit (independent timers for limit-up and limit-down)
    sustain_up_since: Optional[float] = None
    sustain_dn_since: Optional[float] = None
    # wash trade / self-trade attempts
    self_trade_qty: int = 0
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
        self.abn_days: dict[str, list[int]] = {}       # sym -> day indices of abnormal-vol announcements
        self.limit_streak: dict[str, int] = {}         # sym -> consecutive limit-up days
        self.stock_tier: dict[str, dict[str, Any]] = {}  # sym -> {level 0..5, until_day, reason, margin_banned, daily_buy_cap, threshold_mult, suspend_until}
        self.alerts: deque = deque(maxlen=300)         # intraday 异动 (短线精灵)
        self.enabled = True
        self._last_alert: dict[tuple[str, str], float] = {}
        self._open_case: dict[tuple[str, str, str], dict] = {}
        self._hft: set = set()

    # ------------------------------------------------------------- helpers
    def stock_tier_info(self, sym: str) -> dict[str, Any]:
        info = self.stock_tier.get(sym)
        if not info or self.eng.day_index > info.get("until_day", -1):
            return {"level": 0, "cn": "正常监管", "until_day": -1, "reason": "", "margin_banned": False,
                    "daily_buy_cap": None, "threshold_mult": 1.0, "suspend_until": -1}
        return info

    def stock_tier_level(self, sym: str) -> int:
        return int(self.stock_tier_info(sym)["level"])

    def is_stock_suspended(self, sym: str) -> bool:
        info = self.stock_tier.get(sym)
        return bool(info and self.eng.day_index <= info.get("suspend_until", -1))

    def hft_stats(self, owner: str = "U") -> tuple[int, int]:
        """Return (day_orders, rate_1s) aggregated across all markets for owner."""
        day_tot = 0
        sec_tot = 0
        now = self.eng.t
        for (o, _), a in self.mon.items():
            if o == owner:
                day_tot += a.day_count
                sec_tot += sum(1 for ts in a.sec_counts if ts >= now - 1.0)
        return day_tot, sec_tot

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

    def sensitivity(self, owner: str, sym: Optional[str] = None) -> float:
        s = 0.8 if self.level_of(owner) >= 2 else 1.0
        if sym is not None:
            s *= float(self.stock_tier_info(sym).get("threshold_mult", 1.0))
        return s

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
        # Level 5 stock liquidity cap (极端炒作单户限买)
        tier = self.stock_tier_info(m.sym)
        cap = tier.get("daily_buy_cap")
        if cap and side == BUY and cls != "R":
            mon = self._m(owner, m.sym)
            if mon.st_buy_today + qty > cap:
                return f"该股处于重点流动性管制（Lv.{tier['level']}），单账户当日买入不得超过{cap // 10000}万股"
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
        if (m.spec.board == "ST" or self.stock_tier_info(m.sym).get("daily_buy_cap")) and o.side == BUY:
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
        s = self.sensitivity(o.owner, m.sym)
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
        if (m.spec.board == "ST" or self.stock_tier_info(m.sym).get("daily_buy_cap")) and o.side == BUY and o.rem > 0:
            mon.st_buy_today = max(0, mon.st_buy_today - o.rem)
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

    def on_stp(self, m: "StockMarket", o: Order) -> None:
        """Self-trade prevention hook: monitor repeated wash-trade attempts."""
        if not self.enabled or not self.monitored(o.owner):
            return
        mon = self._m(o.owner, m.sym)
        mon.self_trade_qty += o.rem
        s = self.sensitivity(o.owner)
        if mon.self_trade_qty >= ev.LARGE_QTY * 0.2 * s and m.volume > 0:
            if mon.self_trade_qty / max(1, m.volume) >= ev.WASH_DAY_SHARE * s:
                self._case(m, o.owner, "自买自卖/对倒嫌疑",
                           f"当日同账户触发防自成交{mon.self_trade_qty // 100}手（占市场成交"
                           f"{mon.self_trade_qty / max(1, m.volume):.0%}）", "SSE-STAR-MON 第三十三条")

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
        # 维持涨跌停：分别独立维护涨停与跌停计时，避免互相清空
        for lim, side, attr in ((m.up, BUY, "sustain_up_since"), (m.dn, SELL, "sustain_dn_since")):
            at_limit = (side == BUY and m.sealed_up()) or (side == SELL and m.sealed_dn())
            tot = m.book.qty_at(side, lim) if at_limit else 0
            if tot <= 0:
                for mon in self._by_sym.get(m.sym, ()):
                    setattr(mon, attr, None)
                continue
            owners = {o.owner for o in m.book.levels[side].get(lim, ()) if self.monitored(o.owner)}
            for mon in self._by_sym.get(m.sym, ()):
                if mon.owner not in owners:
                    setattr(mon, attr, None)
            for owner in owners:
                mon = self._m(owner, m.sym)
                own = m.book.owner_qty_at(side, lim, owner)
                s = self.sensitivity(owner)
                if self._huge(own, own * lim / 100.0, s) and own / tot >= ev.HIGH_SHARE * s:
                    since = getattr(mon, attr)
                    if since is None:
                        setattr(mon, attr, m.t)
                    elif m.t - since >= ev.SUSTAIN_LIMIT_SEC:
                        self._case(m, owner, "维持涨跌幅限制价格",
                                   f"涨跌停价剩余申报{own // 100}手（占{own / tot:.0%}）持续超过10分钟",
                                   "SSE-STAR-MON 第三十条")
                        setattr(mon, attr, m.t)
                else:
                    setattr(mon, attr, None)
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
    def deviation_radar(self, m: "StockMarket") -> dict[str, Any]:
        """控异动雷达：公开计算该股距离 3 日异常波动 / 10 日严重异常波动红线的剩余偏离余量。"""
        board = m.spec.board
        if board == "US":
            return {"board": "US", "tier": self.stock_tier_info(m.sym), "c3": 0.0, "thr3": None,
                    "headroom_3d": None, "c10": 0.0, "headroom_10d": None, "streak": 0}
        h = self.dev_hist.get(m.sym, [])
        thr3 = ev.ABNORMAL_3D.get(board, 0.20)
        c2 = sum(h[-2:]) if len(h) >= 2 else sum(h)
        c9 = sum(h[-9:]) if len(h) >= 9 else sum(h)
        today_ret = m.last_or_prev() / m.prev_close - 1.0
        est_c3 = c2 + today_ret
        est_c10 = c9 + today_ret
        return {
            "board": board,
            "tier": self.stock_tier_info(m.sym),
            "c3": round(est_c3 * 100, 2),
            "thr3": round(thr3 * 100, 1),
            "headroom_3d": round((thr3 - abs(est_c3)) * 100, 2),
            "c10": round(est_c10 * 100, 2),
            "headroom_10d": round((ev.SEVERE_10D_UP - est_c10) * 100, 2),
            "streak": self.limit_streak.get(m.sym, 0),
        }

    def end_of_day(self, m: "StockMarket", bench_ret: float) -> Optional[dict]:
        """Five-level dynamic stock surveillance & liquidity control at the close."""
        board = m.spec.board
        if board == "US":
            return None
        ret = m.last_or_prev() / m.prev_close - 1.0
        dev = ret - bench_ret
        h = self.dev_hist.setdefault(m.sym, [])
        h.append(dev)
        if len(h) > 40:
            del h[0]
        # Track consecutive limit-up days
        lim_pct = R.LIMIT_PCT.get(board, 0.10)
        if ret >= lim_pct - 0.004:
            self.limit_streak[m.sym] = self.limit_streak.get(m.sym, 0) + 1
        else:
            self.limit_streak[m.sym] = 0
        streak = self.limit_streak[m.sym]
        ann = None
        thr3 = ev.ABNORMAL_3D.get(board, 0.20)
        c3 = sum(h[-3:])
        c5 = sum(h[-5:])
        c7 = sum(h[-7:])
        c10 = sum(h[-10:])
        c30 = sum(h[-30:])
        day = self.eng.day_index
        abn_list = [d for d in self.abn_days.get(m.sym, []) if day - d <= 15]
        cur_tier = self.stock_tier_level(m.sym)

        severe = (c10 >= ev.SEVERE_10D_UP or c10 <= ev.SEVERE_10D_DN or
                  c30 >= ev.SEVERE_30D_UP or c30 <= ev.SEVERE_30D_DN or streak >= 6)
        if severe:
            # Level 4 (强制停牌核查 1-3 日) or Level 5 (复牌后依然极端暴涨 -> 单户限买流动性管制)
            if cur_tier >= 4:
                self.stock_tier[m.sym] = {
                    "level": 5, "cn": "Lv.5 流动性管制(限买)", "until_day": day + 10,
                    "reason": "停牌核查复牌后仍持续异常暴涨",
                    "margin_banned": True, "daily_buy_cap": 300_000, "threshold_mult": 0.60, "suspend_until": -1,
                }
                ann = {"kind": "重点流动性管制", "level": 5,
                       "detail": f"该股复牌后仍极端异动，实施单账户单日限买30万股、暂停新增融资买入，监控阈值收紧至60%",
                       "suspend": False}
            else:
                susp_days = 2 if streak >= 7 or c10 >= 1.2 else 1
                self.stock_tier[m.sym] = {
                    "level": 4, "cn": f"Lv.4 停牌核查({susp_days}日)", "until_day": day + 12,
                    "reason": f"10日累计偏离{c10:+.1%}/连板{streak}日",
                    "margin_banned": True, "daily_buy_cap": None, "threshold_mult": 0.65,
                    "suspend_until": day + susp_days,
                }
                ann = {"kind": "严重异常波动", "level": 4,
                       "detail": f"10日累计偏离{c10:+.1%}，30日累计偏离{c30:+.1%}；公司停牌核查{susp_days}个交易日，停牌期间配资利息照计",
                       "suspend": True, "suspend_days": susp_days}
            h.clear()
        elif (c7 >= thr3 * 2.4 or streak >= 4) and cur_tier < 3:
            # Level 3: 监管问询函 + 风险澄清公告（直接打击投机共识）
            self.stock_tier[m.sym] = {
                "level": 3, "cn": "Lv.3 问询函/风险澄清", "until_day": day + 10,
                "reason": f"连续强势异动（连板{streak}日/7日偏离{c7:+.1%}）",
                "margin_banned": True, "daily_buy_cap": None, "threshold_mult": 0.65, "suspend_until": -1,
            }
            ann = {"kind": "监管问询及风险澄清", "level": 3,
                   "detail": f"交易所下发关注函，公司澄清不存在应披露未披露重大事项、短期估值显著偏离行业（暂停新增融资买入，监控收紧至65%）",
                   "suspend": False, "belief_shock": -1.5}
        elif abs(c3) >= thr3:
            abn_list.append(day)
            self.abn_days[m.sym] = abn_list
            if len(abn_list) >= 2 or abs(c5) >= thr3 * 1.75:
                # Level 2: 列入重点监控证券（小黑屋 10 日 + 禁融资 + 监控阈值 70%）
                self.stock_tier[m.sym] = {
                    "level": 2, "cn": "Lv.2 重点监控证券(小黑屋)", "until_day": day + 10,
                    "reason": f"短期内第{len(abn_list)}次触发异常波动（3日偏离{c3:+.1%}）",
                    "margin_banned": True, "daily_buy_cap": None, "threshold_mult": 0.70, "suspend_until": -1,
                }
                ann = {"kind": "列入重点监控证券", "level": 2,
                       "detail": f"短期内反复异常波动（3日偏离{c3:+.1%}），列入重点监控证券10个交易日：全市场异常监控收紧至70%、暂停新增融资买入",
                       "suspend": False}
            else:
                # Level 1: 异常波动公告 + 公开龙虎榜
                if cur_tier < 1:
                    self.stock_tier[m.sym] = {
                        "level": 1, "cn": "Lv.1 异常波动公告", "until_day": day + 5,
                        "reason": f"3日累计偏离{c3:+.1%}",
                        "margin_banned": False, "daily_buy_cap": None, "threshold_mult": 0.90, "suspend_until": -1,
                    }
                ann = {"kind": "异常波动", "level": 1,
                       "detail": f"连续3个交易日收盘价涨跌幅偏离值累计{c3:+.1%}（阈值±{thr3:.0%}），公告前五营业部买卖金额",
                       "suspend": False}
            del h[-3:]
        if ann:
            ann.update({"day": day, "date": m.date, "symbol": m.sym, "name": m.spec.name})
            self.announcements.append(ann)
        return ann

    def new_day(self) -> None:
        self._last_alert = {}
        for mon in self.mon.values():
            mon.limit_episodes = 0
            mon.limit_order_qty = 0
            mon.limit_cancel_qty = 0
            mon.sustain_up_since = None
            mon.sustain_dn_since = None
            mon.self_trade_qty = 0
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
