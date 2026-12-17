"""持有人结构与股东减持 —— 对手盘不只是主力。

一只股票的流通盘由谁拿着，决定了价格涨上去时谁会卖。持有人来自东方财富 F10 十大流通股东
快照（data/holders/<sym>.json，tools/fetch_real_data.py 抓取）：

* InsiderHolder 大股东 / 控股股东 / 5% 以上股东（含持股 5% 以上的创始人）：
  减持必须先预披露计划，按比例限制「爬行」卖出；国资和战略股东基本不减持。
* FreeHolder 其他产业资本、IPO 前股东（PE/VC、员工持股平台）、个人大户（持股 <5%）：
  不需要预披露，股价涨到一定程度、短期涨幅够大就逢高卖出（IPO 前股份同样受每 3 个月 1% 限制）。
* 机构（基金、保险、社保、QFII、陆股通）由 agents.Institution 负责；散户由 retail.py 负责。

规则依据 [JIANCHI-2024]：证监会《上市公司股东减持股份管理暂行办法》（2024-05-24 施行）及
沪深交易所上市公司自律监管指引（股东及董监高减持股份）：
* 大股东通过集中竞价或大宗交易减持，应在首次卖出前 15 个交易日向交易所报告并披露减持计划，
  每次披露的减持时间区间不超过 3 个月；
* 大股东通过集中竞价减持、其他股东通过集中竞价减持 IPO 前股份，任意连续 3 个月内合计不超过
  公司股份总数的 1%（大宗交易不超过 2%，本模拟未建模大宗交易）；
* 控股股东、实际控制人在破发、破净、分红不达标时，不得通过集中竞价或大宗交易减持。
  破发需要复权后的发行价，仅对上市 10 年内的股票检查（更早的股票复权后发行价极低）。
"""
from __future__ import annotations

import datetime as _dt
import math
import random
from typing import TYPE_CHECKING, Optional

from . import evidence as ev
from . import rules as R
from .agents import Agent, clip_price, lot_of, round_lots
from .book import BUY, SELL

if TYPE_CHECKING:
    from .chips import ChipDist
    from .market import StockMarket

INSTITUTION_WORDS = ("基金", "保险", "证券", "资管", "理财", "信托", "社保", "养老", "年金", "QFII", "香港中央结算",
                     "资产管理计划", "私募", "银行股份有限公司-")
STATE_WORDS = ("国有", "国资", "人民政府", "财政", "中央汇金", "证金", "中国科学院", "中科", "国投", "国家集成电路",
               "诚通", "国新", "社保基金", "招商局", "中国远洋", "中远海运", "中国移动", "中国电信", "中国联通",
               "大唐", "信息通信科技", "鑫芯", "产业投资控股", "金融控股集团")
NOMINEE_WORDS = ("HKSCC", "NOMINEES")       # H 股代持名义人：不是 A 股流通盘
_STOP2 = {"中国", "有限", "公司", "集团", "投资", "股份", "控股", "责任", "发展", "科技", "实业", "管理", "资产",
          "北京", "上海", "深圳", "广州", "香港", "贵州", "四川", "浙江", "江苏", "安徽", "陕西", "西安", "合肥"}


def _core(name: str) -> str:
    n = name.split("-")[0]
    for suf in ("股份有限公司", "有限责任公司", "有限公司", "有限合伙", "集团", "股份", "公司", "责任"):
        n = n.replace(suf, "")
    return "".join(ch for ch in n if "\u4e00" <= ch <= "\u9fff")


def _affiliated(name: str, ctrl_name: str) -> bool:
    """一致行动人/关联方：与控股股东名称（去掉公司后缀后）共享一个有辨识度的两字词。"""
    c = _core(ctrl_name)
    toks = {c[i:i + 2] for i in range(len(c) - 1)} - _STOP2
    n = _core(name)
    return any(t in n for t in toks)
WINDOW_DAYS = 60            # «任意连续 3 个月» ≈ 60 trading days
PREDISCLOSE_DAYS = 15       # 首次卖出前 15 个交易日预披露
PLAN_DAYS = 60              # 减持区间不超过 3 个月


def _is_institution(name: str, typ: str) -> bool:
    t = typ or ""
    if t in ("证券投资基金", "保险产品", "社保基金", "QFII", "证券公司", "集合理财计划", "基金资产管理计划",
             "私募基金", "信托计划", "银行", "企业年金", "养老金"):
        return True
    return any(w in name for w in INSTITUTION_WORDS)


