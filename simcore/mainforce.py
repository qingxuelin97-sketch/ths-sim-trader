"""AI 主力：坐庄周期（吸筹 → 洗盘 → 突破 → 主升 → 派发 → 出清）跑在新引擎上。

与旧版 backend/engine/kline_campaign.py 的区别
  旧版直接“画”K 线；这里主力是一个普通账户：资金有限、持股受 T+1 约束、
  只能通过在订单簿里挂单/吃单影响价格，受与所有人相同的异常交易监控，
  被采取监管措施后会收手。有没有主力按「股票 × 交易日」决定：小盘股更常见，
  大盘股基本没有（ASSUMPTION，见 START_PROB）。

不显示任何对手方信息
  主力的存在、阶段、成本、仓位都不在正常界面里出现；只有在“沙盒（上帝视角）”
  打开时才可查看并使用“导演台”强制切换阶段（旧版主力导演台）。

反博弈只用公开信息
  主力看不到你的持仓。若你的个人席位在龙虎榜上大额买入该股（公开信息），主力会
  把你当成跟风资金：洗盘或向你派发（旧版主力反博弈）。
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .agents import Agent, clip_price, round_lots
from .book import BUY, SELL, Order

if TYPE_CHECKING:
    from .engine import SimEngine
    from .market import StockMarket

STAGES = {
    "BOX_ACCUMULATION": "箱体缩量吸筹",
    "GOLDEN_PIT_SHAKEOUT": "破位挖坑洗盘",
    "BREAKOUT_RETEST": "放量突破与回踩确认",
    "TREND_MARKUP": "沿均线主升",
    "HIGH_DISTRIBUTION": "高位派发",
    "DOWNTREND_REPAIR": "阴跌出清离场",
}
ORDER = ["BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "BREAKOUT_RETEST", "TREND_MARKUP",
         "HIGH_DISTRIBUTION", "DOWNTREND_REPAIR"]
DURATION = {"BOX_ACCUMULATION": (3, 6), "GOLDEN_PIT_SHAKEOUT": (1, 2), "BREAKOUT_RETEST": (2, 3),
            "TREND_MARKUP": (3, 6), "HIGH_DISTRIBUTION": (3, 5), "DOWNTREND_REPAIR": (2, 4)}
# ASSUMPTION：每个交易日开始一轮坐庄的概率（无公开统计）；大盘股由机构主导，不设庄
START_PROB = {"small": 0.03, "mid": 0.01, "large": 0.0}
CAPITAL_FLOAT_SHARE = 0.03          # ASSUMPTION：主力资金约为流通市值的 3%（上限 5 亿）
MAX_HOLD_TOTAL = 0.045              # 主力自觉控制在总股本 4.5% 以下，避免触发 5% 举牌
MAX_PARTICIPATION = 0.22            # 盘中成交占比上限（低于异常交易“比例较高”30% 的标准）


class MainForceAgent(Agent):
    cls = "M"

    def __init__(self, aid: str, m: "StockMarket", rng: random.Random, camp: dict[str, Any]) -> None:
        super().__init__(aid, float(camp["cash"]), rng)
        self.camp = camp
        h = self.acct.h(m.sym)
        h.old = int(camp.get("shares", 0))
        h.cost = float(camp.get("cost_total", 0.0))
        self.next_act = 0.0
        self.done_today = 0
        self.target_today = 0

    def on_day_start(self, m: "StockMarket") -> None:
        self.done_today = 0
        self.next_act = 0.0

    def on_fill(self, o: Order, qty: int, price: int, m: "StockMarket") -> None:
        self.done_today += qty if o.side == BUY else -qty

    def on_measure(self, level: int, kind: str) -> None:
        super().on_measure(level, kind)
        if level >= 1 and self.camp["stage"] in ("BOX_ACCUMULATION", "BREAKOUT_RETEST", "TREND_MARKUP"):
            self.camp["retreat"] = True            # 被监管警示：收手转派发

    def _hold(self, m: "StockMarket") -> int:
        return self.acct.h(m.sym).total

    def step(self, m: "StockMarket", dt: float) -> None:
        if m.phase != "CONTINUOUS" or self.restricted or m.t < self.next_act:
            return
        rng = self.rng
        self.next_act = m.t + rng.uniform(6.0, 25.0)
        c = self.camp
        stage = c["stage"]
        bid, ask = m.book.best_bid(), m.book.best_ask()
        if bid is None or ask is None:
            return
        mid = m.mid_c()
        vol_win = max(1, m.volume_over(180.0))
        child_cap = max(0, int(vol_win * MAX_PARTICIPATION * self.caution))
        lo, hi = c["box_lo_c"], c["box_hi_c"]
        h = self.acct.h(m.sym)
        free = self.acct.free_cash
        left = self.target_today - self.done_today
        frac_day = (m.t - R.T_0930) / max(1.0, R.T_1457 - R.T_0930)
        if stage == "BOX_ACCUMULATION":
            if left > 0 and mid <= hi:
                q = round_lots(m.spec.board, min(left, child_cap, free / max(1, bid) * 100 * 0.9))
                px = bid if rng.random() < 0.7 else max(m.dn, bid - rng.randint(1, 3))
                self._buy(m, px, q, "acc")
            elif mid > hi and h.sellable > 0:
                q = round_lots(m.spec.board, min(h.sellable * 0.05, child_cap * 0.5))
                self._sell(m, ask, q, "press")         # 压盘：上沿挂卖，让价格回到箱体
        elif stage == "GOLDEN_PIT_SHAKEOUT":
            if frac_day < 0.45 and h.sellable > 0 and mid > lo * 0.97 and -self.done_today < 0.15 * m.spec.adv_shares:
                q = round_lots(m.spec.board, min(h.sellable * 0.08, child_cap))
                self._sell(m, bid, q, "shake")         # 上午砸盘，制造破位，引发散户止损
            elif frac_day >= 0.45 and left > 0:
                q = round_lots(m.spec.board, min(left, child_cap, free / max(1, bid) * 100 * 0.9))
                self._buy(m, max(m.dn, bid - rng.randint(0, 2)), q, "pit_buy")   # 下午低位接回
        elif stage in ("BREAKOUT_RETEST", "TREND_MARKUP"):
            if left > 0 and free > 0:
                burst = stage == "BREAKOUT_RETEST" and frac_day < 0.35
                q = round_lots(m.spec.board, min(left, child_cap * (1.5 if burst else 1.0),
                                                 free / max(1, ask) * 100 * 0.9))
                if q > 0:
                    if burst or rng.random() < 0.4:
                        self._buy(m, clip_price(m, BUY, ask + rng.randint(0, 2)), q, "markup")   # 吃单推升
                    else:
                        self._buy(m, bid, q, "support")
        elif stage in ("HIGH_DISTRIBUTION", "DOWNTREND_REPAIR"):
            sold_today = -min(0, self.done_today)
            if h.sellable > 0 and sold_today < 0.2 * m.spec.adv_shares:
                strong = m.day_return() > -0.01
                share = 0.10 if stage == "HIGH_DISTRIBUTION" else 0.15
                q = round_lots(m.spec.board, min(h.sellable * share, child_cap))
                if q > 0:
                    if stage == "HIGH_DISTRIBUTION" and strong:
                        self._sell(m, ask, q, "dist")             # 拉高挂卖派发
                    else:
                        self._sell(m, bid, q, "dump")
                if stage == "HIGH_DISTRIBUTION" and rng.random() < 0.3 and free > 0:
                    qb = round_lots(m.spec.board, min(child_cap * 0.3, free / max(1, bid) * 100 * 0.2))
                    self._buy(m, max(m.dn, bid - 2), qb, "prop")  # 护盘托单，边托边出

    def _buy(self, m: "StockMarket", px: int, q: int, tag: str) -> None:
        if q <= 0 or px <= 0:
            return
        total_cap = self.camp["max_hold"]
        q = min(q, max(0, total_cap - self._hold(m) - self.live_qty(BUY)))
        q = round_lots(m.spec.board, q)
        if q > 0:
            self.limit(m, BUY, clip_price(m, BUY, px), q, tag)

    def _sell(self, m: "StockMarket", px: int, q: int, tag: str) -> None:
        q = min(q, self.acct.h(m.sym).sellable)
        q = round_lots(m.spec.board, q) if q >= 100 else q
        if q > 0:
            self.limit(m, SELL, clip_price(m, SELL, px), q, tag)


class MainForceManager:
    """Decides, per stock and trading day, whether an AI main force is running a campaign."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.rng = random.Random(int(getattr(eng, "seed", 0)) + 4242)
        self.campaigns: dict[str, dict[str, Any]] = {}
        self.sandbox_on = False
        self.notes: list[dict[str, Any]] = []

    # -- lifecycle ---------------------------------------------------------------------
    def active_in(self, sym: str) -> bool:
        c = self.campaigns.get(sym)
        return bool(c and c.get("shares", 0) > 0)

    def _style(self, m: "StockMarket") -> str:
        return m.spec.style if getattr(m.spec, "style", None) in START_PROB else "mid"

    def plan_day(self, m: "StockMarket") -> None:
        if m.spec.board == "US":
            return
        sym = m.sym
        c = self.campaigns.get(sym)
        if c is None:
            p = START_PROB.get(self._style(m), 0.0) * (2.0 if m.spec.hot else 1.0)
            if p <= 0 or self.rng.random() >= p:
                return
            c = self._new_campaign(m)
            self.campaigns[sym] = c
        elif c.get("last_date") != self.eng.date:
            self._advance(m, c)
            if c.get("ended"):
                self.campaigns.pop(sym, None)
                self._detach(m)
                return
        c["last_date"] = self.eng.date
        self._attach(m, c)

    def _new_campaign(self, m: "StockMarket") -> dict[str, Any]:
        px = m.prev_close / 100.0 * m.fx_rate
        cash = min(5e8, CAPITAL_FLOAT_SHARE * m.spec.float_shares * px) * self.rng.uniform(0.7, 1.3)
        total = float(self.eng.total_shares(m.sym)) or m.spec.float_shares
        lo, hi = DURATION["BOX_ACCUMULATION"]
        k = len(self.campaigns) + 1
        c = {"symbol": m.sym, "name": m.spec.name, "aid": f"M{k}.{m.spec.code}", "stage": "BOX_ACCUMULATION",
             "day_in_stage": 1, "stage_days": self.rng.randint(lo, hi), "days": 1, "cash": cash,
             "shares": 0, "cost_total": 0.0, "peak_shares": 0,
             "max_hold": int(min(total * MAX_HOLD_TOTAL, cash / max(0.01, px) * 0.95)),
             "box_lo_c": int(m.prev_close * 0.95), "box_hi_c": int(m.prev_close * 1.04),
             "start_date": self.eng.date, "retreat": False, "counterplay": ""}
        self._log(c, f"开始坐庄：资金约{cash / 1e8:.2f}亿元，计划仓位上限{c['max_hold'] / total * 100:.2f}%总股本")
        return c

    def _agent(self, m: "StockMarket") -> Optional[MainForceAgent]:
        return next((a for a in m.agents if isinstance(a, MainForceAgent)), None)

    def _sync_from_agent(self, m: "StockMarket", c: dict[str, Any]) -> None:
        a = self._agent(m)
        if a is None:
            return
        h = a.acct.h(m.sym)
        c["shares"], c["cost_total"], c["cash"] = h.total, h.cost, a.acct.cash
        c["peak_shares"] = max(c.get("peak_shares", 0), h.total)

    def _attach(self, m: "StockMarket", c: dict[str, Any]) -> None:
        a = self._agent(m)
        if a is None:
            a = MainForceAgent(c["aid"], m, random.Random(self.rng.random()), c)
            m.agents.insert(max(0, len(m.agents) - 1), a)   # before the user agent
        a.camp = c
        a.on_day_start(m)
        a.target_today = self._target(m, c)

    def _detach(self, m: "StockMarket") -> None:
        a = self._agent(m)
        if a is not None:
            a.cancel_tag(m)
            m.agents.remove(a)

    def _target(self, m: "StockMarket", c: dict[str, Any]) -> int:
        """Net shares to buy today (sell stages are driven by holdings)."""
        stage = c["stage"]
        fl = m.spec.float_shares
        adv = max(1.0, m.spec.adv_shares)
        room = max(0, c["max_hold"] - c["shares"])
        r = self.rng
        # ASSUMPTION：吸筹约占日均成交 10–15%，突破日 25%，主升 15%（低于“占比较高”30% 的监控标准）
        if stage == "BOX_ACCUMULATION":
            return int(min(room, fl * r.uniform(0.003, 0.006), adv * r.uniform(0.10, 0.15)))
        if stage == "GOLDEN_PIT_SHAKEOUT":
            return int(min(room, c["shares"] * 0.25, adv * 0.15))
        if stage == "BREAKOUT_RETEST":
            return int(min(room, fl * r.uniform(0.004, 0.008), adv * 0.25))
        if stage == "TREND_MARKUP":
            return int(min(room, fl * r.uniform(0.002, 0.005), adv * 0.15))
        return 0

    def _advance(self, m: "StockMarket", c: dict[str, Any]) -> None:
        self._sync_from_agent(m, c)
        c["days"] += 1
        c["day_in_stage"] += 1
        avg = c["cost_total"] / c["shares"] if c["shares"] > 0 else m.prev_close / 100.0
        px = m.prev_close / 100.0
        pnl = px / avg - 1.0 if avg > 0 else 0.0
        stage = c["stage"]
        nxt = None
        if c.get("retreat") and stage in ("BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "BREAKOUT_RETEST", "TREND_MARKUP"):
            nxt = "HIGH_DISTRIBUTION" if c["shares"] > 0 else "DOWNTREND_REPAIR"
            self._log(c, "收到监管警示，提前转入派发")
        elif stage == "TREND_MARKUP" and pnl < -0.12:
            nxt = "DOWNTREND_REPAIR"
            self._log(c, f"拉升失败（浮亏{pnl:.0%}），转入出清")
        elif stage in ("HIGH_DISTRIBUTION", "DOWNTREND_REPAIR") and c["shares"] <= max(100, 0.05 * c["peak_shares"]):
            c["ended"] = True
            self._log(c, f"坐庄结束，共{c['days']}个交易日")
            return
        elif c["day_in_stage"] > c["stage_days"]:
            i = ORDER.index(stage)
            nxt = ORDER[min(len(ORDER) - 1, i + 1)]
            if nxt == "GOLDEN_PIT_SHAKEOUT" and self.rng.random() < 0.5:
                nxt = "BREAKOUT_RETEST"
            if stage == "DOWNTREND_REPAIR":
                nxt = "DOWNTREND_REPAIR"
        if nxt and nxt != stage:
            c["stage"], c["day_in_stage"] = nxt, 1
            lo, hi = DURATION[nxt]
            c["stage_days"] = self.rng.randint(lo, hi)
            self._log(c, f"阶段 → {STAGES[nxt]}（成本{avg:.2f}，浮盈{pnl:+.1%}）")
        if c["stage"] == "BOX_ACCUMULATION":
            c["box_lo_c"], c["box_hi_c"] = int(m.prev_close * 0.95), int(m.prev_close * 1.04)
        # 反博弈：只用公开信息（龙虎榜上你的个人席位大额净买）
        last = self.eng.regulator.lhb_hist[-1] if self.eng.regulator.lhb_hist else None
        if last:
            e = next((x for x in last["entries"] if x["symbol"] == m.sym), None)
            if e and any(s["seat"].startswith("本人个人账户") and s["net"] > 0.05 * e["amount"] for s in e["buy_seats"]):
                if c["stage"] in ("BREAKOUT_RETEST", "TREND_MARKUP"):
                    c["stage"], c["day_in_stage"], c["stage_days"] = "GOLDEN_PIT_SHAKEOUT", 1, 1
                    c["counterplay"] = "龙虎榜显示跟风资金大额买入：先洗盘把跟风盘洗出去"
                elif c["stage"] == "HIGH_DISTRIBUTION":
                    c["counterplay"] = "龙虎榜显示跟风资金接盘：加快派发"
                self._log(c, c["counterplay"] or "注意到龙虎榜上的跟风席位")

    def _log(self, c: dict[str, Any], msg: str) -> None:
        self.notes.append({"date": self.eng.date, "symbol": c["symbol"], "name": c["name"], "msg": msg})
        if len(self.notes) > 200:
            del self.notes[:-150]

    def on_day_end(self) -> None:
        for sym, c in self.campaigns.items():
            m = self.eng.markets.get(sym)
            if m is not None:
                self._sync_from_agent(m, c)

    # -- views ---------------------------------------------------------------------------
    def public_view(self, sym: Optional[str] = None) -> dict[str, Any]:
        """No god view: only whether the sandbox is on, and (only then) the campaigns."""
        out: dict[str, Any] = {"sandbox": self.sandbox_on,
                               "note": "正常模式下不显示任何主力的存在、成本与仓位；打开沙盒（上帝视角）才可查看"}
        if self.sandbox_on:
            out["campaigns"] = [self._row(c) for c in self.campaigns.values() if sym is None or c["symbol"] == sym]
            out["log"] = list(reversed(self.notes[-60:]))
            out["stages"] = STAGES
        return out

    def _row(self, c: dict[str, Any]) -> dict[str, Any]:
        m = self.eng.markets.get(c["symbol"])
        total = float(self.eng.total_shares(c["symbol"])) or 1.0
        if m is not None:
            self._sync_from_agent(m, c)
        avg = c["cost_total"] / c["shares"] if c["shares"] > 0 else 0.0
        return {"symbol": c["symbol"], "name": c["name"], "stage": c["stage"], "stage_cn": STAGES[c["stage"]],
                "day_in_stage": c["day_in_stage"], "stage_days": c["stage_days"], "days": c["days"],
                "shares": c["shares"], "hold_pct": round(c["shares"] / total * 100, 3), "avg_cost": round(avg, 3),
                "cash": round(c["cash"], 0), "counterplay": c.get("counterplay", ""), "start_date": c["start_date"]}

    def sandbox(self, a: dict[str, Any]) -> dict[str, Any]:
        act = str(a.get("action", "status"))
        if act == "enable":
            self.sandbox_on = True
        elif act == "disable":
            self.sandbox_on = False
        elif act in ("force_stage", "start"):
            if not self.sandbox_on:
                raise ValueError("导演台只在沙盒（上帝视角）模式下可用")
            sym = R.normalize_symbol(str(a.get("symbol", "")))
            m = self.eng.markets.get(sym) or self.eng.ensure_l1(sym)
            if m is None or m.spec.board == "US":
                raise ValueError("该股票不能设置主力")
            c = self.campaigns.get(sym)
            if c is None:
                c = self._new_campaign(m)
                self.campaigns[sym] = c
            if act == "force_stage":
                st = str(a.get("stage", ""))
                if st not in STAGES:
                    raise ValueError(f"未知阶段：{st}")
                c["stage"], c["day_in_stage"] = st, 1
                c["stage_days"] = self.rng.randint(*DURATION[st])
                self._log(c, f"导演台切换阶段 → {STAGES[st]}")
            self._attach(m, c)
        return self.public_view(a.get("symbol"))

    # -- persistence -------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        for sym, c in self.campaigns.items():
            m = self.eng.markets.get(sym)
            if m is not None:
                self._sync_from_agent(m, c)
        return {"campaigns": self.campaigns, "sandbox": self.sandbox_on, "notes": self.notes[-100:]}

    def load_state(self, d: dict[str, Any]) -> None:
        self.campaigns = {k: dict(v) for k, v in (d.get("campaigns") or {}).items()}
        self.sandbox_on = bool(d.get("sandbox", False))
        self.notes = list(d.get("notes") or [])
