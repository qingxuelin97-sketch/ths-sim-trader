"""4-Stage Quant Strategy Lifecycle System:
Stage 1 · Entry & Universe Filter (anti-spoofing signals + 4-session gate + surveillance exclusion)
Stage 2 · Exit & Rebalance (take-profit, stop-loss, time-stop, signal reversal, EOD flatten)
Stage 3 · Stock Lock State Machine (PROFIT_LOCK for strong limit-up, RISK_LOCK blacklist cooldown, MANUAL)
Stage 4 · Strategy Decay & Kill Switch (live win-rate/drawdown/slippage telemetry + HFT redline throttling)

100% pure Python stdlib for both FastAPI and Pyodide browser execution.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .regulation import TIER_CN
from .book import BUY, SELL
from .agents import round_lots

if TYPE_CHECKING:
    from .engine import SimEngine
    from .market import StockMarket


PRESET_TEMPLATES: dict[str, dict[str, Any]] = {
    "anti_spoof_micro": {
        "name": "防诱骗微观套利",
        "desc": "过滤大额撤单假墙，捕捉可信买盘微流；午盘冷清期自动休眠，防踩高频红线",
        "universe": "ALL",
        "signal": "credible_flow",
        "skip_midday_lull": True,
        "exclude_st": True,
        "max_surv_tier": 1,
        "entry_threshold": 0.28,
        "take_profit_pct": 2.5,
        "stop_loss_pct": 1.8,
        "time_stop_min": 45.0,
        "signal_reverse_exit": True,
        "eod_flatten": False,
        "profit_lock_seal": True,
        "risk_lock_days": 3,
        "max_positions": 5,
        "budget_pct": 10.0,
        "max_dd_pct": 4.0,
        "cooldown_sec": 35.0,
    },
    "session_momentum": {
        "name": "早尾盘动量突破",
        "desc": "只在开盘黄金期与尾盘聚焦期出击，放量突破入场，涨停封单自动盈利锁仓",
        "universe": "GROWTH",
        "signal": "momentum_breakout",
        "skip_midday_lull": True,
        "exclude_st": True,
        "max_surv_tier": 1,
        "entry_threshold": 1.4,
        "take_profit_pct": 5.5,
        "stop_loss_pct": 2.8,
        "time_stop_min": 90.0,
        "signal_reverse_exit": False,
        "eod_flatten": False,
        "profit_lock_seal": True,
        "risk_lock_days": 4,
        "max_positions": 4,
        "budget_pct": 12.0,
        "max_dd_pct": 5.0,
        "cooldown_sec": 50.0,
    },
    "chip_mean_revert": {
        "name": "筹码均值回归",
        "desc": "寻找短线超跌且获利盘偏低、真实成交承接显现的标的，高胜率低换手",
        "universe": "A_SHARE",
        "signal": "mean_reversion",
        "skip_midday_lull": False,
        "exclude_st": True,
        "max_surv_tier": 2,
        "entry_threshold": 1.6,
        "take_profit_pct": 3.2,
        "stop_loss_pct": 2.5,
        "time_stop_min": 120.0,
        "signal_reverse_exit": True,
        "eod_flatten": False,
        "profit_lock_seal": True,
        "risk_lock_days": 3,
        "max_positions": 6,
        "budget_pct": 10.0,
        "max_dd_pct": 4.5,
        "cooldown_sec": 60.0,
    },
    "us_t0_scalp": {
        "name": "美股 T+0 日内波段",
        "desc": "专攻美股 1 股起 T+0 标的，利用可信微流日内双向快进快出，尾盘自动平仓",
        "universe": "US",
        "signal": "credible_flow",
        "skip_midday_lull": False,
        "exclude_st": True,
        "max_surv_tier": 2,
        "entry_threshold": 0.22,
        "take_profit_pct": 1.8,
        "stop_loss_pct": 1.2,
        "time_stop_min": 30.0,
        "signal_reverse_exit": True,
        "eod_flatten": True,
        "profit_lock_seal": False,
        "risk_lock_days": 2,
        "max_positions": 4,
        "budget_pct": 12.0,
        "max_dd_pct": 3.5,
        "cooldown_sec": 25.0,
    },
}


@dataclass
class StockLock:
    symbol: str
    mode: str          # "PROFIT_LOCK" (don't sell) | "RISK_LOCK" (don't buy) | "MANUAL_HOLD" | "MANUAL_BAN"
    reason: str
    until_day: int     # day_index when auto-lock expires (-1 = until condition clears / manual)


@dataclass
class QuantStrategy:
    sid: str
    name: str
    desc: str
    status: str = "PAUSED"         # "RUNNING" | "PAUSED" | "THROTTLED" | "RETIRED"
    retire_reason: str = ""
    # Stage 1: Entry
    universe: str = "ALL"
    signal: str = "credible_flow"
    skip_midday_lull: bool = True
    exclude_st: bool = True
    max_surv_tier: int = 1
    entry_threshold: float = 0.28
    max_positions: int = 5
    budget_pct: float = 10.0
    cooldown_sec: float = 35.0
    # Stage 2: Exit
    take_profit_pct: float = 2.5
    stop_loss_pct: float = 1.8
    time_stop_min: float = 45.0
    signal_reverse_exit: bool = True
    eod_flatten: bool = False
    # Stage 3: Stock Lock
    profit_lock_seal: bool = True
    risk_lock_days: int = 3
    # Stage 4: Retire / Health
    max_dd_pct: float = 4.0
    # Runtime telemetry
    last_eval_t: float = -1e9
    entry_times: dict[str, float] = field(default_factory=dict)
    entry_prices: dict[str, float] = field(default_factory=dict)
    stop_counts: dict[str, int] = field(default_factory=dict)
    trades: int = 0
    wins: int = 0
    realized_pnl: float = 0.0
    peak_pnl: float = 0.0
    orders_today: int = 0
    spoof_blocks: int = 0
    # Missing on older checkpoints. Unattributed positions stay under manual control.
    lots: Optional[dict[str, dict]] = None


class QuantStrategySystem:
    """Manages user-configured automated quant strategies with 4-stage lifecycle controls."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.strategies: dict[str, QuantStrategy] = {}
        self.locks: dict[str, StockLock] = {}
        self.log: list[dict[str, Any]] = []
        self._seq = 0
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        self.strategies.clear()
        for key in ("anti_spoof_micro", "session_momentum", "us_t0_scalp"):
            self.create_from_preset(key, auto_start=False)

    def _log(self, sid: str, stage: str, msg: str) -> None:
        self.log.append({
            "time": R.clock_str(self.eng.t), "date": self.eng.date,
            "sid": sid, "stage": stage, "msg": msg,
        })
        if len(self.log) > 120:
            del self.log[0]

    # ------------------------------------------------------------------ CRUD
    def create_from_preset(self, preset_key: str, auto_start: bool = False) -> dict[str, Any]:
        tpl = PRESET_TEMPLATES.get(preset_key)
        if not tpl:
            return {"ok": False, "err": f"未知策略模板: {preset_key}"}
        self._seq += 1
        sid = f"Q{self._seq}"
        st = QuantStrategy(
            sid=sid,
            name=tpl["name"],
            desc=tpl["desc"],
            status="RUNNING" if auto_start else "PAUSED",
            universe=tpl["universe"],
            signal=tpl["signal"],
            skip_midday_lull=tpl["skip_midday_lull"],
            exclude_st=tpl["exclude_st"],
            max_surv_tier=tpl["max_surv_tier"],
            entry_threshold=tpl["entry_threshold"],
            take_profit_pct=tpl["take_profit_pct"],
            stop_loss_pct=tpl["stop_loss_pct"],
            time_stop_min=tpl["time_stop_min"],
            signal_reverse_exit=tpl["signal_reverse_exit"],
            eod_flatten=tpl["eod_flatten"],
            profit_lock_seal=tpl["profit_lock_seal"],
            risk_lock_days=tpl["risk_lock_days"],
            max_positions=tpl["max_positions"],
            budget_pct=tpl["budget_pct"],
            max_dd_pct=tpl["max_dd_pct"],
            cooldown_sec=tpl["cooldown_sec"],
        )
        self.strategies[sid] = st
        self._log(sid, "配置", f"加载策略模板「{st.name}」({st.status})")
        return {"ok": True, "sid": sid}

    def toggle(self, sid: str, run: Optional[bool] = None) -> dict[str, Any]:
        st = self.strategies.get(sid)
        if not st:
            return {"ok": False, "err": "策略不存在"}
        target = (not (st.status in ("RUNNING", "THROTTLED"))) if run is None else run
        if target:
            st.status = "RUNNING"
            st.retire_reason = ""
            st.last_eval_t = -1e9
            self._log(sid, "启动", f"策略「{st.name}」启动运行")
        else:
            st.status = "PAUSED"
            self._log(sid, "暂停", f"策略「{st.name}」已暂停")
        return {"ok": True, "status": st.status}

    def update_params(self, sid: str, params: dict[str, Any]) -> dict[str, Any]:
        st = self.strategies.get(sid)
        if not st:
            return {"ok": False, "err": "策略不存在"}
        allowed = (
            "universe", "signal", "skip_midday_lull", "exclude_st", "max_surv_tier",
            "entry_threshold", "take_profit_pct", "stop_loss_pct", "time_stop_min",
            "signal_reverse_exit", "eod_flatten", "profit_lock_seal", "risk_lock_days",
            "max_positions", "budget_pct", "max_dd_pct", "cooldown_sec",
        )
        changes = {}
        limits = {"entry_threshold": (0.01, 20), "max_positions": (1, 100),
                  "budget_pct": (0.1, 100), "cooldown_sec": (1, 14400), "risk_lock_days": (1, 250),
                  "max_surv_tier": (0, 3), "max_dd_pct": (0.01, 100), "time_stop_min": (1, 60000),
                  "take_profit_pct": (0.01, 1000), "stop_loss_pct": (0.01, 100)}
        choices = {"universe": {"A_SHARE", "GROWTH", "ALL", "BLUECHIP", "US"},
                   "signal": {"credible_flow", "mean_reversion", "momentum_breakout"}}
        for k, val in params.items():
            if k not in allowed or val is None:
                return {"ok": False, "err": f"未知或缺失的参数 {k}"}
            cur = getattr(st, k)
            if k in limits:
                lo, hi = limits[k]
                try:
                    number = float(val)
                except (TypeError, ValueError):
                    number = math.nan
                if (isinstance(val, bool) or not lo <= number <= hi or
                        (type(cur) is int and not number.is_integer())):
                    return {"ok": False, "err": f"{k} 超出范围 {lo} – {hi} 或格式无效"}
                changes[k] = type(cur)(number)
            elif k in choices and str(val) in choices[k]:
                changes[k] = str(val)
            elif type(cur) is bool and type(val) is bool:
                changes[k] = val
            else:
                return {"ok": False, "err": f"{k} 格式无效"}
        for k, val in changes.items():
            setattr(st, k, val)
        self._log(sid, "调参", f"更新策略「{st.name}」参数")
        return {"ok": True}

    def lock_stock(self, symbol: str, mode: str = "MANUAL_BAN", reason: str = "人工锁定", days: int = 3) -> dict[str, Any]:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        until = -1 if mode in ("PROFIT_LOCK", "MANUAL_HOLD") else self.eng.day_index + max(1, days)
        self.locks[sym] = StockLock(sym, mode, reason, until)
        self._log("SYS", "锁股", f"{sym} 进入 {mode}：{reason}")
        return {"ok": True}

    def unlock_stock(self, symbol: str) -> dict[str, Any]:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        if sym in self.locks:
            del self.locks[sym]
            self._log("SYS", "解锁", f"{sym} 已解除锁定")
        return {"ok": True}

    def kill(self, sid: Optional[str] = None, flatten: bool = False) -> dict[str, Any]:
        """Stage 4 Kill Switch: immediately stop one or all strategies, cancel pending orders, optionally flatten."""
        if sid is not None and sid not in self.strategies:
            return {"ok": False, "err": "策略不存在"}
        targets = [self.strategies[sid]] if sid else list(self.strategies.values())
        cancelled = flattened = pending = 0
        for st in targets:
            st.status = "RETIRED"
            st.retire_reason = "人工停机"
            for o in list(self.eng.user_orders.values()):
                if o.get("strategy") == st.sid and o["status"] in ("已报", "部成", "暂存"):
                    if self.eng.cancel_order(o["oid"]).get("ok"):
                        cancelled += 1
                    else:
                        pending += 1
            if flatten:
                for sym, lot in list((st.lots or {}).items()):
                    m = self.eng.markets.get(sym)
                    h = self.eng.user.holdings.get(sym)
                    lock = self.locks.get(sym)
                    if not m or not h or m.suspended or m.phase != "CONTINUOUS" or (
                            lock and lock.mode in ("PROFIT_LOCK", "MANUAL_HOLD")):
                        continue
                    bid = m.book.best_bid()
                    qty = min(lot["qty"], h.sellable)
                    if bid and qty > 0:
                        result = self.eng.place_order(sym, "SELL", "LIMIT", bid / 100, qty, strategy=st.sid)
                        flattened += int(result.get("ok", False))
            self._log(st.sid, "停机", f"{st.name} 已停止，仅处理本策略订单和持仓")
        return {"ok": True, "killed": len(targets), "flattened": flattened,
                "cancelled": cancelled, "pending": pending}

    def _clock(self):
        return self.eng.day_index * (R.DAY_END - R.T_0930) + max(0, self.eng.t - R.T_0930)

    def on_execution(self, rec, qty, price, fee):
        """Only actual fills change cost and statistics, including delayed fills."""
        sym = rec["symbol"]
        st = self.strategies.get(rec.get("strategy"))
        if st is None:
            if rec["side"] == "卖出":
                # Manual sales consume any unassigned shares first.
                remaining = self.eng.user.holdings[sym].total
                for strategy in self.strategies.values():
                    lot = (strategy.lots or {}).get(sym)
                    if lot:
                        lot["qty"] = min(lot["qty"], remaining)
                        remaining -= lot["qty"]
                        if not lot["qty"]:
                            self._forget(strategy, sym)
            return
        if st.lots is None:
            st.lots = {}
        if rec["side"] == "买入":
            lot = st.lots.setdefault(sym, {"qty": 0, "pnl": 0.0})
            value = lot["qty"] * st.entry_prices.get(sym, 0.0) + price * qty + fee
            lot["qty"] += qty
            st.entry_times.setdefault(sym, self._clock())
            st.entry_prices[sym] = value / lot["qty"]
            return
        lot = st.lots.get(sym)
        if not lot:
            return
        basis = st.entry_prices[sym]
        sold = min(qty, lot["qty"])
        gain = (price - basis) * sold - fee * sold / qty
        st.realized_pnl += gain
        st.peak_pnl = max(st.peak_pnl, st.realized_pnl)
        lot["pnl"] += gain
        lot["qty"] -= sold
        if lot["qty"] == 0:
            st.trades += 1
            if lot["pnl"] > 0:
                st.wins += 1
                st.stop_counts[sym] = 0
            elif lot["pnl"] < 0:
                st.stop_counts[sym] = st.stop_counts.get(sym, 0) + 1
                if st.stop_counts[sym] >= 2 or (1 - price / basis) * 100 >= st.stop_loss_pct * 1.3:
                    self.locks[sym] = StockLock(sym, "RISK_LOCK", "连续亏损或深度止损",
                                                self.eng.day_index + st.risk_lock_days)
            self._log(st.sid, "平仓成交", f"{sym} 本轮扣费后盈亏 {lot['pnl']:+,.2f} 元")
            self._forget(st, sym)

    @staticmethod
    def _forget(st, sym):
        st.lots.pop(sym, None)
        st.entry_times.pop(sym, None)
        st.entry_prices.pop(sym, None)

    # ------------------------------------------------------------------ Execution Loop
    def _gate(self, st, m):
        if m.suspended or m.phase != "CONTINUOUS" or m._phase_accepts():
            return "停牌或非连续竞价"
        if st.exclude_st and m.spec.board == "ST":
            return "排除风险警示股"
        if ((st.universe == "US" and not m.is_us) or (st.universe == "A_SHARE" and m.is_us)
                or (st.universe == "GROWTH" and m.spec.board not in ("CHINEXT", "STAR", "BSE"))
                or (st.universe == "BLUECHIP" and m.spec.style != "large")):
            return "不在策略股票池"
        if self.eng.regulator.stock_tier_level(m.sym) > st.max_surv_tier:
            return "超过监管等级上限"
        lk = self.locks.get(m.sym)
        if lk and lk.mode in ("RISK_LOCK", "MANUAL_BAN") and (lk.until_day < 0 or lk.until_day > self.eng.day_index):
            return lk.reason
        return ""

    def _eligible_market(self, st, m):
        reason = self._gate(st, m)
        if reason == "超过监管等级上限":
            tier = self.eng.regulator.stock_tier_level(m.sym)
            if tier >= 2 and m.sym not in self.locks:
                self.locks[m.sym] = StockLock(m.sym, "RISK_LOCK", TIER_CN.get(tier, "监管关注"),
                                              self.eng.day_index + st.risk_lock_days)
        return not reason

    @staticmethod
    def _factors(m):
        return {"book": m.imbalance(5, credible=True), "flow": m.trade_flow_imbalance(),
                "momentum": m.ret_over(300.0) * 100, "spoof": m.spoof_pressure(),
                "reversion": (1 - m.last_or_prev() / max(1, m.vwap() * 100)) * 100}

    @staticmethod
    def _score(st, f):
        if st.signal == "momentum_breakout":
            return 0.8 * (f["momentum"] + f["book"] + f["flow"])
        if st.signal == "mean_reversion":
            return f["reversion"] + (0.6 if f["flow"] > 0.1 else -0.4)
        return 0.55 * f["book"] + 0.45 * f["flow"]

    def _compute_signal(self, st, m):
        factors = self._factors(m)
        if factors["spoof"] > 0.38:
            st.spoof_blocks += 1
            return -0.5, True
        return self._score(st, factors), False

    def _size(self, st, m):
        ask = m.book.best_ask()
        if not ask:
            return 0, 0
        cap = min(m.up, ask + 1)
        depth = m.book.available_to(BUY, cap, exclude_owner=self.eng.user.aid)
        budget = min(self.eng.user.free_cash * 0.85,
                     self.eng.funding.main_force_own_equity() * st.budget_pct / 100)
        cash = max(0.0, budget - (m.fx_rate if m.is_us else self.eng.user_agents[m.sym].fees.commission_min))
        qty = min(depth, cash / (cap / 100 * m.fx_rate * 1.0005),
                  R.max_order_qty(m.spec.board, m.spec.exchange, False))
        return round_lots(m.spec.board, qty), cap

    def _occupied(self):
        return ({s for s, h in self.eng.user.holdings.items() if h.total} |
                {r["symbol"] for r in self.eng.user_orders.values()
                 if r["side"] == "买入" and r["status"] in ("已报", "部成", "暂存")})

    def decisions(self, sym, sid=None):
        """Observe all presets without starting them or changing locks, counters, or funds."""
        m = self.eng.markets[sym]
        f = self._factors(m)
        occupied = self._occupied()
        rows = []
        for st in self.strategies.values():
            if sid and st.sid != sid:
                continue
            score = self._score(st, f)
            reason = self._gate(st, m)
            quantity, cap = self._size(st, m) if not reason else (0, 0)
            if not reason:
                if sym in occupied:
                    reason = "已有持仓或未完成买单"
                elif len(occupied) >= st.max_positions:
                    reason = "达到持仓数量上限"
                elif st.skip_midday_lull and R.session_regime(self.eng.t)[0] == "MIDDAY_LULL":
                    reason = "午盘休眠"
                elif st.eod_flatten and self.eng.t >= R.T_1457 - 600:
                    reason = "尾盘停止建仓"
                elif f["spoof"] > 0.38:
                    reason = "异常挂单压力过高"
                elif score <= st.entry_threshold:
                    reason = "信号未超过阈值"
                elif not quantity:
                    reason = "可用资金或盘口深度不足"
            rows.append({"sid": st.sid, "name": st.name, "status": st.status, "reason": reason,
                         "score": round(score, 4), "threshold": st.entry_threshold,
                         "qty": quantity if not reason else 0, "cap": cap / 100 if cap else None,
                         "owned": (st.lots or {}).get(sym, {}).get("qty", 0)})
        return {"symbol": sym, "role": self.eng.active_role if not hasattr(self.eng, "_prof") else self.eng._prof.role_id,
                "time": R.clock_str(self.eng.t), "factors": {k: round(v, 5) for k, v in f.items()}, "rows": rows}

    def step(self, dt: float) -> None:
        if R.phase(self.eng.t) != "CONTINUOUS":
            return
        # Expire time-based risk locks on new day; release profit locks if board breaks
        for sym, lk in list(self.locks.items()):
            if lk.mode == "PROFIT_LOCK":
                m = self.eng.markets.get(sym)
                if m and not m.sealed_up():
                    del self.locks[sym]
                    self._log("SYS", "解锁", f"{m.spec.name} 炸板开板，自动解除盈利锁仓")
            elif lk.until_day >= 0 and self.eng.day_index >= lk.until_day:
                del self.locks[sym]

        reg_key, _ = R.session_regime(self.eng.t)
        u_day_cnt, u_1s_cnt = self.eng.regulator.hft_stats("U")

        for st in self.strategies.values():
            if st.status not in ("RUNNING", "THROTTLED"):
                continue

            # Stage 4: HFT redline throttle guard (300/s or 20,000/day)
            if u_day_cnt >= 16000 or u_1s_cnt >= 200:
                if st.status != "THROTTLED":
                    st.status = "THROTTLED"
                    self._log(st.sid, "高频降频", f"接近交易所程序化红线(今日{u_day_cnt}笔)，自动降频保护")
            elif st.status == "THROTTLED" and u_day_cnt < 15000 and u_1s_cnt < 120:
                st.status = "RUNNING"

            cd = st.cooldown_sec * (3.0 if st.status == "THROTTLED" else 1.0)
            if self.eng.t - st.last_eval_t < cd:
                continue
            st.last_eval_t = self.eng.t

            # Stage 4: Check strategy decay / max drawdown auto-retire
            eq = max(1.0, self.eng.funding.main_force_own_equity())
            dd_pct = max(0.0, (st.peak_pnl - st.realized_pnl) / eq * 100.0)
            win_rate = (st.wins / st.trades) if st.trades > 0 else 1.0
            if dd_pct >= st.max_dd_pct:
                st.status = "RETIRED"
                st.retire_reason = f"策略回撤 {dd_pct:.2f}% 触发上限 {st.max_dd_pct:.1f}%，自动离场止血"
                self._log(st.sid, "策略离场", st.retire_reason)
                continue
            if st.trades >= 8 and win_rate < 0.30 and st.realized_pnl < 0:
                st.status = "RETIRED"
                st.retire_reason = f"策略胜率衰减至 {win_rate * 100:.0f}% ({st.wins}/{st.trades}) 且亏损，因子失效自动退场"
                self._log(st.sid, "策略离场", st.retire_reason)
                continue

            # Stage 2 & Stage 3: Manage existing holdings (Lock check + Exit rules)
            for sym, h in list(self.eng.user.holdings.items()):
                if h.total <= 0 or sym not in self.eng.markets or sym not in (st.lots or {}):
                    continue
                m = self.eng.markets[sym]
                if m.suspended:
                    continue
                # Stage 3 Profit Lock: strong limit-up seal -> lock so we don't sell early!
                if st.profit_lock_seal and m.sealed_up() and sym not in self.locks:
                    self.locks[sym] = StockLock(sym, "PROFIT_LOCK", "强势封涨停，盈利锁仓防卖飞", -1)
                    self._log(st.sid, "盈利锁股", f"{m.spec.name} 涨停封板，自动锁定持仓防卖飞")
                    continue
                lk = self.locks.get(sym)
                if lk and lk.mode in ("PROFIT_LOCK", "MANUAL_HOLD"):
                    continue
                if h.sellable <= 0:
                    continue
                entry_cny = st.entry_prices.get(sym) or h.avg_cost()
                if entry_cny <= 0:
                    continue
                cur_cny = (m.last_or_prev() / 100.0) * m.fx_rate
                ret_pct = (cur_cny / entry_cny - 1.0) * 100.0
                held_min = (self._clock() - st.entry_times.get(sym, self._clock())) / 60.0
                sig, _ = self._compute_signal(st, m)

                exit_reason = None
                if ret_pct >= st.take_profit_pct:
                    exit_reason = f"止盈触发 ({ret_pct:+.2f}%)"
                elif ret_pct <= -st.stop_loss_pct:
                    exit_reason = f"止损触发 ({ret_pct:+.2f}%)"
                elif st.eod_flatten and self.eng.t >= R.T_1457 - 300.0:
                    exit_reason = "尾盘自动平仓"
                elif held_min >= st.time_stop_min and ret_pct < 0.4:
                    exit_reason = f"时间止损 (持仓{held_min:.0f}分钟无起色)"
                elif st.signal_reverse_exit and sig < -st.entry_threshold * 1.1 and ret_pct > -st.stop_loss_pct * 0.5:
                    exit_reason = f"微观信号反转 ({sig:.2f})"

                if exit_reason:
                    bid = m.book.best_bid()
                    n = min(h.sellable, st.lots[sym]["qty"])
                    if bid is None or not n or any(o.get("strategy") == st.sid and o["symbol"] == sym and
                            o["side"] == "卖出" and o["status"] in ("已报", "部成", "暂存")
                            for o in self.eng.user_orders.values()):
                        continue
                    r = self.eng.place_order(sym, "SELL", "LIMIT", max(m.dn, bid - 1) / 100, n, strategy=st.sid)
                    if r.get("ok"):
                        st.orders_today += 1
                        self._log(st.sid, "卖出申报", f"{m.spec.name} {n} 股 · {exit_reason}")
                    else:
                        self._log(st.sid, "委托拒绝", r.get("err", "卖出失败"))

            # Stage 1: Entry scan (respect 4-session gate!)
            if st.skip_midday_lull and reg_key == "MIDDAY_LULL":
                continue
            if st.eod_flatten and self.eng.t >= R.T_1457 - 600.0:
                continue
            occupied = self._occupied()
            if len(occupied) >= st.max_positions:
                continue

            best_m = None
            best_sig = st.entry_threshold
            for m in self.eng.markets.values():
                if not self._eligible_market(st, m):
                    continue
                if m.sym in occupied:
                    continue
                if m.sealed_up():
                    continue
                sig, blocked = self._compute_signal(st, m)
                if not blocked and sig > best_sig and self._size(st, m)[0] > 0:
                    best_sig = sig
                    best_m = m

            if best_m is not None:
                qty, cap = self._size(st, best_m)
                r = self.eng.place_order(best_m.sym, "BUY", "LIMIT", cap / 100, qty, strategy=st.sid)
                if r.get("ok"):
                    st.orders_today += 1
                    self._log(st.sid, "买入申报", f"{best_m.spec.name} {qty} 股 · 限价 {cap / 100:.2f} · 信号 {best_sig:.2f}")
                else:
                    self._log(st.sid, "委托拒绝", r.get("err", "买入失败"))

    def end_of_day(self) -> None:
        for st in self.strategies.values():
            st.orders_today = 0
            st.last_eval_t = -1e9

    def snapshot(self) -> dict[str, Any]:
        eq = max(1.0, self.eng.funding.main_force_own_equity())
        u_day, u_1s = self.eng.regulator.hft_stats("U")
        return {
            "hft": {
                "day_orders": u_day, "day_limit": 20000,
                "rate_1s": u_1s, "rate_1s_limit": 300,
                "pct_day": round(u_day / 20000.0 * 100.0, 2),
            },
            "presets": [{"key": k, "name": v["name"], "desc": v["desc"]} for k, v in PRESET_TEMPLATES.items()],
            "strategies": [{
                "sid": s.sid, "name": s.name, "desc": s.desc, "status": s.status,
                "retire_reason": s.retire_reason,
                "universe": s.universe, "signal": s.signal,
                "skip_midday_lull": s.skip_midday_lull, "exclude_st": s.exclude_st,
                "max_surv_tier": s.max_surv_tier, "entry_threshold": s.entry_threshold,
                "take_profit_pct": s.take_profit_pct, "stop_loss_pct": s.stop_loss_pct,
                "time_stop_min": s.time_stop_min, "signal_reverse_exit": s.signal_reverse_exit,
                "eod_flatten": s.eod_flatten, "profit_lock_seal": s.profit_lock_seal,
                "risk_lock_days": s.risk_lock_days, "max_positions": s.max_positions, "cooldown_sec": s.cooldown_sec,
                "budget_pct": s.budget_pct, "max_dd_pct": s.max_dd_pct,
                "trades": s.trades, "wins": s.wins,
                "win_rate_pct": round(s.wins / s.trades * 100.0, 1) if s.trades else 0.0,
                "realized_pnl": round(s.realized_pnl, 2),
                "dd_pct": round(max(0.0, (s.peak_pnl - s.realized_pnl) / eq * 100.0), 2),
                "orders_today": s.orders_today, "spoof_blocks": s.spoof_blocks,
            } for s in self.strategies.values()],
            "locks": [{
                "symbol": lk.symbol,
                "name": self.eng.markets[lk.symbol].spec.name if lk.symbol in self.eng.markets else lk.symbol,
                "mode": lk.mode, "reason": lk.reason,
                "until_day": lk.until_day + 1 if lk.until_day >= 0 else None,
            } for lk in self.locks.values()],
            "log": list(reversed(self.log[-25:])),
        }
