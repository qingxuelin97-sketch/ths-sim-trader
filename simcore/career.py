"""Career layer (游戏化): the reviews of the institution you work for, quarterly targets, achievements
and titles, and random events.  One per role account (Profile).

The consequences are real inside the game: a bonus, the investment authorisation (单票 / 仓位上限 that
orders are checked against), the product tier and its tools, dismissal and re-hiring.  How often the
meetings take place, the scoring and the authorisation numbers are game design (ASSUMPTION), not
market rules; the market rules themselves stay in rules.py / regulation.py.  Random events are fiction
and are labelled so; none of them is presented as real news.
"""
from __future__ import annotations

import math
import random
import zlib
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

# (周例会, 投委会, 董事会) in trading days.  "fast" is the game pace; "standard" follows a real calendar
# (weekly, monthly, quarterly).
PACES = {"fast": (2, 5, 15), "standard": (5, 21, 63)}
PACE_CN = {"fast": "游戏节奏（2 / 5 / 15 个交易日）", "standard": "真实节奏（每周 / 每月 / 每季度）"}
INSTITUTION = ("public_fund", "etf_manager", "quant_manager", "private_hedge", "market_maker")
ORG_CN = {"public_fund": "基金公司", "etf_manager": "基金公司指数投资部", "quant_manager": "量化私募",
          "private_hedge": "私募基金管理人", "market_maker": "证券公司做市业务部", "main_force": "资金方"}
MEETING_CN = {"week": "周例会", "month": "投委会", "quarter": "董事会"}
GRADES = ((80, "优秀"), (65, "良好"), (50, "合格"), (35, "警告"), (-1e9, "不合格"))
GRADE_POINTS = {"优秀": 15, "良好": 8, "合格": 3, "警告": -5, "不合格": -10}
BONUS_MULT = {"优秀": 2.0, "良好": 1.2, "合格": 0.8, "警告": 0.0, "不合格": 0.0}
# default investment authorisation per role (% of net assets); a committee can tighten it
AUTH_DEFAULT = {"public_fund": (10.0, 100.0), "etf_manager": (15.0, 100.0), "quant_manager": (8.0, 100.0),
                "private_hedge": (20.0, 100.0), "market_maker": (30.0, 100.0), "main_force": (100.0, 100.0)}
AUTH_FLOOR = (2.0, 50.0)

ACHIEVEMENTS: dict[str, tuple[str, str]] = {
    "first_fill": ("开张大吉", "完成第一笔成交"),
    "first_green": ("首日盈利", "第一次以盈利收盘"),
    "streak5": ("五连阳", "账户连续 5 个交易日盈利"),
    "day_up5": ("大肉日", "单日账户收益不低于 5%"),
    "limit_up_buy": ("打板选手", "在涨停价买入成交"),
    "limit_up_sell": ("卖在涨停", "在涨停价卖出成交"),
    "lhb": ("龙虎榜常客", "你的席位登上龙虎榜"),
    "stake5": ("举牌", "本人账户合计持有一家上市公司 5% 股份"),
    "board_seat": ("进入董事会", "你提名的董事在股东会当选"),
    "control": ("入主", "你提名的董事占董事会过半数，取得控制权"),
    "q_targets": ("季度全勤", "一个季度的目标全部完成"),
    "bonus": ("拿到奖金", "季度董事会发放了奖金"),
    "promoted": ("升职", "管理规模晋升一档"),
    "clean_q": ("零违规季度", "一个季度没有合规违规与监管措施"),
    "low_dd": ("回撤控制", "一个季度最大回撤低于 3% 且收益为正"),
    "comeback": ("东山再起", "被解聘后重新入职，并再次晋升"),
    "survive_swan": ("穿越黑天鹅", "经历黑天鹅的季度仍完成了收益目标"),
    "t1_lesson": ("T+1 的教训", "想卖出当天买入的 A 股，被 T+1 拦下"),
    "reply_letter": ("有问必答", "按期回复交易所问询函"),
}
ACH_POINTS = 10

TITLES = {
    "public_fund": ("见习研究员", "基金经理助理", "基金经理", "资深基金经理", "明星基金经理", "投资总监"),
    "etf_manager": ("见习研究员", "指数投资助理", "指数基金经理", "资深指数基金经理", "ETF 规模冠军", "指数投资总监"),
    "quant_manager": ("量化实习生", "量化研究员", "量化基金经理", "资深量化 PM", "量化明星 PM", "量化 CIO"),
    "private_hedge": ("投资助理", "投资经理", "基金经理", "资深基金经理", "私募明星经理", "管理合伙人"),
    "market_maker": ("做市交易员", "资深做市交易员", "做市团队负责人", "做市业务副总", "做市业务总经理", "金融市场部总经理"),
    "main_force": ("散户", "短线客", "游资", "知名游资", "游资大佬", "市场传说"),
}
TITLE_STEPS = (0, 30, 80, 150, 260, 400)

