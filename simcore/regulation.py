"""Exchange surveillance applied identically to counterparties and the user.

Account level (every non-retail account incl. the user, per stock):
  虚假申报 (spoofing, top-5 and at limit price), 拉抬打压 (3-minute pump/dump),
  维持涨跌停 (sustaining a limit price), 开盘/收盘集合竞价异常, 自买自卖/对倒, and the
  2025 programmatic-trading thresholds (300/s, 20000/day).  Every standard requires
  *all* of its conditions at once ("同时存在下列情形"), so ordinary trading is never
  flagged; an account already under 重点监控 is checked against 80% of the thresholds
  ([SSE-STAR-MON] 第十八条 "接近指标且反复多次").
  Measures escalate per investor within a rolling 20-trading-day window:
  口头警示 → 书面警示 → 列为重点监控账户 → 限制账户交易 ([SSE-STAR-MON] 第三十七、三十八条).

Person level (本人名下 6 个身份账户 = 关联账户, see profiles.py):
  * accounts are merged for surveillance, the ST daily buy cap and position disclosure;
  * 关联账户之间互为对手方 counts as 自买自卖/对倒;
  * 5% 举牌 and every 5% / 1% step ([SEC-LAW-2019] 第六十三条, [CSRC-OPN-19]);
  * 短线交易: a 5%+ holder's gains from buy→sell (or sell→buy) within 6 months go to
    the company (第四十四条);
  * 老鼠仓: the personal account trading a stock just before a managed product trades
    it heavily in the same direction (第五十四条).

Stock level at the close:
  异常波动 → company announcement + 3-day 龙虎榜; 严重异常波动 → 核查公告, possibly
  停牌核查, exchange 关注函, the stock is put under 重点监控 ([SSE-MKT-MON]);
  融资余额 ≥25% of float cap → 暂停融资买入, <20% → resumed ([MARGIN-2026]).
  龙虎榜 for the whole market ([LHB-RULES]) with seat-level detail for the stocks in
  full simulation.
"""
from __future__ import annotations

import datetime as _dt
import math
import random
import zlib
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .book import BUY, SELL, Fill, Order
from .profiles import OWNER_ROLE, is_user, person_of

if TYPE_CHECKING:
    from .engine import SimEngine
    from .market import StockMarket
    from .profiles import Profile

MONITORED = ("U", "H", "I", "Q", "G", "M")
WINDOW_DAYS = 20

TIER_CN = {0: "正常", 1: "异常波动", 2: "严重异常波动·重点监控", 3: "停牌核查"}

# 龙虎榜席位名（本人各身份账户在榜单上的显示名）
USER_SEATS = {
    "main_force": "本人个人账户所在营业部",
    "public_fund": "机构专用（本人管理的公募基金）",
    "etf_manager": "机构专用（本人管理的ETF）",
    "quant_manager": "本人量化产品所在营业部",
    "private_hedge": "本人私募产品所在营业部",
    "market_maker": "本人做市专用交易单元",
}


@dataclass
class AcctMon:
    owner: str
    sym: str
    spoof_episodes: deque = field(default_factory=lambda: deque(maxlen=200))
    orders_win: deque = field(default_factory=lambda: deque(maxlen=4000))
    cancels_win: deque = field(default_factory=lambda: deque(maxlen=4000))
    limit_episodes: int = 0
    limit_order_qty: int = 0
    limit_cancel_qty: int = 0
    fills: deque = field(default_factory=lambda: deque(maxlen=4000))
    sustain_up_since: Optional[float] = None
    sustain_dn_since: Optional[float] = None
    self_trade_qty: int = 0
    cross_qty: int = 0                               # 关联账户之间成交
    auction_qty: dict = field(default_factory=lambda: {BUY: 0, SELL: 0})
    close_qty: dict = field(default_factory=lambda: {BUY: 0, SELL: 0})
    instant_cancels: int = 0
    st_buy_today: int = 0
    flagged: set = field(default_factory=set)


@dataclass
class RateMon:
    """程序化交易频率：按投资者（关联账户合并）跨全部股票统计。"""
    sec: deque = field(default_factory=lambda: deque(maxlen=2000))
    day: int = 0


def _add_days(date: str, n: int) -> str:
    return (_dt.date.fromisoformat(date) + _dt.timedelta(days=n)).isoformat()


