"""条件单与算法单（旧版 /api/v1/algo/* 接回，跑在新引擎上）。

每个身份账户各有一本任务簿。任务只读公开信息（最新价、十档盘口、成交量、涨跌停价、
涨停封单），到点后像你自己下单一样报出普通委托：T+1、价格笼子、涨跌停、单笔上限、
异常交易监控（包括程序化/高频笔数）全部照常适用。

类型
  条件单        价格/涨跌幅/时间到达后下单（到价买入、到价卖出、定时下单）
  止盈止损      持仓的止盈价与止损价二选一（OCO）：一边触发，另一边自动撤销
  回落卖出      移动止损：从启动后的最高价回落 x% 卖出
  反弹买入      从启动后的最低价反弹 x% 买入
  TWAP         在时间段内等分成 N 片报出
  VWAP         按真实分时成交量分布（evidence.INTRADAY_VOL_SHARE）分片
  POV          按市场成交量的固定比例跟量
  冰山          只露出一小部分，成交后再补
  狙击          对手盘在限价内累积到足够数量时一次扫掉
  网格          以锚定价为中心，每跌一格买入、每涨一格卖出（卖出受 T+1 限制）
  配对          两只股票价差偏离历史均值时，卖出偏贵的持仓、买入偏便宜的（A 股不能直接卖空）
  打板          价格逼近涨停且卖一所剩无几时按涨停价扫板；或炸板后回封时跟进
  智能仓位      计算器：按风险预算、止损距离、流动性和资金给出建议数量（不下单）
"""
from __future__ import annotations

from datetime import datetime
import math
import statistics
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .agents import round_lots
from .book import BUY, SELL

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

KINDS = {
    "CONDITIONAL": "条件单", "OCO": "止盈止损", "TRAILING_STOP": "回落卖出", "TRAILING_BUY": "反弹买入",
    "TWAP": "TWAP", "VWAP": "VWAP", "POV": "POV 跟量", "ICEBERG": "冰山", "SNIPER": "狙击",
    "GRID": "网格", "PAIRS": "配对", "BOARD": "打板",
}
LIVE = ("等待触发", "运行中")
CHILD_TTL = 4.0          # an unfilled marketable child is cancelled after this many sim-seconds (IOC-like)
EVAL_EVERY = 1.0         # sim-seconds between evaluations


def _yuan(c: Optional[int]) -> float:
    return round((c or 0) / 100.0, 2)