def _ref_date(spec, as_of: Optional[str] = None) -> _dt.date:
    if as_of:
        try:
            return _dt.date.fromisoformat(as_of[:10])
        except ValueError:
            pass
    if getattr(spec, "history", None):
        try:
            return _dt.date.fromisoformat(spec.history[-1]["date"][:10])
        except (ValueError, KeyError, TypeError):
            pass
    return _dt.date.today()


def classify(spec, as_of: Optional[str] = None) -> list[dict]:
    """Holder records from the F10 snapshot → list of {name, kind, pct, state, controller, pre_ipo}.

    kind: 'insider' (≥5% or the controlling holder), 'free' (non-institution <5%), 'inst'.
    pct is the share of the float.
    """
    h = spec.holders or {}
    ctrl = (h.get("controller") or "")
    ctrl_state = any(w in ctrl for w in ("国有资产", "国资委", "人民政府", "财政"))
    listed = h.get("listing_date")
    ref_d = _ref_date(spec, as_of)
    young = False
    try:
        young = (ref_d - _dt.date.fromisoformat(listed)).days < 10 * 365 if listed else False
    except ValueError:
        young = False
    out = []
    tops = [t for t in (h.get("top_float_holders") or [])
            if not any(w in (t.get("name") or "").upper() for w in NOMINEE_WORDS)]
    biggest = max((t.get("pct") or 0.0 for t in tops), default=0.0)
    ctrl_holder = next((t.get("name") or "" for t in tops
                        if (t.get("pct") or 0.0) == biggest and biggest >= 20.0), "")
    ctrl_holder_state = ctrl_state or any(w in ctrl_holder for w in STATE_WORDS)
    for t in tops:
        name = t.get("name") or ""
        typ = t.get("type") or ""
        pct = float(t.get("pct") or 0.0)
        if pct <= 0:
            continue
        is_ctrl = (pct == biggest and pct >= 20.0) or (bool(ctrl) and ctrl in name)
        affiliate = bool(ctrl_holder) and name != ctrl_holder and _affiliated(name, ctrl_holder)
        state = any(w in name for w in STATE_WORDS) or (is_ctrl and ctrl_state) or (affiliate and ctrl_holder_state)
        if _is_institution(name, typ) and not (is_ctrl and pct >= 30.0):
            kind = "inst"
        elif pct >= 5.0 or is_ctrl or affiliate:
            kind = "insider"                                 # 一致行动人与大股东合并适用减持限制
        else:
            kind = "free"
        # a strategic parent (e.g. 保险集团 holding ~50% of a bank) never sells
        strategic = is_ctrl and (_is_institution(name, typ) or "集团" in name or state)
        out.append({"name": name, "type": typ, "kind": kind, "pct": pct, "state": state or strategic,
                    "controller": is_ctrl, "pre_ipo": young and kind != "inst"})
    return out


def dividend_ok(spec, as_of: Optional[str] = None) -> bool:
    """分红达标 proxy: a cash dividend (派) appears among the dividend plans of the last 3 years."""
    divs = (spec.holders or {}).get("dividends") or []
    if not divs:
        return True
    cutoff = (_ref_date(spec, as_of) - _dt.timedelta(days=3 * 365)).isoformat()
    return any("派" in (d.get("plan") or "") for d in divs if (d.get("date") or "") >= cutoff)


class HolderBase(Agent):
    cls = "G"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, info: dict, shares: int, cost: float) -> None:
        super().__init__(aid, 0.0, rng)
        self.info = info
        self.name = info["name"]
        h = self.acct.h(m.sym)
        h.old = shares
        h.cost = shares * cost
        self.cost_px = cost
        self.total_shares = float((m.spec.holders or {}).get("total_shares") or m.spec.float_shares)
        self.sold_log: list[tuple[int, int]] = []          # (day_index, shares sold by bidding)
        self.sold_today = 0
        self.day_target = 0
        self.next_t = 0.0

    def window_sold(self, day: int) -> int:
        return sum(q for d, q in self.sold_log if d > day - WINDOW_DAYS)

    def window_cap(self) -> int:
        return int(self.total_shares * 0.01)

    def on_fill(self, o, qty: int, price: int, m: "StockMarket") -> None:
        if o.side == SELL:
            self.sold_today += qty
            self.sold_log.append((m.day_index, qty))

    def on_day_end(self, m: "StockMarket") -> None:
        super().on_day_end(m)
        self.sold_today = 0
        self.sold_log = [(d, q) for d, q in self.sold_log if d > m.day_index - WINDOW_DAYS]

    def _work(self, m: "StockMarket", remaining_today: int, aggressive: bool) -> None:
        """Sell a slice: passive at the ask (逢高) or, when running, into the bid."""
        if remaining_today <= 0 or m.phase != "CONTINUOUS":
            return
        if m.t < self.next_t:
            return
        self.next_t = m.t + self.rng.uniform(90.0, 300.0)
        h = self.acct.h(m.sym)
        lot = lot_of(m.spec.board)
        vol5 = max(m.volume_over(300.0), int(m.V / 48))
        clip = min(remaining_today, int(ev.HOLDER_PARTICIPATION * vol5), h.sellable)
        q = round_lots(m.spec.board, clip)
        if q < lot:
            return
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if aggressive and bid is not None:
            px = bid
        elif ask is not None:
            px = ask + (1 if self.rng.random() < 0.5 else 0)
        else:
            return
        self.cancel_tag(m, "hold")
        self.limit(m, SELL, clip_price(m, SELL, px), q, "hold")


