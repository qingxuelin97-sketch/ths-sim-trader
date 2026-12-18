"""Diversified LP liabilities, Investment Committee (IC) performance pressure,
and Main-Force external leverage / bridge-loan time pressure.

* Institutional / Fund roles (public_fund, etf_manager, private_hedge, quant_manager):
  Money comes from distinct LP cohorts (险资/社保, 银行零售代销, FOF机构专户, 自营总部)
  with different lockups, redemption sensitivities, style-drift tolerances, and IC directives.
* Main-Force / Hot-Money role (main_force):
  Capital blends own subordinated equity + external priority配资 (daily interest bleed +
  warning/liquidation lines) + fixed-maturity bridge loans (过桥资金到期倒计时, ticking even
  during stock trading suspensions!).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from .engine import SimEngine


@dataclass
class LPCohort:
    code: str
    name: str
    aum: float
    lockup_days: int
    patience: float          # 0..1 (higher = tolerates volatility, hates style drift / reg stains)
    chase_beta: float        # sensitivity to recent outperformance (net subscription inflow)
    panic_dd: float          # drawdown threshold triggering panic redemption
    mood: float = 80.0       # 0..100 satisfaction score
    net_flow_today: float = 0.0
    note: str = ""


@dataclass
class BridgeLoan:
    lid: int
    principal: float
    daily_rate: float        # e.g. 0.16 / 250
    due_day: int
    accrued_interest: float = 0.0
    defaulted: bool = False


class FundingPressureSystem:
    """Manages LP composition + IC pressure (for funds) and external 配资/过桥 pressure (for main force)."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.mode: str = "lp"       # "lp" (funds/quant) | "leverage" (main_force) | "prop" (market_maker/retail)
        self.lps: list[LPCohort] = []
        self.nav_history: list[float] = [1.0]
        self.bench_history: list[float] = [1.0]
        self.high_water_mark: float = 1.0
        self.total_shares: float = 1_000_000.0
        self.carry_earned: float = 0.0
        self.mgmt_fee_earned: float = 0.0
        self.ic_pressure: float = 15.0        # 0..100 (superior / IC pressure gauge)
        self.ic_directives: list[dict[str, Any]] = []
        self.peer_rank_pct: float = 50.0      # 1 = top 1%, 100 = bottom

        # Main-force external leverage & bridge-loan state
        self.own_equity_init: float = 0.0
        self.peizi_principal: float = 0.0     # 场外配资优先资金 (CNY)
        self.peizi_annual_rate: float = 0.135
        self.peizi_warn_ratio: float = 0.80   # 劣后净值预警线
        self.peizi_liq_ratio: float = 0.65    # 劣后净值平仓线
        self.bridges: list[BridgeLoan] = []
        self._bridge_seq = 0
        self.total_funding_cost: float = 0.0
        self.funding_events: list[dict[str, Any]] = []

    def configure_for_role(self, role_id: str, total_capital: float) -> None:
        self.lps = []
        self.bridges = []
        self.ic_directives = []
        self.funding_events = []
        self.nav_history = [1.0]
        self.bench_history = [1.0]
        self.high_water_mark = 1.0
        self.total_shares = max(1.0, total_capital)
        self.carry_earned = 0.0
        self.mgmt_fee_earned = 0.0
        self.ic_pressure = 15.0
        self.peer_rank_pct = 45.0
        self.peizi_principal = 0.0
        self.own_equity_init = total_capital
        self.total_funding_cost = 0.0

        if role_id == "public_fund":
            self.mode = "lp"
            self.lps = [
                LPCohort("INSURANCE", "险资/社保长线LP", total_capital * 0.35, 30, 0.85, 0.08, 0.10, 82.0,
                         note="看重低回撤、合规零污点与风格不漂移"),
                LPCohort("BANK_RETAIL", "银行代销/散户基民", total_capital * 0.45, 2, 0.25, 0.45, 0.055, 76.0,
                         note="典型追涨杀跌：排名靠前疯狂申购，连跌爆发赎回潮"),
                LPCohort("FOF_INST", "专业FOF/机构专户", total_capital * 0.20, 12, 0.65, 0.18, 0.08, 80.0,
                         note="盯紧夏普比率、超额稳定性与组合分散度"),
            ]
        elif role_id == "etf_manager":
            self.mode = "lp"
            self.lps = [
                LPCohort("INSURANCE", "险资/配置盘持有人", total_capital * 0.50, 20, 0.90, 0.05, 0.15, 85.0,
                         note="容忍市场波动，但对跟踪偏离红线零容忍"),
                LPCohort("BANK_RETAIL", "场内ETF交易盘", total_capital * 0.35, 1, 0.35, 0.30, 0.10, 78.0,
                         note="关注折溢价与流动性，出现偏离警告即大幅赎回"),
                LPCohort("FOF_INST", "联接基金/做市套利盘", total_capital * 0.15, 5, 0.70, 0.15, 0.12, 82.0,
                         note="评估日均跟踪误差与PCF现金替代合理性"),
            ]
        elif role_id == "private_hedge":
            self.mode = "lp"
            self.lps = [
                LPCohort("BANK_RETAIL", "私行高净值个人LP", total_capital * 0.50, 10, 0.30, 0.35, 0.06, 78.0,
                         note="紧盯绝对收益与0.85预警线，回撤超6%强烈要求赎回"),
                LPCohort("FOF_INST", "量化/多策略母基金FOF", total_capital * 0.35, 20, 0.70, 0.22, 0.08, 82.0,
                         note="严查夏普比率与多空对冲有效性，讨厌赌单票"),
                LPCohort("INSURANCE", "产业家族办公室LP", total_capital * 0.15, 30, 0.80, 0.10, 0.10, 84.0,
                         note="长线出资人，要求严守清盘底线"),
            ]
        elif role_id == "quant_manager":
            self.mode = "lp"
            self.lps = [
                LPCohort("FOF_INST", "量化私募FOF/券商种子", total_capital * 0.55, 15, 0.70, 0.25, 0.05, 80.0,
                         note="高频考核超额Alpha、换手效率与高频合规安全"),
                LPCohort("BANK_RETAIL", "代销渠道高净值LP", total_capital * 0.30, 5, 0.30, 0.35, 0.06, 75.0,
                         note="微盘回撤或策略失效时迅速申请赎回"),
                LPCohort("INSURANCE", "自营资管委外资金", total_capital * 0.15, 25, 0.80, 0.12, 0.08, 83.0,
                         note="严格限制风格暴露与撤单红线"),
            ]
        elif role_id == "main_force":
            self.mode = "leverage"
            if total_capital >= 5_000_000:
                # 游资/大主力资金结构：40% 自有劣后 + 40% 优先配资 + 20% 过桥资金(15日到期)
                self.own_equity_init = total_capital * 0.40
                self.peizi_principal = total_capital * 0.40
                bridge_amt = total_capital * 0.20
                self._bridge_seq += 1
                self.bridges.append(BridgeLoan(
                    lid=self._bridge_seq, principal=bridge_amt,
                    daily_rate=0.165 / 250.0, due_day=self.eng.day_index + 15,
                ))
            else:
                # 草根短线客：初始 100% 自有资金，可随时申请场外配资/过桥
                self.own_equity_init = total_capital
                self.peizi_principal = 0.0
        else:
            # market_maker / prop desk
            self.mode = "prop"
            self.lps = [
                LPCohort("HOUSE_IC", "券商自营做市总部", total_capital, 30, 0.75, 0.05, 0.05, 85.0,
                         note="考核双边报价覆盖率≥80%、库存中性与风控回撤"),
            ]

    def current_nav(self) -> float:
        eq = self.eng.derivatives.total_net_equity()
        return eq / max(1.0, self.total_shares)

    def _add_event(self, level: str, title: str, detail: str) -> None:
        self.funding_events.append({
            "day": self.eng.day_index, "date": self.eng.date,
            "level": level, "title": title, "detail": detail,
        })
        if len(self.funding_events) > 80:
            del self.funding_events[0]

    # ------------------------------------------------------------ Main-Force Debt Actions
    def borrow_peizi(self, amount: float, kind: str = "peizi", days: int = 15) -> dict[str, Any]:
        if amount <= 0:
            return {"ok": False, "err": "融入金额须大于0"}
        own_eq = self.main_force_own_equity()
        total_debt = self.peizi_principal + sum(b.principal for b in self.bridges)
        if total_debt + amount > max(1e6, own_eq * 3.0):
            return {"ok": False, "err": "配资+过桥总杠杆不得超过自有劣后资金的 3 倍"}
        self.eng.user.post_cash(amount, "借入过桥资金" if kind == "bridge" else "配资借入")
        if kind == "bridge":
            self._bridge_seq += 1
            self.bridges.append(BridgeLoan(self._bridge_seq, amount, 0.165 / 250.0, self.eng.day_index + max(5, days)))
            self._add_event("info", "过桥资金到账", f"借入 {amount:,.0f} 元过桥资金，第 {self.eng.day_index + max(5, days) + 1} 日到期（年化16.5%）")
        else:
            self.peizi_principal += amount
            self._add_event("info", "配资额度放款", f"新增优先级配资 {amount:,.0f} 元（年化 {self.peizi_annual_rate * 100:.1f}%）")
        return {"ok": True}

    def repay_debt(self, amount: float, lid: Optional[int] = None) -> dict[str, Any]:
        if amount <= 0:
            return {"ok": False, "err": "还款金额须大于0"}
        u = self.eng.user
        if lid is not None:
            b = next((x for x in self.bridges if x.lid == lid), None)
            if not b:
                return {"ok": False, "err": "未找到该笔过桥资金"}
            pay = min(amount, b.principal + b.accrued_interest)
            if u.free_cash < pay:
                return {"ok": False, "err": f"可用现金不足（需 {pay:,.0f} 元）"}
            u.post_cash(-pay, "归还过桥资金")
            int_part = min(pay, b.accrued_interest)
            b.accrued_interest -= int_part
            b.principal = max(0.0, b.principal - (pay - int_part))
            if b.principal <= 1.0:
                self.bridges = [x for x in self.bridges if x.lid != lid]
                self._add_event("ok", "过桥资金结清", f"已全额结清过桥资金 #{lid}")
            return {"ok": True}
        pay = min(amount, self.peizi_principal)
        if pay <= 0:
            return {"ok": False, "err": "当前无配资负债"}
        if u.free_cash < pay:
            return {"ok": False, "err": f"可用现金不足（可用 {u.free_cash:,.0f} 元）"}
        u.post_cash(-pay, "归还配资")
        self.peizi_principal -= pay
        self._add_event("ok", "归还配资", f"归还优先级配资 {pay:,.0f} 元，剩余 {self.peizi_principal:,.0f} 元")
        return {"ok": True}

    def main_force_own_equity(self) -> float:
        tot = self.eng.derivatives.total_net_equity()
        debt = self.peizi_principal + sum(b.principal + b.accrued_interest for b in self.bridges)
        return tot - debt

    # ------------------------------------------------------------ End of Day Evaluation
    def end_of_day(self, bench_ret: float) -> dict[str, Any]:
        nav = self.current_nav()
        self.nav_history.append(nav)
        self.bench_history.append(self.bench_history[-1] * (1.0 + bench_ret))
        if len(self.nav_history) > 250:
            del self.nav_history[0]
            del self.bench_history[0]

        peak = max(self.nav_history)
        dd = (peak - nav) / max(1e-6, peak)
        r10 = (nav / self.nav_history[max(0, len(self.nav_history) - 11)] - 1.0) if len(self.nav_history) > 1 else 0.0
        b10 = (self.bench_history[-1] / self.bench_history[max(0, len(self.bench_history) - 11)] - 1.0) if len(self.bench_history) > 1 else 0.0
        alpha10 = r10 - b10

        # Management fee & High-water carry
        eq = self.eng.derivatives.total_net_equity()
        self.mgmt_fee_earned += eq * (0.015 / 250.0)
        if nav > self.high_water_mark:
            gain = (nav - self.high_water_mark) * self.total_shares
            self.carry_earned += gain * 0.20
            self.high_water_mark = nav

        # Update peer ranking (1 = best, 99 = worst)
        self.peer_rank_pct = max(1.0, min(99.0, 50.0 - alpha10 * 420.0 + dd * 180.0))

        # 1) LP mode: inflows/redemptions + IC pressure
        net_lp_flow = 0.0
        if self.mode in ("lp", "prop"):
            reg_lvl = self.eng.regulator.level_of("U")
            role_st = self.eng.role_mgr.compliance_snapshot() if hasattr(self.eng, "role_mgr") else {}
            breaches = role_st.get("breach_count", 0)
            style_drift = role_st.get("style_drift", False)

            for lp in self.lps:
                lp.net_flow_today = 0.0
                # Mood dynamics
                mood_d = alpha10 * 90.0 * (1.2 - lp.patience) - max(0.0, dd - lp.panic_dd * 0.6) * 160.0
                if reg_lvl >= 0:
                    mood_d -= (10.0 + 8.0 * reg_lvl) * lp.patience
                if style_drift and lp.code in ("INSURANCE", "FOF_INST"):
                    mood_d -= 12.0
                if breaches > 0:
                    mood_d -= 6.0 * breaches
                lp.mood = max(5.0, min(100.0, lp.mood + mood_d * 0.25))

                # Subscription / Redemption on open days
                if self.eng.day_index >= lp.lockup_days and self.mode == "lp":
                    if dd >= lp.panic_dd or lp.mood < 42.0:
                        red_frac = min(0.18, 0.03 + 0.8 * max(0.0, dd - lp.panic_dd) + (0.04 if lp.mood < 35 else 0.0))
                        outflow = min(lp.aum * red_frac, max(0.0, self.eng.user.free_cash * 0.9 + lp.aum * 0.04))
                        if outflow > 10_000:
                            lp.aum = max(0.0, lp.aum - outflow)
                            lp.net_flow_today = -outflow
                            net_lp_flow -= outflow
                            self.eng.user.post_cash(-outflow, "产品赎回", flow=True)
                            self.total_shares = max(1.0, self.total_shares - outflow / max(0.1, nav))
                            self._add_event("warn", f"{lp.name} 申请赎回", f"净值回撤 {dd:.1%} / 满意度 {lp.mood:.0f}，赎回 {outflow:,.0f} 元")
                    elif alpha10 > 0.025 and lp.mood > 75.0:
                        sub_frac = min(0.12, alpha10 * lp.chase_beta)
                        inflow = lp.aum * sub_frac
                        if inflow > 10_000:
                            lp.aum += inflow
                            lp.net_flow_today = inflow
                            net_lp_flow += inflow
                            self.eng.user.post_cash(inflow, "产品申购", flow=True)
                            self.total_shares += inflow / max(0.1, nav)
                            self._add_event("ok", f"{lp.name} 净申购", f"近期业绩领先（同类前 {self.peer_rank_pct:.0f}%），新增申购 {inflow:,.0f} 元")

            # Superior / Investment Committee pressure gauge
            p = 15.0 + dd * 450.0 + max(0.0, self.peer_rank_pct - 55.0) * 0.8 + breaches * 12.0 + (15.0 if reg_lvl >= 1 else 0.0)
            self.ic_pressure = max(0.0, min(100.0, p))
            if self.ic_pressure >= 65.0 and (not self.ic_directives or self.eng.day_index - self.ic_directives[-1]["day"] >= 3):
                msg = (f"投委会风控问询：当前回撤 {dd:.1%}，同类排名后 {100 - self.peer_rank_pct:.0f}%，"
                       f"请3个交易日内降低净敞口或启用降波工具，否则缩减投资授权！")
                self.ic_directives.append({"day": self.eng.day_index, "date": self.eng.date, "severity": "high" if self.ic_pressure >= 80 else "warn", "msg": msg})
                self._add_event("warn", "上级/投委会绩效施压", msg)

        # 2) Main-Force Leverage & Bridge-Loan Bleed (ticks EVEN when holdings are suspended!)
        daily_cost = 0.0
        if self.mode == "leverage":
            peizi_int = self.peizi_principal * (self.peizi_annual_rate / 250.0)
            daily_cost += peizi_int
            if peizi_int:
                self.eng.user.post_cash(-peizi_int, "配资利息")
            for b in list(self.bridges):
                bi = b.principal * b.daily_rate
                b.accrued_interest += bi
                daily_cost += bi
                if self.eng.day_index >= b.due_day:
                    due_tot = b.principal + b.accrued_interest
                    if self.eng.user.free_cash >= due_tot:
                        self.eng.user.post_cash(-due_tot, "过桥到期扣款")
                        self.bridges.remove(b)
                        self._add_event("ok", "过桥资金按期划扣", f"过桥资金 #{b.lid} 到期自动归还 {due_tot:,.0f} 元")
                    else:
                        b.defaulted = True
                        b.daily_rate = 0.30 / 250.0   # 逾期违约罚息飙升至年化 30%!
                        self._add_event("error", "过桥资金逾期违约！",
                                        f"过桥资金 #{b.lid} 应还 {due_tot:,.0f} 元但现金不足！罚息升至年化30%，请立即变现还款！")
            self.total_funding_cost += daily_cost
            # Check priority配资 warning / liquidation ratio against own subordinated equity
            own_eq = self.main_force_own_equity()
            own_nav = own_eq / max(1.0, self.own_equity_init)
            self.ic_pressure = max(0.0, min(100.0, (1.05 - own_nav) * 200.0 + (25.0 if any(b.defaulted for b in self.bridges) else 0.0)))
            if self.peizi_principal > 0 and own_nav < self.peizi_liq_ratio:
                self._add_event("error", "触发配资平仓线！",
                                f"自有劣后净值跌至 {own_nav:.3f}（低于 {self.peizi_liq_ratio:.2f}），通道强制砍仓回笼优先资金！")
                self._force_peizi_liquidation()
            elif self.peizi_principal > 0 and own_nav < self.peizi_warn_ratio:
                self._add_event("warn", "触发配资预警线",
                                f"自有劣后净值 {own_nav:.3f}（低于 {self.peizi_warn_ratio:.2f}），请及时止损或归还部分配资")

        return {"nav": round(nav, 4), "dd_pct": round(dd * 100.0, 2), "net_lp_flow": round(net_lp_flow, 0),
                "daily_cost": round(daily_cost, 2), "ic_pressure": round(self.ic_pressure, 1)}

    def _force_peizi_liquidation(self) -> None:
        """Priority lender liquidates half of sellable holdings at market bid when breaching liquidation line."""
        for s, h in list(self.eng.user.holdings.items()):
            m = self.eng.markets.get(s)
            if not m or m.suspended or h.sellable <= 0:
                continue
            q = max(100 if not m.is_us else 1, (h.sellable // 2 // 100) * 100 if not m.is_us else max(1, h.sellable // 2))
            q = min(q, h.sellable)
            bid = m.book.best_bid() or m.dn
            self.eng.place_order(s, "SELL", "LIMIT", max(m.dn, bid - 2) / 100.0, q)

    def snapshot(self) -> dict[str, Any]:
        nav = self.current_nav()
        peak = max(self.nav_history) if self.nav_history else 1.0
        dd = (peak - nav) / max(1e-6, peak) * 100.0
        own_eq = self.main_force_own_equity()
        own_nav = own_eq / max(1.0, self.own_equity_init) if self.own_equity_init > 0 else 1.0
        return {
            "mode": self.mode,
            "nav": round(nav, 4),
            "high_water_mark": round(self.high_water_mark, 4),
            "drawdown_pct": round(dd, 2),
            "peer_rank_pct": round(self.peer_rank_pct, 1),
            "ic_pressure": round(self.ic_pressure, 1),
            "ic_directives": list(reversed(self.ic_directives[-8:])),
            "mgmt_fee_earned": round(self.mgmt_fee_earned, 2),
            "carry_earned": round(self.carry_earned, 2),
            "lps": [{
                "code": x.code, "name": x.name, "aum": round(x.aum, 0),
                "lockup_days": x.lockup_days, "mood": round(x.mood, 1),
                "panic_dd_pct": round(x.panic_dd * 100, 1),
                "net_flow_today": round(x.net_flow_today, 0), "note": x.note,
            } for x in self.lps],
            "leverage": {
                "own_equity": round(own_eq, 2),
                "own_nav": round(own_nav, 4),
                "peizi_principal": round(self.peizi_principal, 2),
                "peizi_annual_rate_pct": round(self.peizi_annual_rate * 100, 1),
                "warn_ratio": self.peizi_warn_ratio,
                "liq_ratio": self.peizi_liq_ratio,
                "daily_interest_est": round(
                    self.peizi_principal * (self.peizi_annual_rate / 250.0) +
                    sum(b.principal * b.daily_rate for b in self.bridges), 2
                ),
                "total_funding_cost": round(self.total_funding_cost, 2),
                "bridges": [{
                    "lid": b.lid, "principal": round(b.principal, 0),
                    "accrued_interest": round(b.accrued_interest, 2),
                    "days_left": b.due_day - self.eng.day_index,
                    "due_day": b.due_day + 1, "defaulted": b.defaulted,
                } for b in self.bridges],
            },
            "events": list(reversed(self.funding_events[-20:])),
        }