class AlgoBook:
    def __init__(self, eng: "SimEngine", prof: "Profile") -> None:
        self.eng = eng
        self.prof = prof
        self.tasks: dict[str, dict[str, Any]] = {}
        self._seq = 0
        self._last_eval = -1e9

    # ------------------------------------------------------------------ helpers
    def active_symbols(self) -> set[str]:
        symbols = set()
        for task in self.tasks.values():
            if task["status"] in LIVE:
                symbols.add(task["symbol"])
                if task["kind"] == "PAIRS":
                    symbols.add(task["params"]["symbol_b"])
        return symbols

    def _m(self, sym: str):
        return self.eng.markets.get(sym) or self.eng.ensure_l1(sym)

    def _log(self, t: dict[str, Any], msg: str) -> None:
        t["msg"] = msg
        t["log"].append(f"{self.eng.date} {R.clock_str(self.eng.t)} {msg}")
        if len(t["log"]) > 60:
            del t["log"][:20]

    def _held(self, sym: str) -> tuple[int, int]:
        h = self.prof.account.holdings.get(sym)
        return (h.total, h.sellable) if h else (0, 0)

    def _child_filled(self, t: dict[str, Any]) -> int:
        return sum(int(self.prof.orders[o]["filled"]) for o in t["children"] if o in self.prof.orders)

    def _open_children(self, t: dict[str, Any]) -> list[dict[str, Any]]:
        return [self.prof.orders[o] for o in t["children"]
                if o in self.prof.orders and self.prof.orders[o]["status"] in ("已报", "部成", "暂存")]

    def _cancel_children(self, t: dict[str, Any]) -> None:
        for rec in self._open_children(t):
            self.eng.cancel_order(rec["oid"], role=self.prof.role_id)

    def _qty(self, m, side: int, want: int) -> int:
        """Round to a valid order size; sells are capped by what is sellable (T+1)."""
        board = m.spec.board
        if side == SELL:
            _, sellable = self._held(m.sym)
            want = min(want, sellable)
            if want <= 0:
                return 0
            if board in ("STAR", "BSE", "US") or want == sellable:
                return int(want)                      # odd lots allowed when selling the whole remainder
            return int(want // 100) * 100
        return round_lots(board, want)

    def _marketable_price(self, m, side: int, cap: Optional[int]) -> Optional[int]:
        """Best opposite price, inside the price cage and the user's limit."""
        px = m.book.best_ask() if side == BUY else m.book.best_bid()
        if px is None:
            return None
        lo, hi = R.price_cage(side, m.spec.board, m.book.best_bid(), m.book.best_ask(), m.last, m.prev_close)
        px = max(lo, min(hi, px))
        if cap is not None:
            if side == BUY and px > cap:
                return None
            if side == SELL and px < cap:
                return None
        return max(m.dn, min(m.up, px))

    def _send(self, t: dict[str, Any], m, side: int, price_c: int, qty: int, why: str) -> bool:
        if qty <= 0:
            return False
        r = self.eng.place_order(m.sym, "BUY" if side == BUY else "SELL", "LIMIT", price_c / 100.0, qty,
                                 role=self.prof.role_id)
        if not r.get("ok"):
            self._log(t, f"{why}：委托被拒——{r.get('err', '')}")
            t["rejects"] = t.get("rejects", 0) + 1
            if t["rejects"] >= 3:
                t["status"] = "失败"
            return False
        rec = r["order"]
        rec["algo"] = t["id"]
        t["children"].append(rec["oid"])
        t["child_t"][str(rec["oid"])] = m.t
        self._log(t, f"{why}：{'买入' if side == BUY else '卖出'} {qty} 股 @ {price_c / 100:.2f}")
        return True

    def _reap_ioc(self, t: dict[str, Any], m) -> None:
        for rec in self._open_children(t):
            t0 = t["child_t"].get(str(rec["oid"]), m.t)
            if m.t - t0 >= CHILD_TTL:
                self.eng.cancel_order(rec["oid"], role=self.prof.role_id)

    # ------------------------------------------------------------------ create
    def create(self, kind: str, a: dict[str, Any]) -> dict[str, Any]:
        kind = kind.upper()
        if kind not in KINDS:
            raise ValueError(f"未知的算法类型：{kind}")
        sym = R.normalize_symbol(str(a.get("symbol", "")))
        m = self._m(sym)
        if m is None:
            raise ValueError("该股票不在模拟股票池中")
        raw_side = str(a.get("side", "BUY")).upper()
        if raw_side not in ("BUY", "B", "买入", "SELL", "S", "卖出"):
            raise ValueError("请选择买入或卖出")
        side = BUY if raw_side in ("BUY", "B", "买入") else SELL
        if kind in ("OCO", "TRAILING_STOP"):
            side = SELL
        if kind in ("TRAILING_BUY", "BOARD"):
            side = BUY
        qty = int(str(a.get("qty") or 0))
        if kind in ("OCO", "TRAILING_STOP") and qty == 0:
            qty = self._held(sym)[0]
        if kind not in ("GRID", "PAIRS") and qty <= 0:
            raise ValueError("请填写数量")
        if side == BUY and qty > 0 and round_lots(m.spec.board, qty) != qty:
            raise ValueError("买入总量不符合该板块的申报单位")
        days = int(a["days"]) if a.get("days") not in (None, "") else 1
        if not 1 <= days <= 30:
            raise ValueError("有效天数应在 1 至 30 之间")

        def f(k, d=None):
            value = float(a[k]) if a.get(k) not in (None, "") else d
            if value is not None and not math.isfinite(value):
                raise ValueError("请填写有效数字")
            return value
        p: dict[str, Any] = {}
        if kind == "CONDITIONAL":
            p = {"op": str(a.get("op", "GTE")).upper(), "trigger": f("trigger"), "pct": f("pct"),
                 "at": a.get("at") or None, "limit": f("limit")}
            if sum(p[k] is not None for k in ("trigger", "pct", "at")) != 1:
                raise ValueError("触发价、涨跌幅和时间只能选择一个")
            if p["op"] not in ("GTE", "LTE"):
                raise ValueError("请选择有效的触发方向")
            if p["at"]:
                try:
                    at = datetime.strptime(str(p["at"]), "%H:%M").strftime("%H:%M")
                except ValueError:
                    raise ValueError("时间格式应为 HH:MM") from None
                if not ("09:30" <= at < "11:30" or "13:00" <= at < "14:57"):
                    raise ValueError("定时下单请选择连续竞价时段")
                p["at"] = at
        elif kind == "OCO":
            p = {"take": f("take"), "stop": f("stop")}
            if p["take"] is None or p["stop"] is None or p["take"] <= p["stop"]:
                raise ValueError("止盈价须高于止损价")
        elif kind in ("TRAILING_STOP", "TRAILING_BUY"):
            p = {"pct": f("pct", 3.0), "activate": f("activate"), "extreme": None}
        elif kind in ("TWAP", "VWAP"):
            if not 1 <= int(a.get("slices", 10)) <= 1000:
                raise ValueError("分片数量应在 1 至 1000 之间")
            mins = f("minutes", 30.0)
            start = max(m.t, R.T_0930)
            if mins < 1 or start >= R.T_1457 - 30:
                raise ValueError("分片时长至少 1 分钟，请在 14:56:30 前创建")
            p = {"start": start, "end": min(R.T_1457 - 30, start + mins * 60.0), "slices": int(a.get("slices") or 10),
                 "limit": f("limit"), "done_slices": 0}
        elif kind == "POV":
            rate = f("rate", 10.0)
            if not 1 <= rate <= 30:
                raise ValueError("参与率应在 1% 至 30% 之间")
            p = {"rate": rate / 100.0, "limit": f("limit"), "vol0": m.volume}
        elif kind == "ICEBERG":
            disp = int(a.get("display") or 0)
            if f("price") is None or disp <= 0:
                raise ValueError("冰山单需要限价和每次显示数量")
            if side == BUY and round_lots(m.spec.board, disp) != disp:
                raise ValueError("冰山显示量不符合该板块的申报单位")
            p = {"price": f("price"), "display": disp}
        elif kind == "SNIPER":
            p = {"limit": f("limit"), "min_lots": int(a.get("min_lots") or 10), "max_slice": int(a.get("max_slice") or qty),
                 "until": max(m.t, R.T_0930) + f("minutes", 60.0) * 60.0}
            if p["min_lots"] <= 0 or p["max_slice"] <= 0 or f("minutes", 60.0) < 1:
                raise ValueError("狙击数量与时长必须为正，时长至少 1 分钟")
            if p["limit"] is None:
                raise ValueError("狙击需要限价")
        elif kind == "GRID":
            anchor = f("anchor", m.last_or_prev() / 100.0)
            p = {"anchor": anchor, "step": max(0.2, f("step", 1.0)) / 100.0, "lot": int(a.get("lot") or 100),
                 "lower": f("lower", anchor * 0.85), "upper": f("upper", anchor * 1.15), "max_trades": int(a.get("max_trades") or 20),
                 "level": 0, "trades": 0}
            if not 0 < p["lower"] < anchor < p["upper"] or f("step", 1.0) < 0.2:
                raise ValueError("网格需满足 0 < 下限 < 锚定价 < 上限，格距至少 0.2%")
            if p["lot"] <= 0 or round_lots(m.spec.board, p["lot"]) != p["lot"] or p["max_trades"] <= 0:
                raise ValueError("请检查每格股数和交易次数")
        elif kind == "PAIRS":
            sym_b = R.normalize_symbol(str(a.get("symbol_b", "")))
            mb = self._m(sym_b)
            if mb is None or sym_b == sym:
                raise ValueError("配对需要第二只股票")
            mu, sd = self._pair_stats(m, mb)
            if sd <= 0:
                raise ValueError("历史数据不足，无法计算价差")
            p = {"symbol_b": sym_b, "name_b": mb.spec.name, "entry": f("entry", 2.0), "exit": f("exit", 0.5),
                 "amount": f("amount", 100_000.0), "mu": mu, "sd": sd, "state": 0}
            if not 0 <= p["exit"] < p["entry"] or p["amount"] <= 0:
                raise ValueError("配对入场阈值须大于回归阈值，金额须为正")
        elif kind == "BOARD":
            p = {"mode": str(a.get("mode", "SWEEP")).upper(), "trigger_pct": f("trigger_pct", 99.0),
                 "max_ask_lots": int(a.get("max_ask_lots") or 200), "min_seal_lots": int(a.get("min_seal_lots") or 2000)}
        if any(p.get(k) is not None and p[k] <= 0 for k in ("price", "limit", "trigger", "take", "stop", "activate")):
            raise ValueError("价格必须大于零")
        if kind in ("TRAILING_STOP", "TRAILING_BUY") and not 0 < p["pct"] < 100:
            raise ValueError("回落或反弹比例应在 0% 至 100% 之间")
        self._seq += 1
        tid = f"{self.prof.owner[2:]}{self._seq:03d}"
        t = {"id": tid, "kind": kind, "kind_cn": KINDS[kind], "symbol": sym, "name": m.spec.name,
             "side": "买入" if side == BUY else "卖出", "_side": side, "qty": qty, "params": p,
             "status": "等待触发" if kind in ("CONDITIONAL", "OCO", "TRAILING_STOP", "TRAILING_BUY", "SNIPER", "BOARD", "GRID", "PAIRS")
             else "运行中",
             "created": f"{self.eng.date} {R.clock_str(self.eng.t)}", "expire_day": self.eng.day_index + days - 1,
             "children": [], "child_t": {}, "log": [], "msg": "", "filled": 0}
        self.tasks[tid] = t
        self._log(t, f"已创建（有效 {days} 个交易日）")
        return self.public(t)

    def cancel(self, tid: str) -> dict[str, Any]:
        t = self.tasks.get(tid)
        if t is None:
            raise ValueError("没有这个任务")
        if t["status"] in LIVE:
            self._cancel_children(t)
            t["status"] = "已撤销"
            self._log(t, "已撤销（未成交的子委托一并撤单）")
        return self.public(t)

    # ------------------------------------------------------------------ evaluate
    def step(self) -> None:
        eng = self.eng
        if eng.t - self._last_eval < EVAL_EVERY:
            return
        self._last_eval = eng.t
        for t in list(self.tasks.values()):
            if t["status"] not in LIVE:
                continue
            m = eng.markets.get(t["symbol"])
            if m is None or m.suspended or m.phase != "CONTINUOUS":
                continue
            try:
                getattr(self, "_run_" + t["kind"].lower())(t, m)
            except Exception as e:                      # a task never breaks the engine
                t["status"] = "失败"
                self._log(t, f"运行出错：{e}")
            t["filled"] = self._child_filled(t)

    def end_of_day(self) -> None:
        self._last_eval = -1e9  # the simulation clock returns to zero each morning
        for t in self.tasks.values():
            t["filled"] = self._child_filled(t)
            if t["status"] in LIVE and self.eng.day_index >= t["expire_day"]:
                t["status"] = "已完成" if t["filled"] > 0 else "已过期"
                self._log(t, "到期：当日收盘后失效")
            t["child_t"] = {}
            if t["kind"] == "POV" and t["status"] in LIVE:
                t["params"].update(vol0=0, prior_fills=t["filled"])
            if t["kind"] in ("TWAP", "VWAP", "SNIPER") and t["status"] in LIVE:
                t["status"] = "已完成" if t["filled"] else "已过期"
        done = [k for k, t in self.tasks.items() if t["status"] not in LIVE]
        for k in done[:-200]:
            self.tasks.pop(k, None)

    # one-shot triggers --------------------------------------------------------------
    def _fire(self, t: dict[str, Any], m, why: str, limit: Optional[float] = None) -> None:
        side = t["_side"]
        cap = int(round(limit * 100)) if limit else None
        px = cap if cap is not None else self._marketable_price(m, side, None)
        if px is None:
            return
        q = self._qty(m, side, t["qty"])
        if q <= 0:
            if side == SELL and self._held(m.sym)[0] and self.eng.day_index < t["expire_day"]:
                if t.get("_wait_day") != self.eng.day_index:
                    self._log(t, "持仓锁定或已冻结，等有可卖股份后重新检查触发条件")
                    t["_wait_day"] = self.eng.day_index
                return
            t["status"] = "失败"
            self._log(t, f"{why}，但没有可{'卖' if side == SELL else '买'}数量")
            return
        if self._send(t, m, side, px, q, why):
            t["status"] = "已完成"

    def _run_conditional(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        last = m.last_or_prev() / 100.0
        hit = False
        why = ""
        if p.get("trigger") is not None:
            hit = last >= p["trigger"] if p["op"] == "GTE" else last <= p["trigger"]
            why = f"现价 {last:.2f} {'≥' if p['op'] == 'GTE' else '≤'} {p['trigger']:.2f}"
        elif p.get("pct") is not None:
            pct = (m.last_or_prev() / m.prev_close - 1.0) * 100
            hit = pct >= p["pct"] if p["op"] == "GTE" else pct <= p["pct"]
            why = f"涨跌幅 {pct:+.2f}% {'≥' if p['op'] == 'GTE' else '≤'} {p['pct']:+.2f}%"
        elif p.get("at"):
            hh, mm = (int(x) for x in str(p["at"]).split(":")[:2])
            hit = R.clock_str(m.t)[:5] >= f"{hh:02d}:{mm:02d}"
            why = f"到达 {hh:02d}:{mm:02d}"
        if hit:
            self._fire(t, m, "条件触发（" + why + "）", p.get("limit"))

    def _run_oco(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        last = m.last_or_prev() / 100.0
        if last >= p["take"]:
            self._fire(t, m, f"止盈触发（现价 {last:.2f} ≥ {p['take']:.2f}），止损单自动撤销")
        elif last <= p["stop"]:
            self._fire(t, m, f"止损触发（现价 {last:.2f} ≤ {p['stop']:.2f}），止盈单自动撤销")

    def _run_trailing_stop(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        last = m.last_or_prev() / 100.0
        if p.get("activate") and p["extreme"] is None and last < p["activate"]:
            return
        p["extreme"] = max(p["extreme"] or last, last)
        if last <= p["extreme"] * (1 - p["pct"] / 100.0):
            self._fire(t, m, f"自最高价 {p['extreme']:.2f} 回落 {p['pct']:.1f}%")
        elif t["status"] == "等待触发":
            t["status"] = "运行中"

    def _run_trailing_buy(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        last = m.last_or_prev() / 100.0
        if p.get("activate") and p["extreme"] is None and last > p["activate"]:
            return
        p["extreme"] = min(p["extreme"] or last, last)
        if last >= p["extreme"] * (1 + p["pct"] / 100.0):
            self._fire(t, m, f"自最低价 {p['extreme']:.2f} 反弹 {p['pct']:.1f}%")
        elif t["status"] == "等待触发":
            t["status"] = "运行中"

    # scheduled slicing ---------------------------------------------------------------
    def _schedule_left(self, t: dict[str, Any], m, weights: list[float]) -> int:
        """Shares that should be done by now under the schedule, minus what is done."""
        p = t["params"]
        frac_t = (m.t - p["start"]) / max(1.0, p["end"] - p["start"])
        if frac_t >= 1.0:
            target = t["qty"]
        else:
            n = len(weights)
            k = min(n, int(frac_t * n) + 1)                       # slices that are due
            target = int(t["qty"] * sum(weights[:k]) / sum(weights))
        return target - self._child_filled(t)

    def _slices(self, t: dict[str, Any], m) -> list[float]:
        p = t["params"]
        n = max(1, p["slices"])
        if t["kind"] == "TWAP":
            return [1.0] * n
        # VWAP: real 5-minute volume shares over the task window
        w = []
        for i in range(n):
            tm = p["start"] + (i + 0.5) * (p["end"] - p["start"]) / n
            k = R.slot5(tm)
            w.append(float(ev.INTRADAY_VOL_SHARE[k]) if k is not None else 1.0)
        return w

    def _run_twap(self, t: dict[str, Any], m) -> None:
        self._reap_ioc(t, m)
        if self._open_children(t):
            return
        left = self._schedule_left(t, m, self._slices(t, m))
        done = self._child_filled(t)
        if done >= t["qty"]:
            t["status"] = "已完成"
            self._log(t, f"全部完成：成交 {done} 股")
            return
        if m.t >= t["params"]["end"] + 120:
            t["status"] = "已完成" if done else "已过期"
            self._log(t, f"时间窗结束：成交 {done}/{t['qty']} 股")
            return
        q = self._qty(m, t["_side"], left)
        if q <= 0:
            return
        cap = int(round(t["params"]["limit"] * 100)) if t["params"].get("limit") else None
        px = self._marketable_price(m, t["_side"], cap)
        if px is not None:
            self._send(t, m, t["_side"], px, q, f"{t['kind']} 第 {len(t['children']) + 1} 片")

    _run_vwap = _run_twap

    def _run_pov(self, t: dict[str, Any], m) -> None:
        self._reap_ioc(t, m)
        if self._open_children(t):
            return
        p = t["params"]
        done = self._child_filled(t)
        if done >= t["qty"]:
            t["status"] = "已完成"
            self._log(t, f"全部完成：成交 {done} 股")
            return
        prior = p.get("prior_fills", 0)
        mkt = max(0, m.volume - p["vol0"] - (done - prior))
        want = min(t["qty"], prior + int(mkt * p["rate"] / (1 - p["rate"]))) - done
        q = self._qty(m, t["_side"], want)
        if q <= 0:
            return
        cap = int(round(p["limit"] * 100)) if p.get("limit") else None
        px = self._marketable_price(m, t["_side"], cap)
        if px is not None:
            self._send(t, m, t["_side"], px, q, f"POV 跟量（目标参与率 {p['rate']:.0%}）")

    def _run_iceberg(self, t: dict[str, Any], m) -> None:
        if self._open_children(t):
            return
        done = self._child_filled(t)
        if done >= t["qty"]:
            t["status"] = "已完成"
            self._log(t, f"全部完成：成交 {done} 股")
            return
        q = self._qty(m, t["_side"], min(t["params"]["display"], t["qty"] - done))
        if q > 0:
            px = int(round(t["params"]["price"] * 100))
            self._send(t, m, t["_side"], max(m.dn, min(m.up, px)), q, "冰山补单（只露出一部分）")

    def _run_sniper(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        self._reap_ioc(t, m)
        if self._open_children(t):
            return
        done = self._child_filled(t)
        if done >= t["qty"] or m.t >= p["until"]:
            t["status"] = "已完成" if done else "已过期"
            self._log(t, f"狙击结束：成交 {done}/{t['qty']} 股")
            return
        cap = int(round(p["limit"] * 100))
        side = t["_side"]
        avail = m.book.available_to(side, cap)          # opposite-side shares within the limit
        if avail < p["min_lots"] * 100:
            return
        q = self._qty(m, side, min(t["qty"] - done, p["max_slice"], avail))
        px = self._marketable_price(m, side, cap)
        if q > 0 and px is not None:
            t["status"] = "运行中"
            self._send(t, m, side, cap if side == BUY else cap, q, f"狙击：限价内对手盘 {avail // 100} 手")

    def _run_grid(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        if p["trades"] >= p["max_trades"]:
            t["status"] = "已完成"
            self._log(t, f"已达最大成交次数 {p['max_trades']}")
            return
        if self._open_children(t):
            self._reap_ioc(t, m)
            return
        last = m.last_or_prev() / 100.0
        if not p["lower"] <= last <= p["upper"]:
            return
        lvl = int(math.floor(math.log(last / p["anchor"]) / math.log(1 + p["step"]) + 1e-9)) if last > 0 else 0
        t["status"] = "运行中"
        if lvl < p["level"]:                                    # fell one or more grids: buy
            px = self._marketable_price(m, BUY, None)
            q = self._qty(m, BUY, p["lot"])
            if px is not None and q > 0 and self._send(t, m, BUY, px, q, f"网格：跌到第 {lvl} 格，买入"):
                p["level"], p["trades"] = lvl, p["trades"] + 1
        elif lvl > p["level"]:                                  # rose: sell (T+1: only yesterday's shares)
            q = self._qty(m, SELL, p["lot"])
            px = self._marketable_price(m, SELL, None)
            if q <= 0:
                # keep the level: the grid sells only once shares become sellable (T+1), and a dip back
                # to the same grid must not buy again
                if t.get("_t1_note") != lvl:
                    t["_t1_note"] = lvl
                    self._log(t, f"网格：涨到第 {lvl} 格，但没有可卖股份（T+1），等可卖后再卖")
            elif px is not None and self._send(t, m, SELL, px, q, f"网格：涨到第 {lvl} 格，卖出"):
                p["level"], p["trades"] = lvl, p["trades"] + 1

    def _pair_stats(self, ma, mb) -> tuple[float, float]:
        ca = [b["close"] for b in ma.history[-60:]]
        cb = [b["close"] for b in mb.history[-60:]]
        n = min(len(ca), len(cb))
        if n < 20:
            return 0.0, 0.0
        sp = [math.log(a) - math.log(b) for a, b in zip(ca[-n:], cb[-n:]) if a > 0 and b > 0]
        return statistics.mean(sp), statistics.pstdev(sp)

    def _run_pairs(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        mb = self.eng.markets.get(p["symbol_b"])
        if mb is None or mb.suspended or mb.phase != "CONTINUOUS":
            return
        if self._open_children(t):
            self._reap_ioc(t, m)
            return
        z = (math.log(m.last_or_prev()) - math.log(mb.last_or_prev()) - p["mu"]) / p["sd"]
        t["params"]["z"] = round(z, 2)
        t["status"] = "运行中"
        if p["state"] == 0 and abs(z) >= p["entry"]:
            rich, cheap = (m, mb) if z > 0 else (mb, m)
            sold = self._pair_leg(t, rich, SELL)
            bought = self._pair_leg(t, cheap, BUY)
            if sold or bought:
                p["state"] = 1 if z > 0 else -1
                self._log(t, f"价差 z={z:+.2f} 超过 ±{p['entry']}：卖出偏贵的 {rich.spec.name}（若有持仓），买入偏便宜的 {cheap.spec.name}")
        elif p["state"] != 0 and abs(z) <= p["exit"]:
            p["state"] = 0
            self._log(t, f"价差 z={z:+.2f} 回到 ±{p['exit']} 以内：价差回归，可手动了结")

    def _pair_leg(self, t: dict[str, Any], m, side: int) -> bool:
        px = self._marketable_price(m, side, None)
        if px is None:
            return False
        want = int(t["params"]["amount"] / (px / 100.0))
        q = self._qty(m, side, want)
        return q > 0 and self._send(t, m, side, px, q, f"配对{'卖出' if side == SELL else '买入'} {m.spec.name}")

    def _run_board(self, t: dict[str, Any], m) -> None:
        p = t["params"]
        if m.up <= 0 or m.spec.board == "US":
            return
        last = m.last_or_prev()
        ask1 = m.book.best_ask()
        ask_q = m.book.qty_at(SELL, ask1) if ask1 is not None else 0
        seal = m.book.qty_at(BUY, m.up)                         # 涨停价上的买单（封单），公开盘口可见
        fire = False
        why = ""
        if p["mode"] == "SWEEP":
            if last >= m.up * p["trigger_pct"] / 100.0 and last < m.up and ask_q <= p["max_ask_lots"] * 100:
                fire, why = True, f"逼近涨停（{last / 100:.2f}/{m.up / 100:.2f}），卖一只剩 {ask_q // 100} 手"
        elif p["mode"] == "RESEAL":
            if m.opened_board >= 1 and last >= m.up and seal >= p["min_seal_lots"] * 100:
                fire, why = True, f"炸板 {m.opened_board} 次后回封，封单 {seal // 100} 手"
        if fire:
            q = self._qty(m, BUY, t["qty"])
            if q > 0 and self._send(t, m, BUY, m.up, q, f"打板：{why}，按涨停价报单"):
                t["status"] = "已完成"

    # ------------------------------------------------------------------ views
    def public(self, t: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in t.items() if not k.startswith("_") and k not in ("child_t",)}
        out["filled"] = self._child_filled(t)
        out["log"] = list(reversed(t["log"][-20:]))
        return out

    def list(self) -> list[dict[str, Any]]:
        return [self.public(t) for t in sorted(self.tasks.values(), key=lambda x: x["id"], reverse=True)]

    def state(self) -> dict[str, Any]:
        return {"seq": self._seq, "tasks": {k: {kk: vv for kk, vv in v.items()} for k, v in self.tasks.items()}}

    def load_state(self, d: dict[str, Any]) -> None:
        self._seq = int(d.get("seq", 0))
        self.tasks = {k: dict(v) for k, v in (d.get("tasks") or {}).items()}
        for t in self.tasks.values():
            t["_side"] = BUY if t.get("side") == "买入" else SELL
            t.setdefault("child_t", {})


def smart_size(eng: "SimEngine", prof: "Profile", a: dict[str, Any]) -> dict[str, Any]:
    """智能仓位：按风险预算、止损距离、流动性和可用资金给出建议买入数量（不下单）。"""
    sym = R.normalize_symbol(str(a.get("symbol", "")))
    m = eng.markets.get(sym) or eng.ensure_l1(sym)
    if m is None:
        raise ValueError("该股票不在模拟股票池中")
    entry = float(a.get("entry") or m.last_or_prev() / 100.0)
    stop = float(a.get("stop") or entry * 0.93)
    if not math.isfinite(stop) or not math.isfinite(entry) or not 0 < stop < entry:
        raise ValueError("止损价须低于买入价")
    risk_pct = max(0.1, min(5.0, float(a.get("risk_pct") or 1.0))) / 100.0
    max_pos_pct = max(1.0, min(100.0, float(a.get("max_pos_pct") or 20.0))) / 100.0
    adv_pct = max(0.1, min(20.0, float(a.get("adv_pct") or 2.0))) / 100.0
    acct = prof.account
    equity = max(0.0, prof.equity())
    fx = m.fx_rate
    by_risk = equity * risk_pct / ((entry - stop) * fx)
    held = acct.holdings.get(sym)
    by_pos = max(0.0, equity * max_pos_pct / (entry * fx) - (held.total if held else 0))
    by_liq = m.spec.adv_shares * adv_pct
    by_cash = max(0.0, acct.free_cash - (fx if m.is_us else eng.user_agents[sym].fees.commission_min)) / (entry * fx * 1.0005)
    cands = {"风险预算": by_risk, "单票仓位上限": by_pos, "流动性（日均成交量）": by_liq, "可用资金": by_cash}
    limit_by = min(cands, key=cands.get)
    q = round_lots(m.spec.board, min(cands.values()))
    return {"symbol": sym, "name": m.spec.name, "entry": entry, "stop": stop, "qty": q,
            "amount": round(q * entry * fx, 2), "risk_if_stopped": round(q * (entry - stop) * fx, 2),
            "limited_by": limit_by, "candidates": {k: int(v) for k, v in cands.items()},
            "equity": round(equity, 2),
            "note": "风险预算按净资产计算，单票上限扣除已有持仓，另受日均成交量占比及可用资金约束"}