class InsiderHolder(HolderBase):
    """大股东：预披露 → 15 个交易日后开始 → 3 个月内、每 60 个交易日不超过总股本 1%。"""

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, info: dict, shares: int, cost: float) -> None:
        super().__init__(aid, m, rng, info, shares, cost)
        self.plan: Optional[dict] = None

    # rules -----------------------------------------------------------------------
    def banned_reason(self, m: "StockMarket") -> Optional[str]:
        """控股股东/实控人：破发、破净、分红不达标不得减持 [JIANCHI-2024]."""
        if not self.info.get("controller"):
            return None
        h = m.spec.holders or {}
        closes = [b["close"] for b in m.history[-20:]]
        bps = h.get("bps")
        if bps and closes and min(closes) < float(bps):
            return "破净"
        ipo = h.get("ipo_price")
        if ipo and self.info.get("pre_ipo") and closes and min(closes) < float(ipo):
            return "破发"
        if not dividend_ok(m.spec, getattr(m, "date", None)):
            return "分红不达标"
        return None

    def may_sell_today(self, m: "StockMarket") -> Optional[str]:
        """None if a centralized-bidding sale is allowed today, else the reason."""
        p = self.plan
        if p is None:
            return "未披露减持计划"
        if m.day_index < p["start_day"]:
            return "预披露未满15个交易日"
        if m.day_index > p["end_day"]:
            return "减持计划已到期"
        r = self.banned_reason(m)
        if r:
            return f"控股股东{r}，不得减持"
        return None

    # behaviour ---------------------------------------------------------------------
    def _hazard(self, m: "StockMarket") -> float:
        if self.info.get("state"):
            return 0.0
        closes = [b["close"] for b in m.history[-250:]]
        if len(closes) < 30:
            return 0.0
        P = m.prev_close / 100.0
        pct = sum(1 for c in closes if c <= P) / len(closes)            # 一年分位
        r20 = P / closes[-21] - 1.0 if len(closes) > 21 else 0.0
        h = ev.INSIDER_PLAN_HAZARD
        h *= 1.0 + 4.0 * max(0.0, pct - 0.7) / 0.3
        h *= 1.0 + 3.0 * max(0.0, r20 - 0.15) / 0.3
        return min(max(0.05, ev.INSIDER_PLAN_HAZARD), h)

    def on_day_start(self, m: "StockMarket") -> None:
        if self.plan and m.day_index > self.plan["end_day"]:
            done = self.plan["sold"]
            m.announcements.append({"kind": "减持完成", "date": m.date, "symbol": m.sym, "name": m.spec.name,
                                    "detail": f"{self.name}减持计划期满，累计减持{done / 1e4:.0f}万股"})
            self.plan = None
        if self.plan is None and self.acct.h(m.sym).sellable > 0 and self.rng.random() < self._hazard(m):
            if self.banned_reason(m):
                return
            P = m.prev_close / 100.0
            cap = min(self.window_cap() - self.window_sold(m.day_index), self.acct.h(m.sym).sellable)
            qty = round_lots(m.spec.board, cap * self.rng.uniform(0.5, 1.0))
            if qty <= 0:
                return
            floor = round(P * self.rng.uniform(0.80, 0.95), 2)
            self.plan = {"announce_day": m.day_index, "start_day": m.day_index + PREDISCLOSE_DAYS,
                         "end_day": m.day_index + PREDISCLOSE_DAYS + PLAN_DAYS, "qty": qty, "sold": 0,
                         "floor_c": int(floor * 100)}
            pct = qty / self.total_shares * 100
            m.announcements.append({
                "kind": "减持计划", "date": m.date, "symbol": m.sym, "name": m.spec.name,
                "detail": f"{self.name}拟自公告之日起15个交易日后的3个月内，以集中竞价方式减持不超过"
                          f"{qty / 1e4:.0f}万股（占总股本{pct:.2f}%），减持价格不低于{floor:.2f}元"})
            # announcement effect: holders and retail read it as supply ahead [JIANCHI-2024 evidence in evidence.py]
            m.inject_public(-self.rng.uniform(*ev.PLAN_ANNOUNCE_JUMP_SIGMA) * m.sigma, attention=1.5)

    def step(self, m: "StockMarket", dt: float) -> None:
        p = self.plan
        if p is None or m.phase != "CONTINUOUS" or self.may_sell_today(m):
            return
        last = m.last_or_prev()
        if last < p["floor_c"]:
            return
        left = p["qty"] - p["sold"]
        cap_left = self.window_cap() - self.window_sold(m.day_index)
        if left <= 0 or cap_left <= 0:
            return
        days_left = max(1, p["end_day"] - m.day_index + 1)
        day_ret = last / m.prev_close - 1.0
        mult = 1.0 + 3.0 * max(0.0, day_ret / max(1e-6, m.sigma))     # 逢高减持
        if day_ret < -0.5 * m.sigma:
            mult = 0.2
        target = min(left, cap_left, int(left / days_left * mult) + lot_of(m.spec.board))
        self._work(m, target - self.sold_today, aggressive=False)

    def on_fill(self, o, qty: int, price: int, m: "StockMarket") -> None:
        super().on_fill(o, qty, price, m)
        if self.plan is not None and o.side == SELL:
            self.plan["sold"] += qty