# quarterly targets: (key, label, unit, goal per 63 trading days, higher is better)
TARGETS = {
    "public_fund": (("alpha", "跑赢沪深300", "%", 1.5, True), ("max_dd", "最大回撤", "%", 8.0, False),
                    ("breaches", "合规违规", "次", 0, False), ("stock_pct", "期末股票仓位", "%", 80.0, True)),
    "etf_manager": (("abs_alpha", "相对沪深300偏离", "%", 1.0, False), ("breaches", "合规违规", "次", 0, False),
                    ("net_flow", "份额净流入", "%", -10.0, True)),
    "quant_manager": (("alpha", "超额收益", "%", 2.0, True), ("max_dd", "最大回撤", "%", 5.0, False),
                      ("breaches", "合规违规", "次", 0, False)),
    "private_hedge": (("ret", "绝对收益", "%", 3.0, True), ("max_dd", "最大回撤", "%", 6.0, False),
                      ("nav", "期末单位净值", "", 0.85, True)),
    "market_maker": (("coverage", "双边报价覆盖率", "%", 80.0, True), ("ret", "收益", "%", 0.0, True),
                     ("breaches", "合规违规", "次", 0, False)),
    "main_force": (("ret", "收益", "%", 10.0, True), ("reg", "监管措施", "次", 0, False),
                   ("max_dd", "最大回撤", "%", 15.0, False)),
}
SCALED = {"alpha", "abs_alpha", "ret", "max_dd"}       # goals that scale with the quarter's length

EVENT_P = {"fast": 0.14, "standard": 0.07}             # chance per trading day of a random event
SWAN_P = 0.004                                          # market-wide black swan, per trading day
FICTION = "游戏事件（虚构）"


def _seed(eng: "SimEngine", role_id: str) -> int:
    return (int(getattr(eng, "seed", 0)) * 1_000_003 + zlib.crc32(role_id.encode())) & 0xFFFFFFFF