class Regulator:
    def __init__(self, engine: "SimEngine") -> None:
        self.eng = engine
        self.rng = random.Random(int(getattr(engine, "seed", 0)) + 99173)
        self.mon: dict[tuple[str, str], AcctMon] = {}
        self._by_sym: dict[str, list[AcctMon]] = {}
        self.rate: dict[str, RateMon] = {}
        self.cases: list[dict[str, Any]] = []
        self.ledger: dict[str, list[int]] = {}
        self.restrict: dict[tuple[str, str], int] = {}
        self.announcements: list[dict[str, Any]] = []
        self.dev_hist: dict[str, list[float]] = {}             # full daily deviations (10/30-day sums)
        self.since_abn: dict[str, list[float]] = {}            # deviations since the last 异常波动 (3-day sum)
        self.abn_days: dict[str, list[list[int]]] = {}       # sym -> [[day, sign], ...]
        self.limit_streak: dict[str, int] = {}
        self.stock_tier: dict[str, dict[str, Any]] = {}
        self.alerts: deque = deque(maxlen=300)
        self.enabled = True
        self._last_alert: dict[tuple[str, str], float] = {}
        self._open_case: dict[tuple[str, str, str], dict] = {}
        self._hft: set = set()
        # person level
        self.stakes: dict[str, dict[str, Any]] = {}          # sym -> 持股比例 / 举牌刻度 / 禁买卖期
        self.swing: dict[str, dict[str, Any]] = {}           # sym -> 短线交易配对
        self.front: dict[str, list[list]] = {}               # sym -> personal trades [day, t, side, qty, px]
        self.front_flag: dict[str, dict[str, Any]] = {}      # sym -> pending 老鼠仓 case
        self.product_today: dict[tuple[str, int], float] = {}
        self.disclosures: list[dict[str, Any]] = []          # 权益变动 / 举牌 / 短线交易 records
        # 龙虎榜 & margin monitoring
        self.seat_flow: dict[str, dict[str, list[float]]] = {}
        self.lhb_hist: list[dict[str, Any]] = []             # [{date, entries}]
        self.margin_state: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------- helpers
    def stock_tier_info(self, sym: str) -> dict[str, Any]:
        info = self.stock_tier.get(sym)
        base = {"level": 0, "cn": TIER_CN[0], "until_day": -1, "reason": "", "measures": [],
                "margin_banned": bool(self.margin_state.get(sym, {}).get("suspended")),
                "daily_buy_cap": None, "threshold_mult": 1.0, "suspend_until": -1}
        if not info or self.eng.day_index > info.get("until_day", -1):
            return base
        out = dict(base)
        out.update(info)
        out["margin_banned"] = base["margin_banned"]
        return out

    def stock_tier_level(self, sym: str) -> int:
        return int(self.stock_tier_info(sym)["level"])

    def is_stock_suspended(self, sym: str) -> bool:
        info = self.stock_tier.get(sym)
        return bool(info and self.eng.day_index <= info.get("suspend_until", -1))

    def _rate(self, owner: str) -> RateMon:
        pk = person_of(owner)
        r = self.rate.get(pk)
        if r is None:
            r = RateMon()
            self.rate[pk] = r
        return r

    def hft_stats(self, owner: str = "U") -> tuple[int, int]:
        """(当日申报+撤单笔数, 最近 1 秒笔数) for the investor (关联账户合并)."""
        r = self.rate.get(person_of(owner))
        if r is None:
            return 0, 0
        now = self.eng.t
        return r.day, sum(1 for ts in r.sec if ts >= now - 1.0)

    def _m(self, owner: str, sym: str) -> AcctMon:
        k = (person_of(owner), sym)
        x = self.mon.get(k)
        if x is None:
            x = AcctMon(k[0], sym)
            self.mon[k] = x
            self._by_sym.setdefault(sym, []).append(x)
        return x

    @staticmethod
    def monitored(owner: str) -> bool:
        return owner[:1] in MONITORED

    def level_of(self, owner: str) -> int:
        """Current measure level of the investor (-1 none, 0 口头警示 … 3 限制账户交易)."""
        days = self.ledger.get(person_of(owner), [])
        d0 = self.eng.day_index - WINDOW_DAYS
        n = sum(1 for d in days if d > d0)
        return min(3, n - 1) if n > 0 else -1

    def note_attention(self, owner: str, kind: str, detail: str, basis: str = "") -> dict:
        """A measure against the investor that is not about one stock's trading (e.g. an exchange
        inquiry left unanswered).  It counts like any other measure when the level is worked out."""
        pk = person_of(owner)
        self.ledger.setdefault(pk, []).append(self.eng.day_index)
        level = self.level_of(pk)
        case = {"id": len(self.cases) + 1, "day": self.eng.day_index, "date": self.eng.date,
                "time": R.clock_str(self.eng.t), "owner": pk, "owner_cls": pk[:1], "account": owner,
                "role": OWNER_ROLE.get(owner), "symbol": "", "name": "—", "kind": kind, "detail": detail,
                "basis": basis, "level": level, "measure": ev.MEASURES[level], "repeat": 1, "_t": self.eng.t}
        self.cases.append(case)
        self.eng.on_regulatory_case(case)
        return case

    def sensitivity(self, owner: str, sym: Optional[str] = None) -> float:
        s = 0.8 if self.level_of(owner) >= 2 else 1.0
        if sym is not None:
            s *= float(self.stock_tier_info(sym).get("threshold_mult", 1.0))
        return s

    def is_restricted(self, owner: str, sym: str) -> Optional[int]:
        until = self.restrict.get((person_of(owner), sym))
        if until is not None and self.eng.day_index <= until:
            return until
        return None

    # -------------------------------------------------------- pre-trade rules
    def pre_trade(self, m: "StockMarket", owner: str, cls: str, side: int, qty: int) -> Optional[str]:
        until = self.is_restricted(owner, m.sym)
        if until is not None:
            return f"账户因异常交易被采取限制交易措施，第{until + 1}个交易日前不得交易该股票"
        if is_user(owner):
            st = self.stakes.get(m.sym)
            if st and self.eng.day_index <= st.get("ban_until", -1):
                return (f"本人及一致行动账户合计持股触及{st.get('touched', 5)}%刻度（{st.get('ratio', 0) * 100:.2f}%），"
                        f"依《证券法》第六十三条，在报告、公告期限内不得再行买卖该股票"
                        f"（第{st['ban_until'] + 1}个交易日后恢复）")
        if cls == "G" and side == SELL:
            r = self.holder_sale_check(m, owner, qty)
            if r:
                return r
        if m.spec.board == "ST" and side == BUY and cls != "R":
            mon = self._m(owner, m.sym)
            if mon.st_buy_today + qty > ev.ST_DAILY_BUY_CAP:
                extra = "（本人名下全部身份账户合并计算）" if is_user(owner) else ""
                return (f"风险警示股票单个投资者当日累计买入不得超过{ev.ST_DAILY_BUY_CAP // 10000}万股{extra}，"
                        f"今日已买{mon.st_buy_today // 100}手")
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
        rm = self._rate(o.owner)
        rm.day += 1
        rm.sec.append(t)
        if m.spec.board == "ST" and o.side == BUY:
            mon.st_buy_today += o.qty
        if m.phase == "CONTINUOUS":
            mon.orders_win.append((t, o.qty))
            if o.price == m.up or o.price == m.dn:
                mon.limit_order_qty += o.qty
        self._check_rate(m, o.owner)

    def after_rest(self, m: "StockMarket", o: Order) -> None:
        """Called once an order rests in the book (spoof size conditions)."""
        if not self.enabled or not self.monitored(o.owner) or m.phase != "CONTINUOUS":
            return
        notional = o.rem * o.price / 100.0
        if o.rem < 0.03 * ev.HUGE_QTY and notional < 0.03 * ev.HUGE_AMT:
            return
        mon = self._m(o.owner, m.sym)
        s = self.sensitivity(o.owner, m.sym)
        side = o.side
        owners = self._person_owners(o.owner)
        if o.price in (m.up, m.dn):
            own = sum(m.book.owner_qty_at(side, o.price, ow) for ow in owners)
            tot = m.book.qty_at(side, o.price)
            if self._huge(own, own * o.price / 100.0, s) and tot > 0 and own / tot >= ev.HIGH_SHARE * s:
                mon.limit_episodes += 1
            return
        top = m.book.depth(side, 5)
        prices = {p for p, _, _ in top}
        if o.price not in prices:
            return
        own = sum(m.book.owner_qty_at(side, p, ow) for p in prices for ow in owners)
        tot = sum(q for _, q, _ in top)
        amt = own * o.price / 100.0
        if self._huge(own, amt, s) and tot > 0 and own / tot >= ev.HIGH_SHARE * s:
            mon.spoof_episodes.append(m.t)

    def _person_owners(self, owner: str) -> list[str]:
        if is_user(owner):
            return [p.owner for p in self.eng.profiles.values()] or [owner]
        return [owner]

    def on_cancel(self, m: "StockMarket", o: Order) -> None:
        if not self.enabled or not self.monitored(o.owner):
            return
        mon = self._m(o.owner, m.sym)
        t = m.t
        rm = self._rate(o.owner)
        rm.day += 1
        rm.sec.append(t)
        if m.spec.board == "ST" and o.side == BUY and o.rem > 0:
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
            self._check_spoof(m, mon, o.owner)
        self._check_rate(m, o.owner)

    def on_stp(self, m: "StockMarket", o: Order) -> None:
        """Self-trade prevention hook: monitor repeated wash-trade attempts within one account."""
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
        amt_all = f.price / 100.0 * f.qty * m.fx_rate
        flows = self.seat_flow.setdefault(m.sym, {})
        for o, k in ((f.buy, 0), (f.sell, 1)):
            seat = self.seat_of(o.owner, m.sym)
            x = flows.get(seat)
            if x is None:
                x = [0.0, 0.0]
                flows[seat] = x
            x[k] += amt_all
        # 关联账户之间互为对手方（本人两个身份账户直接成交）= 在自己实际控制的账户之间交易
        if is_user(f.buy.owner) and is_user(f.sell.owner) and f.buy.owner != f.sell.owner:
            mon = self._m("U", m.sym)
            mon.cross_qty += f.qty
            s = self.sensitivity("U", m.sym)
            if mon.cross_qty >= ev.LARGE_QTY * 0.2 * s and m.volume > 0 and \
                    mon.cross_qty / max(1, m.volume) >= ev.WASH_DAY_SHARE * s:
                ra, rb = OWNER_ROLE.get(f.buy.owner, "?"), OWNER_ROLE.get(f.sell.owner, "?")
                self._case(m, f.buy.owner, "关联账户之间交易（对倒）",
                           f"本人控制的账户之间当日互为对手方成交{mon.cross_qty // 100}手（占市场成交"
                           f"{mon.cross_qty / max(1, m.volume):.0%}；{ra}↔{rb}）",
                           "SSE-STAR-MON 第三十三条（在自己实际控制的账户之间进行交易）")
        for o, side in ((f.buy, BUY), (f.sell, SELL)):
            if not self.monitored(o.owner):
                continue
            mon = self._m(o.owner, m.sym)
            amt = f.price / 100.0 * f.qty
            if m.phase == "CONTINUOUS":
                if f.aggressor == side:
                    mon.fills.append((m.t, side, f.qty, f.price, amt))
                    self._check_pump(m, mon, side, o.owner)
            elif m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "PRE_OPEN"):
                mon.auction_qty[side] += f.qty
            elif m.phase in ("CLOSE_AUCTION", "CLOSED"):
                mon.close_qty[side] += f.qty

    def on_step(self, m: "StockMarket") -> None:
        if not self.enabled or m.phase != "CONTINUOUS":
            return
        for lim, side, attr in ((m.up, BUY, "sustain_up_since"), (m.dn, SELL, "sustain_dn_since")):
            at_limit = (side == BUY and m.sealed_up()) or (side == SELL and m.sealed_dn())
            tot = m.book.qty_at(side, lim) if at_limit else 0
            if tot <= 0:
                for mon in self._by_sym.get(m.sym, ()):
                    setattr(mon, attr, None)
                continue
            persons: dict[str, int] = {}
            for o in m.book.levels[side].get(lim, ()):
                if self.monitored(o.owner):
                    pk = person_of(o.owner)
                    persons[pk] = persons.get(pk, 0) + o.rem
            for mon in self._by_sym.get(m.sym, ()):
                if mon.owner not in persons:
                    setattr(mon, attr, None)
            for pk, own in persons.items():
                mon = self._m(pk, m.sym)
                s = self.sensitivity(pk)
                if self._huge(own, own * lim / 100.0, s) and own / tot >= ev.HIGH_SHARE * s:
                    since = getattr(mon, attr)
                    if since is None:
                        setattr(mon, attr, m.t)
                    elif m.t - since >= ev.SUSTAIN_LIMIT_SEC:
                        self._case(m, pk, "维持涨跌幅限制价格",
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

    def _check_spoof(self, m: "StockMarket", mon: AcctMon, owner: str) -> None:
        t = m.t
        win = 1800.0
        eps = [x for x in mon.spoof_episodes if t - x <= win]
        if len(eps) < 3:
            return
        o_q = sum(q for tt, q in mon.orders_win if t - tt <= win)
        c_q = sum(q for tt, q in mon.cancels_win if t - tt <= win)
        if o_q > 0 and c_q / o_q >= ev.CANCEL_RATIO_SPOOF:
            self._case(m, owner, "虚假申报",
                       f"30分钟内{len(eps)}次在最优5档大额申报（剩余申报巨大且占同向5档30%以上），"
                       f"累计撤单占比{c_q / o_q:.0%}", "SSE-STAR-MON 第二十三条")
            mon.spoof_episodes.clear()

    def _check_pump(self, m: "StockMarket", mon: AcctMon, side: int, owner: str) -> None:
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
            self._case(m, owner, kind,
                       f"3分钟内{'买入' if side == BUY else '卖出'}成交{q // 100}手（{a / 1e4:.0f}万元，占期间"
                       f"{q / mkt_q:.0%}），股价{'上涨' if side == BUY else '下跌'}{abs(move):.1%}",
                       "SSE-STAR-MON 第二十七条")
            mon.fills.clear()

    def _check_rate(self, m: "StockMarket", owner: str) -> None:
        rm = self._rate(owner)
        t = m.t
        while rm.sec and t - rm.sec[0] > 1.0:
            rm.sec.popleft()
        pk = person_of(owner)
        if len(rm.sec) >= ev.HFT_PER_SEC:
            self._case(m, owner, "瞬时申报速率异常",
                       f"1秒内申报+撤单{len(rm.sec)}笔（≥300笔认定高频交易）", "程序化交易管理实施细则",
                       escalate=False)
        if rm.day >= ev.HFT_PER_DAY and pk not in self._hft:
            self._hft.add(pk)                 # 认定一次，持续适用差异化监管
            self._case(m, owner, "高频交易认定",
                       f"全日申报+撤单{rm.day}笔（≥20000笔认定高频交易），适用差异化监管与差异化收费",
                       "程序化交易管理实施细则", escalate=False)

    def is_hft(self, owner: str = "U") -> bool:
        return person_of(owner) in self._hft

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
              escalate: bool = True, measure: Optional[str] = None) -> Optional[dict]:
        """Open a surveillance case for the investor, or fold a repeat into the open one.

        The same behaviour in the same stock within 30 minutes is one case (its repeat
        counter grows); measures escalate only when it recurs later ([SSE-STAR-MON]
        第三十八条 "反复、连续实施")."""
        pk = person_of(owner)
        key = (pk, m.sym)
        mon = self._m(owner, m.sym)
        if kind in mon.flagged and kind not in ("虚假申报", "涨跌停价虚假申报", "拉抬股价", "打压股价",
                                                "维持涨跌幅限制价格"):
            return None
        mon.flagged.add(kind)
        ck = (pk, m.sym, kind)
        last = self._open_case.get(ck)
        if last is not None and last["day"] == self.eng.day_index and m.t - last["_t"] < 1800.0:
            last["repeat"] = last.get("repeat", 1) + 1
            last["detail"] = detail
            last["time_last"] = R.clock_str(m.t)
            return last
        level = -1
        meas = measure or "记录在案"
        if escalate:
            self.ledger.setdefault(pk, []).append(self.eng.day_index)
            level = self.level_of(pk)
            meas = ev.MEASURES[level] + (f"；{measure}" if measure else "")
            if level >= 3:
                self.restrict[key] = self.eng.day_index + 3
                meas += f"（该股票限制交易至第{self.eng.day_index + 4}个交易日）"
        role = OWNER_ROLE.get(owner)
        case = {
            "id": len(self.cases) + 1, "day": self.eng.day_index, "date": m.date, "time": R.clock_str(m.t),
            "owner": pk, "owner_cls": pk[:1], "account": owner if is_user(owner) else pk, "role": role,
            "symbol": m.sym, "name": m.spec.name,
            "kind": kind, "detail": detail, "basis": basis, "level": level, "measure": meas,
            "repeat": 1, "_t": m.t,
        }
        self._open_case[ck] = case
        self.cases.append(case)
        self.eng.on_regulatory_case(case)
        for a in m.agents:
            if getattr(a, "aid", None) == pk and level >= 0:
                a.on_measure(level, kind)
        return case

    # ----------------------------------------------------- person-level rules
    def on_user_fill(self, prof: "Profile", m: "StockMarket", side: int, qty: int, price_c: int) -> None:
        """举牌 / 短线交易 / 老鼠仓 bookkeeping after one of the person's fills."""
        if m.is_us or qty <= 0:
            return
        total = float(self.eng.total_shares(m.sym))
        if total <= 0:
            return
        after = self.eng.person_holding(m.sym)
        before = after - qty if side == BUY else after + qty
        r0, r1 = max(0.0, before / total), max(0.0, after / total)
        px = price_c / 100.0
        self._stake_cross(m, prof, side, r0, r1, after, total)
        self._short_swing(m, prof, side, r0, r1, qty, px)
        self._front_run(m, prof, side, qty, px)

    def _stake_cross(self, m: "StockMarket", prof: "Profile", side: int, r0: float, r1: float,
                     after: int, total: float) -> None:
        eps = 1e-9
        k0, k1 = int(r0 / ev.STAKE_BAN_STEP + eps), int(r1 / ev.STAKE_BAN_STEP + eps)
        j0, j1 = int(r0 / ev.STAKE_NOTICE_STEP + eps), int(r1 / ev.STAKE_NOTICE_STEP + eps)
        st = self.stakes.setdefault(m.sym, {"ratio": 0.0, "ban_until": -1, "touched": 0, "events": []})
        st["ratio"] = r1
        day, date = self.eng.day_index, self.eng.date
        if k1 != k0:
            touched = (k1 if side == BUY else k0) * 5
            first = k0 == 0 and k1 >= 1
            ban_days = ev.STAKE_FIRST_BAN_DAYS if first else ev.STAKE_STEP_BAN_DAYS + 1
            st["ban_until"] = max(st.get("ban_until", -1), day + ban_days - 1)
            st["touched"] = touched
            excess = 0
            if side == BUY:
                excess = max(0, int(after - total * touched / 100.0))
            kind = "举牌（持股达到5%）" if first else f"权益变动（触及{touched}%刻度）"
            rec = {"date": date, "day": day, "time": R.clock_str(m.t), "symbol": m.sym, "name": m.spec.name,
                   "kind": kind, "ratio": round(r1 * 100, 3), "touched": touched, "side": "增持" if side == BUY else "减持",
                   "account": prof.role_id, "ban_until_day": st["ban_until"],
                   "rule": "证券法第六十三条：事实发生之日起3日内报告、通知公司并公告，期间不得再行买卖"
                           if first else "证券法第六十三条第二款：事实发生之日起至公告后3日内不得再行买卖",
                   "excess_shares": excess}
            st["events"].append(rec)
            self.disclosures.append(rec)
            self.announcements.append({
                "kind": "简式权益变动报告书" if touched < 20 else "详式权益变动报告书",
                "level": 0, "day": day, "date": date, "symbol": m.sym, "name": m.spec.name,
                "detail": f"信息披露义务人（本人及一致行动人）{rec['side']}后合计持股{r1 * 100:.2f}%，触及{touched}%刻度",
                "suspend": False, "belief_shock": 0.6 if side == BUY else -0.6, "basis": "SEC-LAW-2019 第六十三条"})
            if excess > 0:
                self._case(m, prof.owner, "超比例买入（举牌违规）",
                           f"持股触及{touched}%后未停止买入，超出部分{excess}股（{excess / total * 100:.2f}%）",
                           "证券法第六十三条第一、二、四款；第一百九十六条",
                           measure="超比例部分36个月内不得行使表决权，可能被责令改正并处罚")
        elif j1 != j0 and max(r0, r1) >= ev.STAKE_BAN_STEP - eps:
            touched = (j1 if side == BUY else j0)
            rec = {"date": date, "day": day, "time": R.clock_str(m.t), "symbol": m.sym, "name": m.spec.name,
                   "kind": f"权益变动（触及{touched}%刻度）", "ratio": round(r1 * 100, 3), "touched": touched,
                   "side": "增持" if side == BUY else "减持", "account": prof.role_id, "ban_until_day": -1,
                   "rule": "证券法第六十三条第三款：每增减1%，事实发生次日通知公司并公告（不停止买卖）",
                   "excess_shares": 0}
            st["events"].append(rec)
            self.disclosures.append(rec)
            self.announcements.append({
                "kind": "持股5%以上股东权益变动提示", "level": 0, "day": day, "date": date,
                "symbol": m.sym, "name": m.spec.name,
                "detail": f"持股5%以上股东{rec['side']}，合计持股{r1 * 100:.2f}%（触及{touched}%刻度）",
                "suspend": False, "belief_shock": 0.2 if side == BUY else -0.3, "basis": "SEC-LAW-2019 第六十三条"})
        if len(st["events"]) > 50:
            del st["events"][:-50]

    def _short_swing(self, m: "StockMarket", prof: "Profile", side: int, r0: float, r1: float,
                     qty: int, px: float) -> None:
        holder = (r1 >= ev.STAKE_BAN_STEP - 1e-9) if side == BUY else (r0 >= ev.STAKE_BAN_STEP - 1e-9)
        if not holder:
            return
        sw = self.swing.setdefault(m.sym, {"buys": [], "sells": [], "gain": 0.0})
        date = self.eng.date
        cutoff = _add_days(date, -ev.SHORT_SWING_DAYS)
        opp = sw["sells"] if side == BUY else sw["buys"]
        opp[:] = [x for x in opp if x[0] >= cutoff and x[1] > 0]
        left, gain = qty, 0.0
        for lot in opp:
            if left <= 0:
                break
            q = min(left, lot[1])
            d = (lot[2] - px) if side == BUY else (px - lot[2])
            if d > 0:
                gain += d * q * m.fx_rate
            lot[1] -= q
            left -= q
        opp[:] = [x for x in opp if x[1] > 0]
        if left > 0:
            (sw["buys"] if side == BUY else sw["sells"]).append([date, left, px])
        if gain >= 1.0:
            sw["gain"] += gain
            prof.account.post_cash(-gain, "短线交易收益收回", m.sym)
            rec = {"date": date, "day": self.eng.day_index, "time": R.clock_str(m.t), "symbol": m.sym,
                   "name": m.spec.name, "kind": "短线交易收益归公司所有", "gain": round(gain, 2),
                   "account": prof.role_id, "ratio": round(max(r0, r1) * 100, 3),
                   "rule": "证券法第四十四条：持股5%以上股东6个月内买入后卖出或卖出后买入，所得收益归公司所有"}
            self.disclosures.append(rec)
            self._case(m, prof.owner, "短线交易",
                       f"持股5%以上期间6个月内反向交易，按先进先出配对所得收益{gain:,.0f}元已由公司收回",
                       "证券法第四十四条、第一百八十九条", escalate=False,
                       measure=f"收益{gain:,.0f}元归公司所有（已从账户扣回）；证监会可给予警告并处罚款")

    def _front_run(self, m: "StockMarket", prof: "Profile", side: int, qty: int, px: float) -> None:
        day, t = self.eng.day_index, self.eng.t
        amt = qty * px * m.fx_rate
        if prof.kind == "personal":
            lst = self.front.setdefault(m.sym, [])
            lst.append([day, t, side, qty, px])
            lst[:] = [x for x in lst if day - x[0] <= 6]
            fl = self.front_flag.get(m.sym)
            if fl and side != fl["side"] and day - fl["day"] <= 5 and not fl.get("closed"):
                # personal account exits after the product's trade: the gain is the illicit profit
                gain = (px - fl["px"]) * min(qty, fl["qty"]) * m.fx_rate * (1 if fl["side"] == BUY else -1)
                fl["closed"] = True
                if gain > 0:
                    prof.account.post_cash(-gain, "违规所得收回", m.sym)
                self._case(m, prof.owner, "利用未公开信息交易（老鼠仓）",
                           f"个人账户先于本人管理的{fl['product']}同向交易，产品大额{('买入' if fl['side'] == BUY else '卖出')}"
                           f"{fl['amount'] / 1e4:.0f}万元后个人账户反向了结，获利{max(0.0, gain):,.0f}元",
                           "证券法第五十四条、第一百九十一条；刑法第一百八十条第四款",
                           measure=f"立案调查；违法所得{max(0.0, gain):,.0f}元没收（已从个人账户扣回）")
            return
        if prof.kind != "product":
            return
        key = (m.sym, side)
        self.product_today[key] = self.product_today.get(key, 0.0) + amt
        if self.product_today[key] < ev.LARGE_AMT or m.sym in self.front_flag and \
                self.front_flag[m.sym]["day"] == day:
            return
        prior = [x for x in self.front.get(m.sym, []) if x[2] == side and day - x[0] <= 2 and
                 (x[0] < day or x[1] < t)]
        if not prior:
            return
        pq = sum(x[3] for x in prior)
        pamt = sum(x[3] * x[4] for x in prior)
        if pamt * m.fx_rate < 100_000:
            return
        from .roles import ROLES
        self.front_flag[m.sym] = {"day": day, "side": side, "qty": pq, "px": pamt / pq,
                                  "amount": self.product_today[key], "product": ROLES[prof.role_id]["short"]}
        self._case(m, prof.owner, "趋同交易（老鼠仓嫌疑）",
                   f"个人账户在{len(prior)}笔交易中先行{'买入' if side == BUY else '卖出'}{pq // 100}手，"
                   f"随后本人管理的{ROLES[prof.role_id]['short']}产品同向成交{self.product_today[key] / 1e4:.0f}万元",
                   "证券法第五十四条；基金法第二十条", measure="列入异常交易监控，后续交易将被重点核查")

    def stake_info(self, sym: str) -> dict[str, Any]:
        total = float(self.eng.total_shares(sym))
        held = self.eng.person_holding(sym)
        r = held / total if total > 0 else 0.0
        st = self.stakes.get(sym, {})
        ban = st.get("ban_until", -1)
        nxt5 = (int(r / ev.STAKE_BAN_STEP + 1e-9) + 1) * ev.STAKE_BAN_STEP
        return {"held": held, "total_shares": total, "ratio_pct": round(r * 100, 3),
                "next_5_pct": round(nxt5 * 100, 1), "shares_to_next_5": max(0, int(nxt5 * total - held)),
                "is_5pct_holder": r >= ev.STAKE_BAN_STEP - 1e-9,
                "ban_active": self.eng.day_index <= ban, "ban_until_day": ban,
                "events": list(st.get("events", []))[-10:],
                "short_swing_gain": round(self.swing.get(sym, {}).get("gain", 0.0), 2)}

    # ------------------------------------------------------------ stock level
    def deviation_radar(self, m: "StockMarket") -> dict[str, Any]:
        """控异动雷达：该股距离 3 日异常波动 / 10 日严重异常波动的剩余偏离余量（公开可算）。"""
        board = m.spec.board
        if board == "US":
            return {"board": "US", "tier": self.stock_tier_info(m.sym), "c3": 0.0, "thr3": None,
                    "headroom_3d": None, "c10": 0.0, "headroom_10d": None, "streak": 0}
        h = self.dev_hist.get(m.sym, [])
        h3 = self.since_abn.get(m.sym, [])
        thr3 = ev.ABNORMAL_3D.get(board, 0.20)
        c2 = sum(h3[-2:])
        c9 = sum(h[-9:])
        today_ret = m.last_or_prev() / m.prev_close - 1.0
        est_c3 = c2 + today_ret
        est_c10 = c9 + today_ret
        abn10 = [x for x in self.abn_days.get(m.sym, []) if self.eng.day_index - x[0] < 10]
        return {
            "board": board,
            "tier": self.stock_tier_info(m.sym),
            "c3": round(est_c3 * 100, 2),
            "thr3": round(thr3 * 100, 1),
            "headroom_3d": round((thr3 - abs(est_c3)) * 100, 2),
            "c10": round(est_c10 * 100, 2),
            "headroom_10d": round((ev.severe_thresholds(board)[0] - est_c10) * 100, 2),
            "abnormal_10d": len(abn10),
            "streak": self.limit_streak.get(m.sym, 0),
            "margin": self.margin_state.get(m.sym, {}),
        }

    def end_of_day(self, m: "StockMarket", bench_ret: float) -> Optional[dict]:
        """异常波动 / 严重异常波动 / 融资监控 at the close (real exchange measures)."""
        board = m.spec.board
        if board == "US":
            return None
        ret = m.last_or_prev() / m.prev_close - 1.0
        dev = ret - bench_ret
        h = self.dev_hist.setdefault(m.sym, [])
        h.append(dev)
        if len(h) > 40:
            del h[0]
        h3 = self.since_abn.setdefault(m.sym, [])   # the 3-day count restarts after each 异常波动
        h3.append(dev)
        if len(h3) > 3:
            del h3[0]
        lim_pct = R.LIMIT_PCT.get(board, 0.10)
        if ret >= lim_pct - 0.004:
            self.limit_streak[m.sym] = self.limit_streak.get(m.sym, 0) + 1
        else:
            self.limit_streak[m.sym] = 0
        streak = self.limit_streak[m.sym]
        thr3 = ev.ABNORMAL_3D.get(board, 0.20)
        c3, c10, c30 = sum(h3[-3:]), sum(h[-10:]), sum(h[-30:])
        day = self.eng.day_index
        abn = [x for x in self.abn_days.get(m.sym, []) if day - x[0] < 10]
        ann = None
        abnormal = abs(c3) >= thr3
        sign = 1 if c3 > 0 else -1
        if abnormal:
            abn.append([day, sign])
        self.abn_days[m.sym] = abn
        same_dir = sum(1 for x in abn if x[1] == sign)
        s10u, s10d, s30u, s30d = ev.severe_thresholds(board)
        severe = (c10 >= s10u or c10 <= s10d or c30 >= s30u or c30 <= s30d or
                  (abnormal and board in ev.SEVERE_3X_BOARDS and same_dir >= ev.SEVERE_3X_IN_10D))
        if severe:
            suspend = self.rng.random() < ev.SEVERE_SUSPEND_PROB
            susp_days = self.rng.choice((1, 1, 2, 3)) if suspend else 0
            measures = ["公司披露股票交易严重异常波动公告（核查公告）", "交易所对该股实施重点监控"]
            if suspend:
                measures.insert(1, f"公司未能及时披露核查公告，停牌核查{susp_days}个交易日")
            self.stock_tier[m.sym] = {
                "level": 3 if suspend else 2, "cn": TIER_CN[3 if suspend else 2], "until_day": day + 10,
                "reason": f"10日偏离{c10:+.1%}/30日偏离{c30:+.1%}" + (f"/10日内{same_dir}次同向异常波动" if same_dir >= 3 else ""),
                "measures": measures, "threshold_mult": ev.WATCH_THRESHOLD_MULT,
                "suspend_until": day + susp_days if suspend else -1, "basis": "SSE-MKT-MON",
            }
            ann = {"kind": "严重异常波动", "level": 3 if suspend else 2,
                   "detail": "；".join(measures), "suspend": suspend, "suspend_days": susp_days,
                   "belief_shock": -0.8, "basis": "交易规则·严重异常波动"}
            if self.rng.random() < ev.INQUIRY_PROB:
                self.announcements.append({
                    "kind": "交易所关注函", "level": 2, "day": day, "date": m.date, "symbol": m.sym,
                    "name": m.spec.name, "suspend": False, "belief_shock": -1.0,
                    "detail": "交易所就股价异常波动下发关注函，要求公司核实并充分提示风险（回复公告通常含风险提示）",
                    "basis": "交易所自律监管"})
            h.clear()
            h3.clear()
        elif abnormal:
            if self.stock_tier_level(m.sym) < 2:
                self.stock_tier[m.sym] = {
                    "level": 1, "cn": TIER_CN[1], "until_day": day + 3,
                    "reason": f"3日偏离值累计{c3:+.1%}（阈值±{thr3:.0%}）",
                    "measures": ["公司披露股票交易异常波动公告", "交易所公布3日龙虎榜"],
                    "threshold_mult": 1.0, "suspend_until": -1, "basis": "SSE-MKT-MON"}
            ann = {"kind": "异常波动", "level": 1,
                   "detail": f"连续3个交易日收盘价涨跌幅偏离值累计{c3:+.1%}（阈值±{thr3:.0%}），公司披露异常波动公告，"
                             f"交易所公布3日买卖金额前5名营业部", "suspend": False, "basis": "交易规则·异常波动"}
            h3.clear()
        self._margin_check(m, day)
        if ann:
            ann.update({"day": day, "date": m.date, "symbol": m.sym, "name": m.spec.name})
            self.announcements.append(ann)
        if len(self.announcements) > 400:
            del self.announcements[:-300]
        return ann

    def _margin_check(self, m: "StockMarket", day: int) -> None:
        """融资余额/流通市值：≥25% 次日暂停融资买入，<20% 恢复 ([MARGIN-2026])."""
        if not hasattr(self.eng, "profiles") or not hasattr(m, "fx_rate"):
            return
        px = m.last_or_prev() / 100.0 * m.fx_rate
        float_cap = max(1.0, m.spec.float_shares * px)
        user_fin = 0.0
        for p in self.eng.profiles.values():
            loan = getattr(p.derivatives, "margin_loan", 0.0)
            if loan <= 0:
                continue
            mv_all = sum(h.total * (self.eng.markets[s].last_or_prev() / 100.0) * self.eng.markets[s].fx_rate
                         for s, h in p.account.holdings.items() if h.total > 0 and s in self.eng.markets)
            h = p.account.holdings.get(m.sym)
            if mv_all > 0 and h is not None and h.total > 0:
                user_fin += loan * (h.total * px) / mv_all
        ratio = ev.MARGIN_BASE_RATIO + user_fin / float_cap
        ms = self.margin_state.setdefault(m.sym, {"suspended": False, "ratio": 0.0})
        ms["ratio"] = round(ratio, 4)
        ms["user_fin"] = round(user_fin, 0)
        if not ms["suspended"] and ratio >= ev.MARGIN_SUSPEND_RATIO:
            ms["suspended"], ms["since"] = True, day
            self.announcements.append({"kind": "暂停融资买入", "level": 1, "day": day, "date": m.date,
                                       "symbol": m.sym, "name": m.spec.name, "suspend": False,
                                       "detail": f"融资余额占流通市值{ratio:.1%}≥25%，次一交易日起暂停融资买入",
                                       "basis": "融资融券交易实施细则"})
        elif ms["suspended"] and ratio < ev.MARGIN_RESUME_RATIO:
            ms["suspended"] = False
            self.announcements.append({"kind": "恢复融资买入", "level": 0, "day": day, "date": m.date,
                                       "symbol": m.sym, "name": m.spec.name, "suspend": False,
                                       "detail": f"融资余额占流通市值降至{ratio:.1%}（<20%），次一交易日起恢复融资买入",
                                       "basis": "融资融券交易实施细则"})

    # ------------------------------------------------------------ 龙虎榜
    def seat_of(self, owner: str, sym: str) -> str:
        c = owner[:1]
        if c == "U":
            return USER_SEATS.get(OWNER_ROLE.get(owner, ""), "本人账户")
        if c == "I":
            return "机构专用"
        if c == "H":
            k = owner[1:owner.find(".")] if "." in owner else "1"
            return f"游资营业部{chr(64 + int(k) if k.isdigit() and 0 < int(k) < 27 else 65)}"
        if c == "Q":
            return "量化交易席位A" if owner[1:2] in ("1", "2", "3", "4") else "量化交易席位B"
        if c == "G":
            return "产业资本所在营业部"
        if c == "M":
            return "游资营业部Z"
        if c == "R":
            return f"散户集中营业部{zlib.crc32(owner.encode()) % 6 + 1}"
        return "其他营业部"

    def end_of_day_person(self, day_bench: dict[str, float]) -> None:
        """Whole-market 龙虎榜, next-day follow effect, person-level housekeeping."""
        try:
            entries = self._build_lhb(day_bench)
        except Exception:
            entries = []
        self.lhb_hist.append({"date": self.eng.date, "day": self.eng.day_index, "entries": entries})
        if len(self.lhb_hist) > 10:
            del self.lhb_hist[0]
        day = self.eng.day_index
        for e in entries:
            sym = e["symbol"]
            if e.get("est"):
                continue
            # 跟风效应：知名游资或本人个人席位大额净买入，次日散户关注；大额净卖出则相反（ASSUMPTION 幅度）
            amt = max(1.0, e["amount"])
            shock = 0.0
            for seat in e["buy_seats"] + e["sell_seats"]:
                net = seat["buy"] - seat["sell"]
                if seat["seat"].startswith(("游资营业部", "本人个人账户")) and abs(net) >= 0.05 * amt:
                    shock += 0.5 * math.copysign(1.0, net)
                elif seat["seat"].startswith("机构专用") and abs(net) >= 0.05 * amt:
                    shock += 0.3 * math.copysign(1.0, net)
            if shock:
                self.announcements.append({"kind": "龙虎榜", "level": 0, "day": day, "date": self.eng.date,
                                           "symbol": sym, "name": e["name"], "suspend": False,
                                           "belief_shock": max(-1.0, min(1.0, shock)),
                                           "detail": "上榜席位公开：" + "、".join(s["seat"] for s in e["buy_seats"][:3]),
                                           "basis": "交易所公开信息"})
        self.seat_flow = {}
        self.product_today = {}
        for sym, lst in list(self.front.items()):
            lst[:] = [x for x in lst if day - x[0] <= 6]
            if not lst:
                del self.front[sym]
        for sym, fl in list(self.front_flag.items()):
            if day - fl["day"] > 5:
                del self.front_flag[sym]

    def _build_lhb(self, day_bench: dict[str, float]) -> list[dict[str, Any]]:
        wm = self.eng.l0
        rows: list[dict[str, Any]] = []
        if wm is not None:
            import numpy as np
            pc = wm.pc
            last = wm.last
            traded = ~np.isnan(wm.open)
            hi = np.where(np.isnan(wm.high), last, wm.high)
            lo = np.where(np.isnan(wm.low), last, wm.low)
            ret = last / pc - 1.0
            amp = (hi - lo) / pc
            turn = wm.vol / wm.float_shares
            for i in range(wm.N):
                if not traded[i] or wm.no_limit[i]:
                    continue
                b = wm.board[i]
                rule = ev.LHB_RULES.get(b)
                if rule is None:
                    continue
                sym = wm.syms[i]
                bench = self.eng._bench_for_symbol(sym, b, day_bench)
                lim = float(wm.lim_pct[i])
                r_i = float(ret[i])
                if last[i] >= wm.up[i] - 1e-9:
                    r_i = lim
                elif last[i] <= wm.dn[i] + 1e-9:
                    r_i = -lim
                dev = r_i - bench if rule[1] else r_i
                rows.append({"i": i, "symbol": sym, "name": wm.names[i], "board": b,
                             "group": self._lhb_group(sym, b), "close": round(float(last[i]), 2),
                             "pct": round(float(ret[i]) * 100, 2), "dev": dev, "amp": float(amp[i]),
                             "turn": float(turn[i]), "amount": float(wm.amt[i])})
        else:
            for sym, m in self.eng.markets.items():
                b = m.spec.board
                rule = ev.LHB_RULES.get(b)
                if rule is None:
                    continue
                r_i = m.last_or_prev() / m.prev_close - 1.0
                bench = self.eng._bench_for_symbol(sym, b, day_bench)
                hi = (m.high or m.last_or_prev()) / 100.0
                lo = (m.low or m.last_or_prev()) / 100.0
                rows.append({"i": -1, "symbol": sym, "name": m.spec.name, "board": b,
                             "group": self._lhb_group(sym, b), "close": m.last_or_prev() / 100.0,
                             "pct": round(r_i * 100, 2), "dev": r_i - bench if rule[1] else r_i,
                             "amp": (hi - lo) / (m.prev_close / 100.0),
                             "turn": m.volume / max(1.0, m.spec.float_shares),
                             "amount": m.amount if hasattr(m, "amount") else m.volume * m.last_or_prev() / 100.0})
        picked: dict[str, dict[str, Any]] = {}
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(r["group"], []).append(r)
        for g, lst in groups.items():
            rule = ev.LHB_RULES.get(lst[0]["board"], ev.LHB_RULES["MAIN"])
            thr_dev, use_dev, thr_amp, thr_turn = rule
            what = "偏离值" if use_dev else "涨跌幅"
            ups = sorted((r for r in lst if r["dev"] >= thr_dev), key=lambda r: (-r["dev"], -r["amount"]))
            dns = sorted((r for r in lst if r["dev"] <= -thr_dev), key=lambda r: (r["dev"], -r["amount"]))
            amps = sorted((r for r in lst if r["amp"] >= thr_amp), key=lambda r: (-r["amp"], -r["amount"]))
            turns = sorted((r for r in lst if r["turn"] >= thr_turn), key=lambda r: (-r["turn"], -r["amount"]))
            for sel, why in ((ups[:ev.LHB_TOP_N], f"日收盘价{what}达到+{thr_dev:.0%}的前五只"),
                             (dns[:ev.LHB_TOP_N], f"日收盘价{what}达到-{thr_dev:.0%}的前五只"),
                             (amps[:ev.LHB_TOP_N], f"日价格振幅达到{thr_amp:.0%}的前五只"),
                             (turns[:ev.LHB_TOP_N], f"日换手率达到{thr_turn:.0%}的前五只")):
                for r in sel:
                    e = picked.get(r["symbol"])
                    if e is None:
                        picked[r["symbol"]] = e = dict(r, reasons=[])
                    e["reasons"].append(why)
        for a in self.announcements:
            if a.get("day") == self.eng.day_index and a.get("kind") in ("异常波动", "严重异常波动"):
                sym = a["symbol"]
                e = picked.get(sym)
                if e is None:
                    r = next((x for x in rows if x["symbol"] == sym), None)
                    if r is None:
                        continue
                    picked[sym] = e = dict(r, reasons=[])
                e["reasons"].append("连续三个交易日内收盘价格涨跌幅偏离值累计达到异常波动标准")
        out = []
        for sym, e in picked.items():
            flows = self.seat_flow.get(sym)
            est = flows is None or sym not in self.eng.markets
            if est:
                buy_seats, sell_seats = self._synthetic_seats(sym, e["amount"], e["pct"])
            else:
                items = [{"seat": k, "buy": round(v[0], 0), "sell": round(v[1], 0)} for k, v in flows.items()]
                buy_seats = sorted(items, key=lambda x: -x["buy"])[:5]
                sell_seats = sorted(items, key=lambda x: -x["sell"])[:5]
            for s in buy_seats + sell_seats:
                s["net"] = round(s["buy"] - s["sell"], 0)
            out.append({"symbol": sym, "name": e["name"], "board": e["board"], "close": e["close"],
                        "pct": e["pct"], "dev_pct": round(e["dev"] * 100, 2), "amp_pct": round(e["amp"] * 100, 2),
                        "turnover_pct": round(e["turn"] * 100, 2), "amount": round(e["amount"], 0),
                        "reasons": e["reasons"], "buy_seats": buy_seats, "sell_seats": sell_seats, "est": est,
                        "mine": any(s["seat"].startswith(("本人", "机构专用（本人")) for s in buy_seats + sell_seats)})
        out.sort(key=lambda x: (-abs(x["dev_pct"]), -x["amount"]))
        return out

    @staticmethod
    def _lhb_group(sym: str, board: str) -> str:
        if board in ("STAR", "CHINEXT", "BSE"):
            return board
        return sym[:2].upper() + "-MAIN"

    def _synthetic_seats(self, sym: str, amount: float, pct: float = 0.0) -> tuple[list, list]:
        """全市场层个股没有逐账户成交：按典型上榜席位集中度估算（ASSUMPTION，标注为估算）。

        和真实龙虎榜一样只有一组席位，每个席位同时有买入额和卖出额；买入前五按买入额、
        卖出前五按卖出额排序，同一席位可以同时出现在两张表里（金额相同）。"""
        rng = random.Random(zlib.crc32(f"{sym}{self.eng.date}".encode()))
        hk = {"sh": "沪股通专用", "sz": "深股通专用"}.get(sym[:2])
        pool = ["机构专用", "机构专用", "游资营业部A", "游资营业部B", "游资营业部C", "量化交易席位A",
                "量化交易席位B", "散户集中营业部1", "散户集中营业部2", "散户集中营业部3"] + ([hk] if hk else [])
        up = pct >= 0
        seats = []
        for k in rng.sample(pool, 8):
            b = amount * rng.uniform(0.004, 0.045) * (1.35 if up else 0.75)
            sl = amount * rng.uniform(0.004, 0.045) * (0.75 if up else 1.35)
            seats.append({"seat": k, "buy": round(b, 0), "sell": round(sl, 0), "net": round(b - sl, 0)})
        buy = [dict(x) for x in sorted(seats, key=lambda x: -x["buy"])[:5]]
        sell = [dict(x) for x in sorted(seats, key=lambda x: -x["sell"])[:5]]
        return buy, sell

    def lhb(self, date: Optional[str] = None) -> dict[str, Any]:
        if not self.lhb_hist:
            return {"date": None, "dates": [], "entries": []}
        d = next((x for x in reversed(self.lhb_hist) if x["date"] == date), None) if date else None
        d = d or self.lhb_hist[-1]
        return {"date": d["date"], "dates": [x["date"] for x in self.lhb_hist], "entries": d["entries"]}

    # ------------------------------------------------------------------ day roll
    def new_day(self) -> None:
        self._last_alert = {}
        for mon in self.mon.values():
            mon.limit_episodes = 0
            mon.limit_order_qty = 0
            mon.limit_cancel_qty = 0
            mon.sustain_up_since = None
            mon.sustain_dn_since = None
            mon.self_trade_qty = 0
            mon.cross_qty = 0
            mon.auction_qty = {BUY: 0, SELL: 0}
            mon.close_qty = {BUY: 0, SELL: 0}
            mon.instant_cancels = 0
            mon.st_buy_today = 0
            mon.flagged = set()
            mon.spoof_episodes.clear()
            mon.orders_win.clear()
            mon.cancels_win.clear()
            mon.fills.clear()
        for r in self.rate.values():
            r.day = 0
            r.sec.clear()
        self.seat_flow = {}
        self.product_today = {}

    # ------------------------------------------------------------ persistence
    def state(self) -> dict[str, Any]:
        return {"ledger": self.ledger,
                "restrict": [[k[0], k[1], v] for k, v in self.restrict.items()],
                "cases": [c for c in self.cases if is_user(c["owner"])][-200:],
                "announcements": self.announcements[-150:],
                "dev_hist": self.dev_hist, "since_abn": self.since_abn, "abn_days": self.abn_days, "limit_streak": self.limit_streak,
                "stock_tier": self.stock_tier, "stakes": self.stakes, "swing": self.swing,
                "disclosures": self.disclosures[-200:], "margin_state": self.margin_state,
                "hft": sorted(self._hft), "lhb_hist": self.lhb_hist[-3:]}

    def load_state(self, rg: dict[str, Any], full: bool = True) -> None:
        self.ledger = {k: list(v) for k, v in rg.get("ledger", {}).items()}
        self.cases = list(rg.get("cases", []))
        self.disclosures = list(rg.get("disclosures", []))
        self._hft = set(rg.get("hft", []))
        self.stakes = {k: dict(v) for k, v in rg.get("stakes", {}).items()}
        self.swing = {k: dict(v) for k, v in rg.get("swing", {}).items()}
        if not full:
            for st in self.stakes.values():        # prices restart from real data: keep holdings, end bans
                st["ban_until"] = -1
            return
        self.restrict = {(a, b): int(c) for a, b, c in rg.get("restrict", [])}
        self.announcements = list(rg.get("announcements", []))
        self.dev_hist = {k: list(v) for k, v in rg.get("dev_hist", {}).items()}
        self.since_abn = {k: list(v) for k, v in rg.get("since_abn", {}).items()}
        self.abn_days = {k: [list(x) if isinstance(x, (list, tuple)) else [int(x), 1] for x in v]
                         for k, v in rg.get("abn_days", {}).items()}
        self.limit_streak = {k: int(v) for k, v in rg.get("limit_streak", {}).items()}
        self.stock_tier = {k: dict(v) for k, v in rg.get("stock_tier", {}).items()}
        self.margin_state = {k: dict(v) for k, v in rg.get("margin_state", {}).items()}
        self.lhb_hist = list(rg.get("lhb_hist", []))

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
        if m.is_us:
            return                              # US: no price limits — LULD pauses are alerted by the market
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
