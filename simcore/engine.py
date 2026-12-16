"""Simulation engine: clock, market factor, all stocks, the user account."""
from __future__ import annotations

import datetime as _dt
import json
import math
import random
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Optional

from . import chips as CH
from . import evidence as ev
from . import rules as R
from .accounts import Account
from .holders import build_holders
from .retail import RetailPopulation
from .agents import (HotMoney, Institution, QuantAlpha, QuantMM, UserAgent,
                     lot_of, round_lots)
from .book import BUY, SELL, Order
from .market import CLASS_CN, StockMarket
from .regulation import Regulator
from .universe import INDICES, StockSpec, build_universe, load_index_history

STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "v2_state.json"

NEWS_POS = ["签订重大合同", "业绩预增公告", "获得政府补助", "新产品发布", "回购股份计划", "行业政策利好"]
NEWS_NEG = ["股东减持计划", "业绩预亏公告", "收到监管问询函", "重要客户流失", "行业政策收紧", "诉讼风险提示"]
NEWS_HOT = ["概念题材发酵", "龙虎榜游资抢筹", "热门板块联动"]


def _next_weekday(d: _dt.date) -> _dt.date:
    d = d + _dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += _dt.timedelta(days=1)
    return d


class SimEngine:
    def __init__(self, seed: int = 20261217, user_cash: float = 1_000_000.0,
                 state_file: Optional[Path] = STATE_FILE, load_state: bool = True,
                 symbols: Optional[list[str]] = None) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.state_file = state_file
        self._oid = 0
        self.regulator = Regulator(self)
        self.specs: list[StockSpec] = build_universe()
        if symbols:
            self.specs = [s for s in self.specs if s.symbol in symbols]
        self.sigma_market = 0.009
        self.gap_frac_market = ev.OVERNIGHT_SD_FRAC
        self.market_z = 0.0             # market volatility regime (AR(1) log-vol)
        self.v_market = 1.0
        self.regime_shock = 0.0
        self.M = 0.0                    # market factor (log) since previous close
        self.speed = 1.0
        self.paused = False
        self.auto_next_day = True
        self.closed_wait = 0.0
        self.day_index = 0
        last = max((s.history[-1]["date"] for s in self.specs if s.history), default="2026-12-16")
        self.date = _next_weekday(_dt.date.fromisoformat(last)).isoformat()
        self.t = 0.0
        self.user = Account("U", "U", user_cash)
        self.user_initial = user_cash
        self.user_orders: dict[int, dict[str, Any]] = {}
        self.user_fills: list[dict[str, Any]] = []
        self.user_events: deque = deque(maxlen=200)
        self.user_preopen: list[tuple] = []
        self.listeners: list[Callable[[dict], None]] = []
        self.index_state = []
        for sym, name, beta in INDICES:
            hist = load_index_history(sym)
            pc = hist[-1]["close"] if hist else {"sz399006": 2464.51, "sh000688": 1347.97}.get(sym, 1000.0)
            self.index_state.append({"symbol": sym, "name": name, "beta": beta, "prev_close": pc,
                                     "last": pc, "idio": 0.0, "history": hist[-250:]})
        self.markets: dict[str, StockMarket] = {}
        self.user_agents: dict[str, UserAgent] = {}
        saved = self._load() if (load_state and state_file is not None) else None
        for i, spec in enumerate(self.specs):
            m = StockMarket(spec, self, seed * 1000 + i)
            self.markets[spec.symbol] = m
        if saved:
            self._apply_saved(saved)
        for m in self.markets.values():
            self._build_agents(m)
        self._start_day(first=True)

    # ------------------------------------------------------------------ util
    def next_oid(self) -> int:
        self._oid += 1
        return self._oid

    def emit(self, ev_: dict) -> None:
        for cb in list(self.listeners):
            try:
                cb(ev_)
            except Exception:
                pass

    # ------------------------------------------------------------ calibration
    def _build_agents(self, m: StockMarket) -> None:
        spec = m.spec
        rng = random.Random(self.rng.random())
        P = m.prev_close / 100.0
        A = spec.adv_shares * P
        V = spec.adv_shares
        g = max(1.0, A / 15e8)
        sR, sQ, sI, sH = ev.TURNOVER_SHARE_TARGET[spec.style]
        if not spec.hot:
            sR += sH * 0.75
            sH *= 0.25
        lot = lot_of(spec.board)
        m.agents = []
        # 散户
        n_r = int(min(40000, max(2000, 5 * sR * A / (g * 0.72 * 82_000.0))))
        dist = CH.build(spec.history, spec.float_shares, spec.board) if spec.history else None
        m.chips0 = dist
        retail = RetailPopulation("R", m, random.Random(rng.random()), n_r, g, sR * A, dist)
        m.agents.append(retail)
        # 量化做市
        vpm = V / 240.0
        n_trades = A / (g * 60_000.0)
        sig_trade_c = spec.sigma_d * m.prev_close / math.sqrt(max(100.0, n_trades))
        h0 = max(0.5, 0.9 * sig_trade_c)
        n_mm = {"large": 4, "mid": 3, "small": 2}[spec.style]
        for k in range(n_mm):
            base_inv = max(lot, round_lots(spec.board, 0.6 * sQ * V / n_mm))
            # queue-depth scale: large-tick stocks (spread = 1 tick) carry minutes of volume per level
            tick_frac = 1.0 / max(1.0, sig_trade_c)
            touch = max(lot, round_lots(spec.board, vpm * (0.10 + 0.35 * min(1.0, tick_frac)) * 2.0 / n_mm))
            m.agents.append(QuantMM(f"Q{k + 1}.{spec.code}", m, random.Random(rng.random()), base_inv,
                                    base_inv * P * 3.0, touch, h0))
        # 量化短线
        for k in range(2):
            base_inv = max(lot, round_lots(spec.board, 0.1 * sQ * V))
            m.agents.append(QuantAlpha(f"Q{8 + k}.{spec.code}", m, random.Random(rng.random()), base_inv, base_inv * P * 1.5,
                                       max(lot, round_lots(spec.board, 0.06 * vpm)), 0.6))
        # 机构
        n_i = {"large": 12, "mid": 6, "small": 3}[spec.style]
        hold = max(lot, round_lots(spec.board, 20 * sI * V / n_i))
        for k in range(n_i):
            m.agents.append(Institution(f"I{k + 1}.{spec.code}", m, random.Random(rng.random()), hold, hold * P * 1.0))
        # 游资（是否进场按交易日决定，见 _plan_day）
        float_cap = spec.float_shares * P
        n_h = 3 if spec.hot else 1
        m.hot_today = False
        m.hot_late_entry = False
        for k in range(n_h):
            cash = min(2e8, max(2e7, 0.005 * float_cap)) * rng.uniform(0.6, 1.4)
            m.agents.append(HotMoney(f"H{k + 1}.{spec.code}", m, random.Random(rng.random()), cash))
        # 股东：大股东（减持需预披露）与其他产业资本/IPO前股东/个人大户（data/holders 快照）
        m.agents.extend(build_holders(m, random.Random(rng.random()), dist))
        ua = UserAgent(self.user, self._on_user_event)
        m.agents.append(ua)
        self.user_agents[m.sym] = ua
        # institutions trade a small cap only now and then: scale by real institutional float holdings
        from .holders import classify
        inst_pct = sum(c["pct"] for c in classify(spec) if c["kind"] == "inst")
        inst_scale = {"large": 1.0, "mid": 0.8, "small": 0.4}[spec.style] * (0.6 if inst_pct < 2.0 else 1.0)
        m.calib = {"g": g, "n_retail": n_r, "h0_c": h0, "shares_target": (sR, sQ, sI, sH),
                   "n_inst": n_i, "n_hot": n_h, "inst_scale": inst_scale, "inst_top10_pct": round(inst_pct, 2)}

    def _plan_day(self, m: StockMarket) -> None:
        """Institution parent orders and the day's news schedule."""
        rng = random.Random(self.rng.random())
        sR, sQ, sI, sH = m.calib["shares_target"]
        insts = [a for a in m.agents if isinstance(a, Institution)]
        mean_q = 0.037
        n_p = 2 * sI / mean_q * m.calib.get("inst_scale", 1.0)
        p_each = min(1.0, n_p / max(1, len(insts)))
        # 主力是否在场：游资按「股票×交易日」进出；多数股票、多数交易日没有游资 [HOT-PRESENCE]
        hist = m.history[-4:]
        lim_up_yday = bool(hist) and len(hist) >= 2 and hist[-1]["close"] >= R.price_limits(
            int(round(hist[-2]["close"] * 100)), m.spec.board)[1] / 100.0 - 0.005
        r3 = hist[-1]["close"] / hist[0]["close"] - 1.0 if len(hist) >= 4 and hist[0]["close"] > 0 else 0.0
        stay = ev.HOT_STAY_HOT if m.spec.hot else ev.HOT_STAY_COLD
        enter = ev.HOT_ENTER_HOT if m.spec.hot else ev.HOT_ENTER_COLD
        enter *= 1.0 + 2.0 * max(0.0, m.attention - 1.0) + (4.0 if lim_up_yday else 0.0) + 6.0 * max(0.0, r3 - 0.08)
        p_hot = stay if getattr(m, "hot_today", False) else enter
        m.hot_today = rng.random() < min(0.95, p_hot)
        m.hot_late_entry = rng.random() < 0.3
        val = (m.fv - m.belief) / max(1e-6, m.sigma)
        for a in insts:
            if rng.random() > p_each:
                continue
            z = 0.6 * math.tanh(val) + 0.8 * rng.gauss(0, 1)
            side = BUY if z > 0 else SELL
            q = int(m.V * min(0.10, rng.lognormvariate(math.log(0.025), 0.9)))
            start = R.T_0930 + rng.uniform(0, 4.0 * 3600) * rng.random()
            dur = rng.uniform(40, 200) * 60
            a.assign_parent(m, side, q, start, dur, urgency=rng.uniform(0.25, 0.55))
        k = 0
        lam = 0.8 if m.spec.hot else 0.45
        m.news_plan = []
        while rng.random() < lam / (1 + k):
            k += 1
            t = R.T_0930 + rng.uniform(0, R.T_1457 - R.T_0930 - 600)
            if rng.random() < 0.15:
                # major news: a few typical daily moves, capped in absolute size
                j = math.copysign(rng.uniform(2.5, 4.0), rng.gauss(0.2 if m.spec.hot else 0, 1)) * min(m.sigma, 0.025)
            else:
                j = rng.gauss(0, 1.0) * m.sigma
            pool = NEWS_POS if j > 0 else NEWS_NEG
            if m.spec.hot and j > 0 and rng.random() < 0.5:
                pool = NEWS_HOT
            m.news_plan.append((t, j, rng.choice(pool)))
        m.news_plan.sort()

    # -------------------------------------------------------------- day cycle
    def _start_day(self, first: bool = False) -> None:
        self.t = 0.0
        self.M = 0.0
        # market volatility regime (shared shock also feeds each stock's regime)
        phi, sd = ev.VOL_REGIME_PHI, ev.VOL_REGIME_SD
        self.regime_shock = self.rng.gauss(0.0, 1.0)
        self.market_z = phi * self.market_z + math.sqrt(1.0 - phi * phi) * self.regime_shock
        self.v_market = math.exp(sd * self.market_z - sd * sd)
        overnight = self.rng.gauss(0.0, self.gap_frac_market * self.sigma_market * self.v_market)
        self.M = overnight
        self.regulator.new_day()
        for idx in self.index_state:
            idx["idio"] = 0.0
            idx["last"] = idx["prev_close"] * math.exp(idx["beta"] * self.M)
        suspend = {a["symbol"] for a in self.regulator.announcements
                   if a.get("suspend") and a["day"] == self.day_index - 1}
        for m in self.markets.values():
            m.suspended = m.sym in suspend
            m.start_day(self.day_index, self.date, overnight)
            for a in self.regulator.announcements:
                if a["symbol"] == m.sym and a["day"] == self.day_index - 1:
                    m.attention += 1.5
                    m.announcements.append(a)
            self._plan_day(m)
        self.emit({"type": "day", "day": self.day_index, "date": self.date})

    def _end_day(self) -> None:
        day_bench: dict[str, float] = {}
        for idx in self.index_state:
            day_bench[idx["symbol"]] = idx["last"] / idx["prev_close"] - 1.0
        for m in self.markets.values():
            bench = self._bench_for(m.spec, day_bench)
            self.regulator.end_of_day(m, bench)
            m.end_day()
        for idx in self.index_state:
            bar = {"date": self.date, "open": idx["prev_close"], "high": max(idx["prev_close"], idx["last"]),
                   "low": min(idx["prev_close"], idx["last"]), "close": idx["last"], "volume": 0, "amount": 0,
                   "sim": True}
            idx["history"].append(bar)
            idx["prev_close"] = idx["last"]
        self.user.roll_day()
        for o in list(self.user_orders.values()):
            if o["status"] in ("已报", "部成", "暂存"):
                o["status"] = "已撤(收盘)" if o["filled"] == 0 else "部撤(收盘)"
        self.save()
        self.emit({"type": "close", "day": self.day_index, "date": self.date})

    @staticmethod
    def _bench_for(spec: StockSpec, b: dict[str, float]) -> float:
        if spec.board == "STAR":
            return b.get("sh000688", 0.0)
        if spec.board == "CHINEXT":
            return b.get("sz399006", 0.0)
        if spec.exchange == "SZ":
            return b.get("sz399001", 0.0)
        return b.get("sh000001", 0.0)

    def next_day(self) -> None:
        if self.t < R.DAY_END:
            self.run_until(R.DAY_END)
        self.day_index += 1
        self.date = _next_weekday(_dt.date.fromisoformat(self.date)).isoformat()
        self._start_day()

    # ------------------------------------------------------------------ clock
    def step(self, dt: float) -> None:
        """Advance every stock by dt sim-seconds (in ≤0.5 s slices)."""
        if self.t >= R.DAY_END:
            return
        remaining = dt
        while remaining > 1e-9 and self.t < R.DAY_END:
            h = min(0.5, remaining, R.DAY_END - self.t)
            prev_phase = R.phase(self.t)
            k = R.slot5(self.t)
            if k is not None and prev_phase in ("CONTINUOUS", "CLOSE_AUCTION"):
                var = (self.sigma_market * self.v_market) ** 2 * (1.0 - self.gap_frac_market ** 2)
                dM = self.rng.gauss(0.0, math.sqrt(var * ev.INTRADAY_VAR_W[k] / 300.0 * h))
            else:
                dM = 0.0
            self.M += dM
            for idx in self.index_state:
                idx["idio"] += self.rng.gauss(0.0, 0.002 * math.sqrt(h / R.DAY_END))
                idx["last"] = idx["prev_close"] * math.exp(idx["beta"] * self.M + idx["idio"])
            t_new = self.t + h
            for m in self.markets.values():
                plan = getattr(m, "news_plan", None)
                while plan and plan[0][0] <= t_new:
                    _, j, title = plan.pop(0)
                    if not m.suspended:
                        m.inject_news(j, title)
                        self.emit({"type": "news", "symbol": m.sym, "title": title})
                m.step(h, dM)
            self.t = t_new
            remaining -= h
            if self.user_preopen and R.phase(self.t) == "CONTINUOUS":
                q, self.user_preopen = self.user_preopen, []
                for sym, side, otype, price, qty, tmp_id in q:
                    self.user_orders.pop(tmp_id, None)
                    self.place_order(sym, side, otype, price, qty)
        if self.t >= R.DAY_END:
            self._end_day()

    def run_until(self, t_target: float) -> None:
        while self.t < min(t_target, R.DAY_END) - 1e-9:
            self.step(min(30.0, t_target - self.t))

    def tick_realtime(self, real_dt: float) -> None:
        if self.paused:
            return
        if self.t >= R.DAY_END:
            if self.auto_next_day:
                self.closed_wait += real_dt
                if self.closed_wait >= 20.0:
                    self.closed_wait = 0.0
                    self.next_day()
            return
        self.step(real_dt * self.speed)

    # ------------------------------------------------------------- user side
    def _on_user_event(self, kind: str, o: Order, qty: int, price: int) -> None:
        rec = self.user_orders.get(o.oid)
        if rec is None:
            return
        if kind == "fill":
            amt = qty * price / 100.0
            rec["filled"] += qty
            rec["amount"] += amt
            rec["avg_price"] = round(rec["amount"] / rec["filled"], 3)
            rec["status"] = "已成" if rec["filled"] >= rec["qty"] else "部成"
            m = self.markets[rec["symbol"]]
            fee = sum(UserAgent.fees.calc(o.side, amt))
            f = {"time": R.clock_str(m.t), "date": self.date, "oid": o.oid, "symbol": rec["symbol"],
                 "name": rec["name"], "side": rec["side"], "price": price / 100.0, "qty": qty,
                 "amount": round(amt, 2), "fee": round(fee, 2)}
            self.user_fills.append(f)
            self.user_events.append({"type": "fill", **f})
            self.emit({"type": "user_fill", "fill": f})
        elif kind in ("cancelled", "expired", "stp_cancelled", "rejected"):
            if rec["filled"] == 0:
                rec["status"] = {"expired": "已撤(收盘)", "rejected": "废单"}.get(kind, "已撤")
            elif rec["filled"] < rec["qty"]:
                rec["status"] = "部撤"
            self.emit({"type": "user_order", "order": rec})
        elif kind == "filled":
            rec["status"] = "已成"
        elif kind == "accept":
            pass

    def place_order(self, symbol: str, side: str, otype: str, price: Optional[float], qty: int) -> dict:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        m = self.markets.get(sym)
        if m is None:
            return {"ok": False, "err": "该股票不在模拟股票池中"}
        sd = BUY if side.upper() in ("BUY", "B", "买入") else SELL
        otype = (otype or "LIMIT").upper()
        pc = int(round(price * 100)) if (price is not None and otype == "LIMIT") else None
        ua = self.user_agents[sym]
        rec = {"oid": 0, "symbol": sym, "name": m.spec.name, "side": "买入" if sd == BUY else "卖出",
               "otype": otype, "otype_cn": R.ORDER_TYPES.get(otype, otype),
               "price": (pc / 100.0) if pc else None, "qty": int(qty), "filled": 0, "amount": 0.0,
               "avg_price": 0.0, "status": "已报", "time": R.clock_str(m.t), "date": self.date, "msg": ""}
        if m.phase == "PRE_OPEN":
            if otype != "LIMIT":
                return {"ok": False, "err": "开盘前仅接受限价委托"}
            rec["oid"] = -(len(self.user_preopen) + 1) - 1000 * self.day_index
            rec["status"] = "暂存"
            rec["msg"] = "9:25-9:30 交易所不接收申报，已暂存，9:30 自动报送"
            self.user_orders[rec["oid"]] = rec
            self.user_preopen.append((sym, side, otype, price, qty, rec["oid"]))
            return {"ok": True, "order": rec}
        oid_peek = self._oid + 1
        rec["oid"] = oid_peek
        self.user_orders[oid_peek] = rec
        r = m.submit(ua, "U", "U", sd, otype, pc, int(qty), "user", validate_lots=True)
        o = r.get("order")
        if not r.get("ok") or o is None:
            self.user_orders.pop(oid_peek, None)
            return {"ok": False, "err": r.get("err", r.get("msg", "委托失败"))}
        if o.oid != oid_peek:
            self.user_orders.pop(oid_peek, None)
            rec["oid"] = o.oid
            self.user_orders[o.oid] = rec
        if rec["price"] is None:
            rec["price"] = o.price / 100.0
        if r.get("msg"):
            rec["msg"] = r["msg"]
        if o in m.cage_pending:
            rec["status"] = "暂存"
        return {"ok": True, "order": rec}

    def cancel_order(self, oid: int) -> dict:
        rec = self.user_orders.get(oid)
        if rec is None:
            return {"ok": False, "err": "委托不存在"}
        m = self.markets[rec["symbol"]]
        if rec["status"] not in ("已报", "部成", "暂存"):
            return {"ok": False, "err": "该委托当前状态不可撤"}
        if not m.cancel(oid):
            ph = R.PHASE_CN.get(m.phase, m.phase)
            return {"ok": False, "err": f"{ph}阶段不接受撤单" if m.phase != "CONTINUOUS" else "撤单失败"}
        return {"ok": True, "order": rec}

    # ------------------------------------------------------------ persistence
    def save(self) -> None:
        if self.state_file is None:
            return
        data = {
            "version": 2, "day_index": self.day_index, "date": self.date,
            "user": {"cash": self.user.cash, "realized": self.user.realized_pnl, "fees": self.user.fees_paid,
                     "initial": self.user_initial,
                     "holdings": {s: {"old": h.old + h.new, "cost": h.cost}
                                  for s, h in self.user.holdings.items() if h.total > 0}},
            "fills": self.user_fills[-500:],
            "stocks": {s: {"prev_close": m.prev_close, "fv": m.fv, "belief": m.belief,
                           "sim_history": [b for b in m.history if b.get("sim")][-400:]}
                       for s, m in self.markets.items()},
            "indices": {i["symbol"]: {"prev_close": i["prev_close"],
                                      "sim_history": [b for b in i["history"] if b.get("sim")][-400:]}
                        for i in self.index_state},
            "regulator": {"ledger": self.regulator.ledger,
                          "restrict": [[k[0], k[1], v] for k, v in self.regulator.restrict.items()],
                          "cases": [c for c in self.regulator.cases if c["owner"] == "U"][-200:],
                          "announcements": self.regulator.announcements[-100:],
                          "dev_hist": self.regulator.dev_hist},
        }
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.state_file)
        except OSError:
            pass

    def _load(self) -> Optional[dict]:
        try:
            if self.state_file and self.state_file.exists():
                d = json.loads(self.state_file.read_text(encoding="utf-8"))
                if d.get("version") == 2:
                    return d
        except Exception:
            return None
        return None

    def _apply_saved(self, d: dict) -> None:
        self.day_index = int(d.get("day_index", 0)) + 1
        self.date = _next_weekday(_dt.date.fromisoformat(d.get("date", self.date))).isoformat()
        u = d.get("user", {})
        self.user.cash = float(u.get("cash", self.user.cash))
        self.user.realized_pnl = float(u.get("realized", 0.0))
        self.user.fees_paid = float(u.get("fees", 0.0))
        self.user_initial = float(u.get("initial", self.user_initial))
        for s, h in u.get("holdings", {}).items():
            x = self.user.h(s)
            x.old = int(h["old"])
            x.cost = float(h["cost"])
        self.user_fills = d.get("fills", [])
        for s, st in d.get("stocks", {}).items():
            m = self.markets.get(s)
            if m is None:
                continue
            m.prev_close = int(st["prev_close"])
            m.fv = float(st.get("fv", m.fv))
            m.belief = float(st.get("belief", m.belief))
            m.history = [b for b in m.history if not b.get("sim")] + st.get("sim_history", [])
            m.dn, m.up = R.price_limits(m.prev_close, m.spec.board)
        for i in self.index_state:
            st = d.get("indices", {}).get(i["symbol"])
            if st:
                i["prev_close"] = float(st["prev_close"])
                i["last"] = i["prev_close"]
                i["history"] = [b for b in i["history"] if not b.get("sim")] + st.get("sim_history", [])
        rg = d.get("regulator", {})
        self.regulator.ledger = {k: list(v) for k, v in rg.get("ledger", {}).items()}
        self.regulator.restrict = {(a, b): int(c) for a, b, c in rg.get("restrict", [])}
        self.regulator.cases = rg.get("cases", [])
        self.regulator.announcements = rg.get("announcements", [])
        self.regulator.dev_hist = {k: list(v) for k, v in rg.get("dev_hist", {}).items()}

    def reset(self) -> None:
        if self.state_file and self.state_file.exists():
            try:
                self.state_file.unlink()
            except OSError:
                pass

    # ---------------------------------------------------------- regulation
    def on_regulatory_case(self, case: dict) -> None:
        if case["owner"] == "U":
            self.user_events.append({"type": "regulation", **case})
        self.emit({"type": "regulation", "case": case})
