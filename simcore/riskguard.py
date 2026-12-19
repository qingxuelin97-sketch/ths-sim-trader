"""Account circuit breaker (账户熔断) and emergency stop (紧急停止).

These are limits the account holder sets on himself, the way a trading desk's risk control does —
not exchange rules.  When a limit is hit, every resting order of the account is cancelled, its
conditional/algo orders and quant strategies are stopped, and from then on the account may only
reduce risk (sell what it holds, buy back what it shorted) until the limit resets: the daily-loss
limit at the next trading day, the drawdown limit and the emergency stop only by hand.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from . import rules as R

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

LIVE = ("已报", "部成", "暂存")


class RiskGuard:
    def __init__(self, eng: "SimEngine", prof: "Profile") -> None:
        self.eng = eng
        self.prof = prof
        self.enabled = True
        self.daily_loss_pct = 5.0          # 当日亏损达到日初权益的 5%
        self.drawdown_pct = 15.0           # 从权益高点回撤 15%
        self.max_orders_per_min = 120      # 每分钟申报+撤单笔数上限
        self.after = "reduce_only"         # 触发后：reduce_only 只许减仓；halt 禁止一切委托
        self.tripped: Optional[dict[str, Any]] = None
        self.kill = False
        self.history: list[dict[str, Any]] = []
        self.day_start = None              # 日初权益
        self.peak = None                   # 权益高点（不含入金/出金）
        self.day = -1
        self._next_check = 0.0
        self._recent: list[float] = []     # 近 60 秒内的申报/撤单时刻（模拟时钟，含日序号）

    # ------------------------------------------------------------------ status
    def _equity(self) -> float:
        return float(self.prof.equity())

    def _adjusted(self, eq: float) -> float:
        return eq - self.prof.statement.net_subscriptions

    def _clock(self) -> float:
        return self.eng.day_index * 100000.0 + self.eng.t

    def new_day(self) -> None:
        eq = self._equity()
        self.day_start = eq
        self.day = self.eng.day_index
        if self.peak is None:
            self.peak = self._adjusted(eq)
        if self.tripped and self.tripped.get("until") == "next_day":
            self.prof.audit("熔断", f"日亏损熔断随新交易日解除（{self.tripped['reason']}）", level="信息")
            self.tripped = None

    def metrics(self) -> dict[str, Any]:
        eq = self._equity()
        if self.day_start is None or self.day != self.eng.day_index:
            self.new_day()
        adj = self._adjusted(eq)
        self.peak = max(self.peak or adj, adj)
        day_loss = max(0.0, (self.day_start - eq) / max(1.0, self.day_start) * 100)
        dd = max(0.0, (self.peak - adj) / max(1.0, self.peak) * 100)
        clock = self._clock()
        rate = sum(1 for x in self._recent if clock - x <= 60.0)
        return {"equity": round(eq, 2), "day_start": round(self.day_start, 2), "day_loss_pct": round(day_loss, 3),
                "peak": round(self.peak, 2), "drawdown_pct": round(dd, 3), "orders_last_min": rate}

    # ------------------------------------------------------------------ hooks
    def note_order(self) -> None:
        """Count a submission or cancellation for the per-minute limit."""
        clock = self._clock()
        self._recent = [x for x in self._recent if clock - x <= 60.0] + [clock]

    def check_order(self, sym: str, side: str, qty: int, reduces: bool) -> Optional[str]:
        """Return a refusal reason or None.  `reduces` = the order can only make the position smaller."""
        if self.day != self.eng.day_index:
            self.new_day()
        if self.kill:
            if self.after == "halt" or not reduces:
                return "账户已紧急停止：只允许减仓（卖出持仓、买券还券），解除后才能开新仓"
        if self.tripped:
            if self.after == "halt":
                return f"账户熔断中（{self.tripped['reason']}）：禁止一切委托"
            if not reduces:
                return f"账户熔断中（{self.tripped['reason']}）：只允许减仓，{self._until_cn()}"
        if self.enabled and self.max_orders_per_min > 0:
            clock = self._clock()
            n = sum(1 for x in self._recent if clock - x <= 60.0)
            if n >= self.max_orders_per_min:
                return f"本账户风控：近 1 分钟申报+撤单已达 {n} 笔（上限 {self.max_orders_per_min} 笔/分钟），请稍后再报"
        return None

    def _until_cn(self) -> str:
        return "下一交易日自动解除" if self.tripped and self.tripped.get("until") == "next_day" else "需手动解除"

    def step(self) -> None:
        if self.day != self.eng.day_index:
            self.new_day()
        if not self.enabled or self.tripped or R.phase(self.eng.t) == "CLOSED":
            return
        if self.eng.t < self._next_check and self.day == self.eng.day_index:
            return
        self._next_check = self.eng.t + 5.0
        m = self.metrics()
        if self.daily_loss_pct > 0 and m["day_loss_pct"] >= self.daily_loss_pct:
            self.trip("日亏损", f"当日亏损 {m['day_loss_pct']:.2f}%（上限 {self.daily_loss_pct:g}%）", "next_day")
        elif self.drawdown_pct > 0 and m["drawdown_pct"] >= self.drawdown_pct:
            self.trip("回撤", f"从高点回撤 {m['drawdown_pct']:.2f}%（上限 {self.drawdown_pct:g}%）", "manual")

    # ------------------------------------------------------------------ actions
    def _stop_everything(self) -> dict[str, int]:
        eng, prof = self.eng, self.prof
        algos = 0
        from .algos import LIVE as ALGO_LIVE
        for tid, t in list(prof.algos.tasks.items()):
            if t.get("status") in ALGO_LIVE:
                try:
                    prof.algos.cancel(tid)
                    algos += 1
                except ValueError:
                    pass
        strategies = 0
        for sid, stg in list(prof.quant_sys.strategies.items()):
            if stg.status in ("RUNNING", "THROTTLED"):     # 只停正在运行的策略，暂停的不动
                try:
                    prof.quant_sys.toggle(sid, run=False)
                    strategies += 1
                except Exception:                          # a stop never breaks the engine
                    pass
        cancelled = 0
        for o in list(prof.orders.values()):
            if o["status"] in LIVE and eng.cancel_order(o["oid"], role=prof.role_id).get("ok"):
                cancelled += 1
        return {"orders": cancelled, "algos": algos, "strategies": strategies}

    def trip(self, kind: str, reason: str, until: str) -> dict[str, Any]:
        done = self._stop_everything()
        self.tripped = {"kind": kind, "reason": reason, "until": until, "date": self.eng.date,
                        "time": R.clock_str(self.eng.t), **done}
        self.history.append(dict(self.tripped))
        self.history = self.history[-100:]
        msg = (f"{reason}，已撤单 {done['orders']} 笔、停止条件单/算法单 {done['algos']} 个、"
               f"量化策略 {done['strategies']} 个；{'禁止一切委托' if self.after == 'halt' else '只允许减仓'}，{self._until_cn()}")
        self.prof.audit("熔断", msg, level="严重")
        self.prof.events.append({"type": "risk_guard", "title": f"账户熔断：{kind}", "detail": msg,
                                 "date": self.eng.date, "time": R.clock_str(self.eng.t)})
        return {"ok": True, "msg": msg}

    def emergency_stop(self) -> dict[str, Any]:
        done = self._stop_everything()
        self.kill = True
        msg = (f"紧急停止：已撤单 {done['orders']} 笔、停止条件单/算法单 {done['algos']} 个、量化策略 {done['strategies']} 个；"
               "解除前只允许减仓")
        self.history.append({"kind": "紧急停止", "reason": "手动", "until": "manual", "date": self.eng.date,
                             "time": R.clock_str(self.eng.t), **done})
        self.prof.audit("熔断", msg, level="严重")
        return {"ok": True, "msg": msg}

    def reset(self) -> dict[str, Any]:
        if not self.tripped and not self.kill:
            return {"ok": True, "msg": "账户没有处于熔断或紧急停止状态"}
        was = "紧急停止" if self.kill else self.tripped["kind"] + "熔断"
        self.tripped = None
        self.kill = False
        eq = self._equity()
        self.peak = self._adjusted(eq)                     # 重新起算回撤，避免解除后立刻再次触发
        self.day_start = eq if self.day == self.eng.day_index else self.day_start
        self.prof.audit("熔断", f"手动解除{was}；回撤从当前权益重新起算", level="信息")
        return {"ok": True, "msg": f"已解除{was}"}

    def configure(self, a: dict[str, Any]) -> dict[str, Any]:
        def num(key, lo, hi):
            if key not in a or a[key] in ("", None):
                return None
            v = float(a[key])
            if not lo <= v <= hi:
                raise ValueError(f"{key} 应在 {lo} 至 {hi} 之间")
            return v
        dl, dd, rate = num("daily_loss_pct", 0, 100), num("drawdown_pct", 0, 100), num("max_orders_per_min", 0, 100000)
        if dl is not None:
            self.daily_loss_pct = dl
        if dd is not None:
            self.drawdown_pct = dd
        if rate is not None:
            self.max_orders_per_min = int(rate)
        if "enabled" in a:
            self.enabled = str(a["enabled"]).lower() in ("1", "true", "yes")
        if a.get("after") in ("reduce_only", "halt"):
            self.after = a["after"]
        self.prof.audit("风控设置", f"熔断设置：日亏损 {self.daily_loss_pct:g}%，回撤 {self.drawdown_pct:g}%，"
                                    f"每分钟 {self.max_orders_per_min} 笔，触发后{'禁止一切委托' if self.after == 'halt' else '只许减仓'}"
                                    f"{'' if self.enabled else '（已关闭自动熔断）'}")
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        metrics = self.metrics()                          # rolls the day first (may lift a daily-loss stop)
        return {"enabled": self.enabled, "daily_loss_pct": self.daily_loss_pct, "drawdown_pct": self.drawdown_pct,
                "max_orders_per_min": self.max_orders_per_min, "after": self.after, "kill": self.kill,
                "tripped": self.tripped, "history": list(reversed(self.history))[:50], "metrics": metrics,
                "note": "账户熔断和紧急停止是账户自己设的风控线（交易台常见做法），不是交易所规则。"}