class CareerSystem:
    """Reviews, targets, achievements, titles and random events of one role account."""

    def __init__(self, eng: "SimEngine", prof: "Profile") -> None:
        self.eng = eng
        self.prof = prof
        self.rng = random.Random(_seed(eng, prof.role_id))
        self.pace = "fast"
        self.events_on = True
        self.status = "active"                 # active | dismissed
        self.generation = 1                    # times hired
        self.points = 0
        self.bonus_total = 0.0
        single, gross = AUTH_DEFAULT.get(prof.role_id, (100.0, 100.0))
        self.auth = {"single_pct": single, "gross_pct": gross, "note": "初始授权"}
        self.warnings = 0                      # consecutive weak committee / board results
        self.good_quarters = 0
        self.bad_quarters = 0
        self.dismissed_once = False
        self.reviews: list[dict[str, Any]] = []
        self.achievements: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.inbox: list[dict[str, Any]] = []  # unread notices for the UI (review results, events)
        self._ev_seq = 0
        self.periods: dict[str, dict[str, Any]] = {}
        self.targets: dict[str, Any] = {}
        self.stats = {"streak": 0, "last_eq": None, "fills": 0, "swan_quarter": False}
        for k in ("week", "month", "quarter"):
            self.periods[k] = self._period_start()
        self._new_targets()

    # ------------------------------------------------------------------ helpers
    @property
    def role_id(self) -> str:
        return self.prof.role_id

    def is_institution(self) -> bool:
        return self.role_id in INSTITUTION

    def _nav(self) -> float:
        try:
            return float(self.prof.funding.current_nav())
        except Exception:
            return 1.0

    def _bench(self) -> float:
        h = self.prof.funding.bench_history
        return float(h[-1]) if h else 1.0

    def _equity(self) -> float:
        try:
            return float(self.prof.derivatives.total_net_equity())
        except Exception:
            return float(self.prof.account.equity() if callable(getattr(self.prof.account, "equity", None)) else 0.0)

    def _period_start(self) -> dict[str, Any]:
        return {"day": self.eng.day_index, "date": self.eng.date, "nav": self._nav(), "bench": self._bench(),
                "peak": self._nav(), "max_dd": 0.0, "breaches": 0, "reg": 0, "shares": self._lp_shares()}

    def _lp_shares(self) -> float:
        return float(getattr(self.prof.funding, "total_shares", 0.0) or 0.0)

    def _compliance(self) -> dict[str, Any]:
        try:
            return self.prof.role.compliance_snapshot()
        except Exception:
            return {}

    def _reg_level(self) -> int:
        try:
            return int(self.eng.regulator.level_of("U"))
        except Exception:
            return -1

    def _lens(self) -> tuple[int, int, int]:
        return PACES.get(self.pace, PACES["fast"])

    def notice(self, kind: str, title: str, body: str, level: str = "info") -> None:
        self.inbox.append({"day": self.eng.day_index, "date": self.eng.date, "time": R.clock_str(self.eng.t),
                           "kind": kind, "title": title, "body": body, "level": level})
        if len(self.inbox) > 60:
            del self.inbox[:-60]

    # ------------------------------------------------------------------ achievements
    def unlock(self, key: str, detail: str = "") -> bool:
        if key in self.achievements or key not in ACHIEVEMENTS:
            return False
        name, desc = ACHIEVEMENTS[key]
        self.achievements[key] = {"date": self.eng.date, "day": self.eng.day_index, "name": name,
                                  "desc": desc, "detail": detail}
        self.points += ACH_POINTS
        self.notice("achievement", f"解锁成就：{name}", desc + (f"（{detail}）" if detail else ""), "ok")
        return True

    def title(self) -> str:
        names = TITLES.get(self.role_id, TITLES["main_force"])
        k = sum(1 for s in TITLE_STEPS if self.points >= s) - 1
        return names[max(0, min(len(names) - 1, k))]

    def next_title(self) -> Optional[tuple[str, int]]:
        names = TITLES.get(self.role_id, TITLES["main_force"])
        for i, s in enumerate(TITLE_STEPS):
            if self.points < s and i < len(names):
                return names[i], s
        return None

    # ------------------------------------------------------------------ hooks from the engine
    def on_fill(self, rec: dict[str, Any], qty: int, price_c: int, m: Any) -> None:
        self.stats["fills"] = self.stats.get("fills", 0) + 1
        self.unlock("first_fill", f"{rec.get('name', '')} {qty} 股")
        if getattr(m, "is_us", False):
            return
        if price_c >= m.up:
            self.unlock("limit_up_buy" if rec.get("side") == "买入" else "limit_up_sell", rec.get("name", ""))

    def on_reject(self, reason: str) -> None:
        if "T+1" in reason:
            self.unlock("t1_lesson")

    def check_order(self, sym: str, side: str, qty: int, price: Optional[float]) -> Optional[str]:
        """Reason to refuse an order under the career rules (dismissal, the committee's authorisation)."""
        if self.status == "dismissed":
            return f"你已被{ORG_CN.get(self.role_id, '机构')}解聘，账户已由公司接管；请在「董事会与考核」中重新入职"
        if not self.is_institution() or side.upper() not in ("BUY", "B", "买入"):
            return None
        single, gross = self.auth["single_pct"], self.auth["gross_pct"]
        dflt = AUTH_DEFAULT.get(self.role_id, (100.0, 100.0))
        if single >= dflt[0] and gross >= dflt[1]:
            return None
        eq = max(1.0, self._equity())
        m = self.eng.markets.get(sym)
        px = price if price else ((m.last_or_prev() / 100.0) if m is not None else 0.0)
        fx = m.fx_rate if m is not None else 1.0
        add = qty * px * fx
        h = self.prof.account.holdings.get(sym)
        cur = 0.0
        if h is not None and h.total > 0 and m is not None:
            cur = h.total * m.last_or_prev() / 100.0 * fx
        if (cur + add) / eq * 100.0 > single + 1e-9:
            return f"投委会授权：单只股票不得超过净值 {single:.1f}%（买入后约 {(cur + add) / eq * 100:.1f}%）"
        if self.role_id != "public_fund":
            mv = 0.0
            for s2, h2 in self.prof.account.holdings.items():
                m2 = self.eng.markets.get(s2)
                if h2.total > 0 and m2 is not None:
                    mv += h2.total * m2.last_or_prev() / 100.0 * m2.fx_rate
            if (mv + add) / eq * 100.0 > gross + 1e-9:
                return f"投委会授权：股票仓位不得超过净值 {gross:.0f}%（买入后约 {(mv + add) / eq * 100:.0f}%）"
        return None

    # ------------------------------------------------------------------ end of day
    def end_of_day(self) -> None:
        nav = self._nav()
        comp = self._compliance()
        reg = self._reg_level()
        for p in self.periods.values():
            p["peak"] = max(p["peak"], nav)
            p["max_dd"] = max(p["max_dd"], (p["peak"] - nav) / max(1e-9, p["peak"]))
            p["breaches"] = max(p["breaches"], int(comp.get("breach_count", 0) or 0))
            p["reg"] = max(p["reg"], 1 if reg >= 0 else 0)
        eq = self._equity()
        last = self.stats.get("last_eq")
        if last:
            r = eq / last - 1.0
            if r > 1e-6:
                self.stats["streak"] = self.stats.get("streak", 0) + 1
                self.unlock("first_green")
                if self.stats["streak"] >= 5:
                    self.unlock("streak5")
                if r >= 0.05:
                    self.unlock("day_up5", f"+{r * 100:.1f}%")
            else:
                self.stats["streak"] = 0
        self.stats["last_eq"] = eq
        self._check_lhb()
        if self.status == "dismissed":
            return
        self._resolve_events()
        lw, lm, lq = self._lens()
        day = self.eng.day_index
        if day - self.periods["quarter"]["day"] >= lq:
            self._review("quarter")
        elif day - self.periods["month"]["day"] >= lm:
            self._review("month")
        elif day - self.periods["week"]["day"] >= lw:
            self._review("week")
        if self.events_on and self.status == "active":
            self._maybe_event()

    def _check_lhb(self) -> None:
        try:
            d = self.eng.regulator.lhb(self.eng.date)
        except Exception:
            return
        if d.get("date") != self.eng.date:
            return
        for e in d.get("entries", []):
            if e.get("mine"):
                self.unlock("lhb", e.get("name", ""))
                return

    # ------------------------------------------------------------------ reviews
    def _metrics(self, p: dict[str, Any]) -> dict[str, float]:
        nav, bench = self._nav(), self._bench()
        ret = (nav / max(1e-9, p["nav"]) - 1.0) * 100.0
        b = (bench / max(1e-9, p["bench"]) - 1.0) * 100.0
        comp = self._compliance()
        shares0 = p.get("shares") or 0.0
        flow = ((self._lp_shares() / shares0 - 1.0) * 100.0) if shares0 else 0.0
        cov = 0.0
        try:
            cov = float(self.prof.role.mm_desk.coverage_pct())
        except Exception:
            cov = 0.0
        moods = [lp.mood for lp in getattr(self.prof.funding, "lps", [])]
        return {"ret": ret, "bench": b, "alpha": ret - b, "abs_alpha": abs(ret - b), "max_dd": p["max_dd"] * 100.0,
                "breaches": float(p["breaches"]), "reg": float(p["reg"]), "nav": nav,
                "stock_pct": float(comp.get("stock_pct", 0.0) or 0.0), "net_flow": flow, "coverage": cov,
                "mood": (sum(moods) / len(moods)) if moods else 70.0}

    def _score(self, x: dict[str, float], days: int) -> float:
        scale = math.sqrt(63.0 / max(1, days))           # a short period needs a smaller edge for the same score
        rid = self.role_id
        s = 60.0
        if rid == "private_hedge" or rid == "main_force":
            s += max(-30.0, min(25.0, x["ret"] * 4.0 * scale))
        elif rid == "etf_manager":
            s += 15.0 - min(35.0, x["abs_alpha"] * 25.0 * scale)
        elif rid == "market_maker":
            s += max(-20.0, min(15.0, (x["coverage"] - 80.0) * 0.6)) + max(-15.0, min(10.0, x["ret"] * 3.0))
        else:
            s += max(-30.0, min(25.0, x["alpha"] * 6.0 * scale))
        dd_tol = {"private_hedge": 6.0, "quant_manager": 5.0, "main_force": 15.0}.get(rid, 8.0) / scale
        s -= max(0.0, x["max_dd"] - dd_tol) * 2.5 * scale
        s -= x["breaches"] * 8.0
        s -= 15.0 if x["reg"] > 0 else 0.0
        if self.is_institution():
            s += (x["mood"] - 70.0) * 0.25
        if rid == "public_fund" and x["stock_pct"] < 80.0:
            s -= 10.0
        return max(0.0, min(100.0, s))

    @staticmethod
    def _grade(score: float) -> str:
        return next(g for lim, g in GRADES if score >= lim)

    def _review(self, kind: str) -> None:
        p = self.periods[kind]
        days = max(1, self.eng.day_index - p["day"])
        x = self._metrics(p)
        score = self._score(x, days)
        grade = self._grade(score)
        rec = {"kind": kind, "meeting": MEETING_CN[kind], "date": self.eng.date, "day": self.eng.day_index,
               "from": p["date"], "days": days, "score": round(score, 1), "grade": grade,
               "metrics": {k: round(v, 3) for k, v in x.items()}, "actions": []}
        if not self.is_institution():
            rec["meeting"] = {"week": "周复盘", "month": "月度复盘", "quarter": "季度复盘"}[kind]
        self.points += {"week": 0, "month": 1, "quarter": 2}[kind] * (1 if grade in ("优秀", "良好") else 0)
        if kind == "week":
            self._week(rec, grade)
        elif kind == "month":
            self._committee(rec, grade)
        else:
            self._board(rec, grade, x)
        self.reviews.append(rec)
        if len(self.reviews) > 80:
            del self.reviews[:-80]
        lvl = "ok" if grade in ("优秀", "良好") else "warn" if grade in ("合格", "警告") else "error"
        body = f"{rec['from']} 至 {rec['date']}：评分 {rec['score']}，{grade}"
        if rec["actions"]:
            body += "；" + "；".join(rec["actions"])
        self.notice("review", f"{rec['meeting']}结果：{grade}", body, lvl)
        # a longer period starts again together with the shorter ones
        reset = {"week": ("week",), "month": ("week", "month"), "quarter": ("week", "month", "quarter")}[kind]
        for k in reset:
            self.periods[k] = self._period_start()

    def _week(self, rec: dict[str, Any], grade: str) -> None:
        if not self.is_institution():
            return
        for lp in self.prof.funding.lps:
            lp.mood = max(5.0, min(100.0, lp.mood + {"优秀": 2.0, "良好": 1.0, "合格": 0.0, "警告": -1.5,
                                                     "不合格": -3.0}[grade]))
        rec["actions"].append("出资人满意度随周会结论小幅变化")

    def _committee(self, rec: dict[str, Any], grade: str) -> None:
        if not self.is_institution():
            return
        a = self.auth
        dflt = AUTH_DEFAULT.get(self.role_id, (100.0, 100.0))
        if grade in ("警告", "不合格"):
            self.warnings += 1
            a["single_pct"] = max(AUTH_FLOOR[0], round(a["single_pct"] * 0.7, 1))
            if self.role_id != "public_fund":
                a["gross_pct"] = max(AUTH_FLOOR[1], round(a["gross_pct"] * 0.85, 0))
            a["note"] = f"{self.eng.date} 投委会收紧授权"
            rec["actions"].append(f"收紧投资授权：单票 ≤ {a['single_pct']:.1f}%"
                                  + (f"，仓位 ≤ {a['gross_pct']:.0f}%" if self.role_id != "public_fund" else ""))
            self.prof.funding.ic_pressure = min(100.0, self.prof.funding.ic_pressure + 15.0)
            if self.warnings >= 3:
                self._dismiss(rec, "连续三次考核为警告或不合格")
        else:
            self.warnings = 0
            if grade in ("优秀", "良好") and (a["single_pct"] < dflt[0] or a["gross_pct"] < dflt[1]):
                a["single_pct"] = min(dflt[0], round(a["single_pct"] / 0.7, 1))
                a["gross_pct"] = min(dflt[1], round(a["gross_pct"] / 0.85, 0))
                a["note"] = f"{self.eng.date} 投委会恢复部分授权"
                rec["actions"].append(f"恢复授权：单票 ≤ {a['single_pct']:.1f}%")

    def _board(self, rec: dict[str, Any], grade: str, x: dict[str, float]) -> None:
        self._close_targets(rec, x)
        if not self.is_institution():
            if grade in ("优秀", "良好"):
                self.good_quarters += 1
            return
        eq = max(0.0, self._equity())
        p = self.periods["quarter"]
        excess = max(0.0, x["alpha"] if self.role_id not in ("private_hedge", "market_maker") else x["ret"]) / 100.0
        bonus = eq * 0.001 * BONUS_MULT[grade] + eq * excess * 0.05
        if bonus > 0:
            self.bonus_total += bonus
            rec["bonus"] = round(bonus, 2)
            rec["actions"].append(f"发放季度奖金 {bonus:,.0f} 元")
            self.unlock("bonus", f"{bonus:,.0f} 元")
        if grade in ("优秀", "良好"):
            self.good_quarters += 1
            self.bad_quarters = 0
            if self.good_quarters >= 2:
                self.good_quarters = 0
                self._promote(rec)
        elif grade == "不合格":
            self.bad_quarters += 1
            self.good_quarters = 0
            if self.bad_quarters >= 2 or rec["score"] < 25:
                self._dismiss(rec, "董事会认定业绩与风控不合格")
            else:
                self._demote(rec)
        else:
            self.good_quarters = 0
        if self.role_id == "private_hedge" and x["nav"] < 0.70:
            self._dismiss(rec, "单位净值跌破合同约定的清盘线 0.70，产品清盘")
        if p.get("breaches", 0) == 0 and p.get("reg", 0) == 0:
            self.unlock("clean_q")
        if x["max_dd"] < 3.0 and x["ret"] > 0:
            self.unlock("low_dd")

    def _promote(self, rec: dict[str, Any]) -> None:
        from .roles import ROLES
        tiers = ROLES[self.role_id]["tiers"]
        role = self.prof.role
        if role.tier_index + 1 >= len(tiers):
            rec["actions"].append("已是最高档位：董事会追加管理费分成")
            self.bonus_total += max(0.0, self._equity()) * 0.0005
            return
        role.tier_index += 1
        self.prof.tier = role.tier_index
        nxt = tiers[role.tier_index]
        eq = max(1.0, self._equity())
        inflow = max(0.0, min(nxt["capital"] - eq, eq * 0.5))
        if inflow > 0:
            nav = self._nav()
            self.eng_user_flow(inflow, "新增募集（董事会批准扩大规模）")
            self.prof.funding.total_shares += inflow / max(0.1, nav)
        rec["actions"].append(f"晋升为「{nxt['name']}」：解锁新工具，新增募集 {inflow:,.0f} 元")
        self.unlock("promoted", nxt["name"])
        if self.dismissed_once:
            self.unlock("comeback")

    def _demote(self, rec: dict[str, Any]) -> None:
        from .roles import ROLES
        role = self.prof.role
        tiers = ROLES[self.role_id]["tiers"]
        if role.tier_index <= 0:
            rec["actions"].append("档位已是最低：列入观察名单，下季度再不合格将被解聘")
            return
        role.tier_index -= 1
        self.prof.tier = role.tier_index
        eq = max(1.0, self._equity())
        out = min(eq * 0.3, max(0.0, self.prof.account.free_cash * 0.9))
        if out > 0:
            nav = self._nav()
            self.eng_user_flow(-out, "产品规模压降（董事会决议）")
            self.prof.funding.total_shares = max(1.0, self.prof.funding.total_shares - out / max(0.1, nav))
        rec["actions"].append(f"降为「{tiers[role.tier_index]['name']}」：收回部分工具，压降规模 {out:,.0f} 元")

    def eng_user_flow(self, amount: float, memo: str) -> None:
        self.prof.account.post_cash(amount, memo, flow=True)

    def _dismiss(self, rec: dict[str, Any], why: str) -> None:
        if self.status == "dismissed":
            return
        self.status = "dismissed"
        self.dismissed_once = True
        rec["actions"].append(f"解聘：{why}")
        try:
            self.prof.quant_sys.kill(None, flatten=False)
        except Exception:
            pass
        for o in list(self.prof.orders.values()):
            if o["status"] in ("已报", "部成", "暂存"):
                self.eng.cancel_order(o["oid"], role=self.role_id)
        self.notice("dismissed", "你被解聘了", f"{why}。账户由公司接管，不能再下单；可以在「董事会与考核」重新入职。", "error")

    # ------------------------------------------------------------------ quarterly targets
    def _new_targets(self) -> None:
        lq = self._lens()[2]
        items = []
        for key, label, unit, goal, up in TARGETS.get(self.role_id, TARGETS["main_force"]):
            g = goal * (lq / 63.0) if key in SCALED and goal else goal
            items.append({"key": key, "label": label, "unit": unit, "goal": round(g, 2), "up": up,
                          "value": None, "done": None})
        self.targets = {"start": self.eng.date, "day": self.eng.day_index, "days": lq, "items": items}
        self.stats["swan_quarter"] = False

    def target_progress(self) -> dict[str, Any]:
        x = self._metrics(self.periods["quarter"])
        out = dict(self.targets)
        out["items"] = []
        for it in self.targets.get("items", []):
            v = x.get(it["key"], 0.0)
            ok = (v >= it["goal"] - 1e-9) if it["up"] else (v <= it["goal"] + 1e-9)
            out["items"].append(dict(it, value=round(v, 3), done=ok))
        out["days_left"] = max(0, self.targets.get("days", 0) - (self.eng.day_index - self.targets.get("day", 0)))
        return out

    def _close_targets(self, rec: dict[str, Any], x: dict[str, float]) -> None:
        prog = self.target_progress()
        done = [it for it in prog["items"] if it["done"]]
        rec["targets"] = [{"label": it["label"], "goal": it["goal"], "value": it["value"], "done": it["done"],
                           "unit": it["unit"]} for it in prog["items"]]
        self.points += 4 * len(done)
        if prog["items"] and len(done) == len(prog["items"]):
            self.unlock("q_targets")
            if self.stats.get("swan_quarter"):
                self.unlock("survive_swan")
        rec["actions"].append(f"季度目标完成 {len(done)}/{len(prog['items'])}")
        self._new_targets()

    # ------------------------------------------------------------------ random events (fiction)
    def _maybe_event(self) -> None:
        if self.rng.random() >= EVENT_P.get(self.pace, 0.1):
            return
        kinds = ["media_good", "media_bad", "letter"]
        if self.is_institution() and self.role_id != "market_maker":
            kinds += ["redeem", "redeem"]
        if self._holdings():
            kinds += ["stock_swan"]
        if self.role_id == "main_force" and self.prof.funding.peizi_principal > 0:
            kinds += ["margin_call"]
        getattr(self, "_ev_" + self.rng.choice(kinds))()

    def _holdings(self) -> list[str]:
        return [s for s, h in self.prof.account.holdings.items()
                if h.total > 0 and s in self.eng.markets and not self.eng.markets[s].is_us]

    def _event(self, kind: str, title: str, detail: str, choices: list[tuple[str, str, str]] = (),
               due: int = 0, data: Optional[dict] = None, level: str = "warn") -> dict[str, Any]:
        self._ev_seq += 1
        ev = {"id": f"E{self._ev_seq}", "kind": kind, "title": title, "detail": detail, "fiction": FICTION,
              "date": self.eng.date, "day": self.eng.day_index,
              "choices": [{"key": k, "label": lbl, "desc": d} for k, lbl, d in choices],
              "due_day": self.eng.day_index + due if due else None, "status": "open" if choices else "done",
              "outcome": "", "data": data or {}}
        self.events.append(ev)
        if len(self.events) > 60:
            del self.events[:-60]
        self.notice("event", f"{FICTION}：{title}", detail, level)
        return ev

    def _ev_redeem(self) -> None:
        lps = [lp for lp in self.prof.funding.lps if lp.aum > 0]
        if not lps:
            return
        lp = self.rng.choice(lps)
        frac = self.rng.uniform(0.04, 0.12)
        amt = lp.aum * frac
        self._event("redeem", f"{lp.name}提出大额赎回",
                    f"{lp.name}申请赎回约 {amt:,.0f} 元（其持有份额的 {frac:.0%}），需在 2 个交易日后兑付。",
                    [("pay", "按期兑付", "到期从现金中划付，现金不足时按比例卖出持仓"),
                     ("negotiate", "协商分两期", "先付一半，余款 5 个交易日后兑付；该出资人满意度下降")],
                    due=2, data={"lp": lp.code, "amount": amt})

    def _ev_media_good(self) -> None:
        if self.is_institution():
            self._event("media_good", "财经媒体专访你的投资方法",
                        "报道带来关注：出资人满意度上升，业绩领先时申购更多。", level="ok")
            for lp in self.prof.funding.lps:
                lp.mood = min(100.0, lp.mood + 6.0)
        else:
            hs = self._holdings()
            if not hs:
                return
            sym = self.rng.choice(hs)
            m = self.eng.markets[sym]
            m.inject_public(0.4 * m.sigma, attention=1.2)
            self._event("media_good", f"你的席位被媒体称为「{m.spec.name}牛散」",
                        f"散户关注度上升，{m.spec.name}次日更多跟风盘。", level="ok")

    def _ev_media_bad(self) -> None:
        if self.is_institution():
            for lp in self.prof.funding.lps:
                lp.mood = max(5.0, lp.mood - 8.0)
            self.prof.funding.ic_pressure = min(100.0, self.prof.funding.ic_pressure + 10.0)
            self._event("media_bad", "媒体质疑你的风格漂移", "出资人满意度下降，投委会压力上升。")
        else:
            hs = self._holdings()
            if not hs:
                return
            sym = self.rng.choice(hs)
            m = self.eng.markets[sym]
            m.inject_public(-0.5 * m.sigma, attention=1.3)
            self._event("media_bad", f"自媒体称{m.spec.name}有大户在出货", "散户恐慌情绪上升，抛压增加。")

    def _ev_letter(self) -> None:
        hs = self._holdings()
        name = self.eng.markets[hs[0]].spec.name if hs else "近期交易"
        self._event("letter", f"交易所就{name}的交易情况发来问询函",
                    "需在 2 个交易日内书面回复交易目的、资金来源与是否存在一致行动关系。",
                    [("reply", "如实回复", "按期回复，问询结束"),
                     ("ignore", "暂不回复", "逾期未回复将被记入监管关注，账户监控升级")], due=2)

    def _ev_margin_call(self) -> None:
        f = self.prof.funding
        need = f.peizi_principal * self.rng.uniform(0.08, 0.15)
        self._event("margin_call", "配资方要求追加保证金",
                    f"配资方要求 3 个交易日内归还约 {need:,.0f} 元配资本金（场外配资不受监管保护）。",
                    [("repay", "按期归还", "到期自动从现金归还，现金不足时卖出持仓"),
                     ("refuse", "拒绝", "配资方提前平仓一部分持仓")], due=3, data={"amount": need})

    def _ev_stock_swan(self) -> None:
        hs = self._holdings()
        if not hs:
            return
        sym = self.rng.choice(hs)
        m = self.eng.markets[sym]
        m.inject_public(-2.5 * m.sigma, attention=2.0)
        self._event("stock_swan", f"{m.spec.name}突发利空",
                    f"传闻{m.spec.name}主要客户流失（虚构），股价承压，可能触及跌停。", level="error")

    def respond(self, eid: str, choice: str) -> dict[str, Any]:
        ev = next((e for e in self.events if e["id"] == eid), None)
        if ev is None:
            return {"ok": False, "err": "没有这个事件"}
        if ev["status"] != "open":
            return {"ok": False, "err": "该事件已处理"}
        if choice not in {c["key"] for c in ev["choices"]}:
            return {"ok": False, "err": "无效的选项"}
        ev["choice"] = choice
        ev["status"] = "chosen"
        if ev["kind"] == "letter" and choice == "reply":
            ev["status"] = "done"
            ev["outcome"] = "已按期回复，问询结束"
            self.unlock("reply_letter")
        elif ev["kind"] == "redeem" and choice == "negotiate":
            lp = next((x for x in self.prof.funding.lps if x.code == ev["data"].get("lp")), None)
            if lp is not None:
                lp.mood = max(5.0, lp.mood - 10.0)
        return {"ok": True, "event": ev}

    def _resolve_events(self) -> None:
        day = self.eng.day_index
        for ev in self.events:
            if ev["status"] not in ("open", "chosen") or ev.get("due_day") is None or day < ev["due_day"]:
                continue
            choice = ev.get("choice") or (ev["choices"][0]["key"] if ev["kind"] != "letter" else "ignore")
            if ev["kind"] == "redeem":
                amt = float(ev["data"].get("amount", 0.0))
                if choice == "negotiate" and not ev["data"].get("half_paid"):
                    self._redeem(ev, amt / 2.0)
                    ev["data"]["half_paid"] = True
                    ev["due_day"] = day + 5
                    ev["status"] = "chosen"
                    ev["outcome"] = f"首期兑付 {amt / 2:,.0f} 元，余款 5 个交易日后兑付"
                    continue
                paid = self._redeem(ev, amt / 2.0 if ev["data"].get("half_paid") else amt)
                ev["outcome"] = f"兑付 {paid:,.0f} 元"
            elif ev["kind"] == "letter":
                if choice == "reply":
                    ev["outcome"] = "已按期回复"
                else:
                    ev["outcome"] = "逾期未回复：监管关注，投委会压力上升"
                    self.prof.funding.ic_pressure = min(100.0, self.prof.funding.ic_pressure + 20.0)
                    self.eng.regulator.note_attention(
                        self.prof.owner, "逾期未回复问询函", "交易所问询函逾期未回复（游戏事件，虚构）")
            elif ev["kind"] == "margin_call":
                amt = float(ev["data"].get("amount", 0.0))
                if choice == "repay":
                    r = self.prof.funding.repay_debt(min(amt, max(0.0, self.prof.account.free_cash)))
                    ev["outcome"] = "已归还" if r.get("ok") else f"归还失败：{r.get('err', '')}，配资方平仓"
                    if not r.get("ok"):
                        self.prof.funding._force_peizi_liquidation()
                else:
                    self.prof.funding._force_peizi_liquidation()
                    ev["outcome"] = "配资方提前平仓了一部分持仓"
            ev["status"] = "done"
            self.notice("event", f"{FICTION}：{ev['title']}", ev["outcome"] or "已处理")

    def _redeem(self, ev: dict[str, Any], amt: float) -> float:
        f = self.prof.funding
        lp = next((x for x in f.lps if x.code == ev["data"].get("lp")), None)
        u = self.prof.account
        pay = min(amt, max(0.0, u.free_cash))
        short = amt - pay
        if short > 1.0:
            self._raise_cash(short)
        if pay > 0:
            nav = self._nav()
            u.post_cash(-pay, "大额赎回兑付", flow=True)
            f.total_shares = max(1.0, f.total_shares - pay / max(0.1, nav))
            if lp is not None:
                lp.aum = max(0.0, lp.aum - pay)
                lp.net_flow_today = -pay
        if short > 1.0:
            ev["data"]["amount"] = short
            ev["due_day"] = self.eng.day_index + 1
        return pay

    def _raise_cash(self, need: float) -> None:
        """Sell holdings pro rata at the bid to meet a redemption (orders go through the market)."""
        hs = self._holdings()
        tot = 0.0
        vals = {}
        for s in hs:
            m = self.eng.markets[s]
            h = self.prof.account.holdings[s]
            vals[s] = h.sellable * m.last_or_prev() / 100.0 * m.fx_rate
            tot += vals[s]
        if tot <= 0:
            return
        for s in hs:
            m = self.eng.markets[s]
            h = self.prof.account.holdings[s]
            q = int(min(h.sellable, h.sellable * min(1.0, need * 1.05 / tot)) // 100 * 100)
            bid = m.book.best_bid()
            if q > 0 and bid:
                self.eng.place_order(s, "SELL", "LIMIT", max(m.dn, bid - 1) / 100.0, q, role=self.role_id)

    # ------------------------------------------------------------------ actions
    def set_pace(self, pace: str) -> dict[str, Any]:
        if pace not in PACES:
            return {"ok": False, "err": "未知节奏"}
        self.pace = pace
        for k in ("week", "month", "quarter"):
            self.periods[k] = self._period_start()
        self._new_targets()
        return {"ok": True}

    def inherit(self, old: "CareerSystem") -> None:
        """Re-hired: keep the record, the achievements and the points of the previous term."""
        self.generation = old.generation + 1
        self.points = old.points
        self.bonus_total = old.bonus_total
        self.achievements = dict(old.achievements)
        self.reviews = list(old.reviews)
        self.dismissed_once = old.dismissed_once
        self.pace = old.pace
        self.events_on = old.events_on
        self.notice("rehired", "重新入职", f"第 {self.generation} 次入职，从最低档位重新开始。", "info")

    def snapshot(self) -> dict[str, Any]:
        from .roles import ROLES
        tiers = ROLES[self.role_id]["tiers"]
        lw, lm, lq = self._lens()
        day = self.eng.day_index
        nxt = self.next_title()
        dflt = AUTH_DEFAULT.get(self.role_id, (100.0, 100.0))
        return {
            "role_id": self.role_id, "org": ORG_CN.get(self.role_id, "机构"), "institution": self.is_institution(),
            "status": self.status, "generation": self.generation, "pace": self.pace,
            "pace_options": [{"key": k, "label": v} for k, v in PACE_CN.items()], "events_on": self.events_on,
            "title": self.title(), "points": self.points,
            "next_title": {"name": nxt[0], "points": nxt[1]} if nxt else None,
            "tier": self.prof.role.tier_index, "tier_name": tiers[self.prof.role.tier_index]["name"],
            "bonus_total": round(self.bonus_total, 2),
            "auth": dict(self.auth, default_single=dflt[0], default_gross=dflt[1]),
            "warnings": self.warnings, "good_quarters": self.good_quarters, "bad_quarters": self.bad_quarters,
            "next_meetings": [
                {"kind": MEETING_CN[k] if self.is_institution() else {"week": "周复盘", "month": "月度复盘",
                                                                      "quarter": "季度复盘"}[k],
                 "in_days": max(0, n - (day - self.periods[k]["day"]))}
                for k, n in (("week", lw), ("month", lm), ("quarter", lq))],
            "current": {k: {kk: round(vv, 3) for kk, vv in self._metrics(self.periods[k]).items()}
                        for k in ("week", "month", "quarter")},
            "targets": self.target_progress(),
            "reviews": list(reversed(self.reviews[-30:])),
            "achievements": [{"key": k, "name": n, "desc": d, **(self.achievements.get(k) or {}),
                              "unlocked": k in self.achievements} for k, (n, d) in ACHIEVEMENTS.items()],
            "events": list(reversed(self.events[-30:])),
            "inbox": list(reversed(self.inbox[-20:])),
            "fiction_note": "随机事件为游戏虚构情节，不是真实新闻；考核节奏、评分与授权数字为游戏设计。",
        }


def market_black_swan(eng: "SimEngine") -> Optional[float]:
    """Market-wide black swan (fiction): returns an overnight market shock (log return) or None."""
    rng = getattr(eng, "_game_rng", None)
    if rng is None:
        rng = eng._game_rng = random.Random((int(getattr(eng, "seed", 0)) * 7919 + 17) & 0xFFFFFFFF)
    if not getattr(eng, "game_events", True) or rng.random() >= SWAN_P:
        return None
    return -rng.uniform(0.025, 0.05)