class FreeHolder(HolderBase):
    """产业资本 / IPO 前股东 / 个人大户（<5%）：涨到一定程度就逢高卖，急涨时直接砸给买盘。"""

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, info: dict, shares: int, cost: float) -> None:
        super().__init__(aid, m, rng, info, shares, cost)
        self.min_gain = rng.uniform(*ev.FREE_HOLDER_MIN_GAIN)
        self.trigger_r5 = rng.uniform(*ev.FREE_HOLDER_TRIGGER_R5)
        self.active_until = -1

    def on_day_start(self, m: "StockMarket") -> None:
        if self.info.get("state"):
            return
        closes = [b["close"] for b in m.history[-61:]]
        if len(closes) < 6:
            return
        P = m.prev_close / 100.0
        r5 = P / closes[-6] - 1.0
        high60 = P >= max(closes) * 0.995
        if P >= self.cost_px * (1.0 + self.min_gain) and (r5 >= self.trigger_r5 or (high60 and r5 > 0.05)):
            self.active_until = m.day_index + self.rng.randint(1, 4)

    def step(self, m: "StockMarket", dt: float) -> None:
        if self.info.get("state") or m.phase != "CONTINUOUS":
            return
        last = m.last_or_prev()
        day_ret = last / m.prev_close - 1.0
        P = last / 100.0
        rally = day_ret >= max(0.04, 2.0 * m.sigma)                       # 盘中急拉
        if m.day_index > self.active_until and not (rally and P >= self.cost_px * (1.0 + self.min_gain)):
            return
        h = self.acct.h(m.sym)
        cap = h.sellable
        if self.info.get("pre_ipo"):
            cap = min(cap, self.window_cap() - self.window_sold(m.day_index))
        daily = int(h.total * ev.FREE_HOLDER_DAILY_FRAC * (2.0 if rally else 1.0))
        target = min(cap + self.sold_today, daily)
        # 急拉或接近涨停：直接卖给买盘（跑）；否则挂在卖一逢高出
        aggressive = rally or m.limit_proximity() > ev.MAGNET_ONSET
        self._work(m, target - self.sold_today, aggressive)


def build_holders(m: "StockMarket", rng: random.Random, chips: Optional["ChipDist"]) -> list[HolderBase]:
    """Create holder agents for one stock from its F10 snapshot."""
    from .chips import sample_costs
    spec = m.spec
    out: list[HolderBase] = []
    float_sh = spec.float_shares
    P = m.prev_close / 100.0
    ipo = (spec.holders or {}).get("ipo_price")
    k = 0
    for info in classify(spec):
        if info["kind"] == "inst":
            continue
        shares = round_lots(spec.board, float_sh * info["pct"] / 100.0)
        if shares <= 0:
            continue
        if info["pre_ipo"] and ipo:
            cost = float(ipo) * rng.uniform(0.4, 1.0)                        # IPO 前入股，成本低于发行价
        elif info["kind"] == "insider" or chips is None:
            cost = P * rng.uniform(0.3, 0.8)                                 # 原始股东，成本很低
        else:
            cost = sample_costs(chips, rng, 1)[0]
        k += 1
        aid = f"G{k}.{spec.code}"
        cls_ = InsiderHolder if info["kind"] == "insider" else FreeHolder
        out.append(cls_(aid, m, random.Random(rng.random()), info, shares, max(0.01, cost)))
    return out
