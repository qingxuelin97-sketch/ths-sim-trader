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
from .derivatives import DerivativesDesk
from .funding import FundingPressureSystem
from .market import CLASS_CN, StockMarket
from .quant_sys import QuantStrategySystem
from .regulation import Regulator
from .roles import RoleManager
from .universe import INDICES, StockSpec, build_universe, load_index_history, make_spec

try:                                     # whole-market layer needs numpy (also available in Pyodide)
    import numpy as np
    from .market_l0 import IndexBook, WholeMarket, load_universe
except ImportError:                      # pragma: no cover - numpy missing: run the curated stocks only
    np = None
    IndexBook = WholeMarket = None

    def load_universe(*_a, **_k):
        return None

STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "v2_state.json"
L0_STEP = 3.0                     # sim seconds between whole-market (L0) updates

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
                 symbols: Optional[list[str]] = None, whole_market: bool = True,
                 l1_extra_cap: int = 24) -> None:
        from . import browser
        if browser.in_browser():
            # in the browser: a few stocks in full simulation, the rest of the market in the fast layer
            symbols = symbols or browser.BROWSER_SEED
            l1_extra_cap = min(l1_extra_cap, browser.BROWSER_L1_EXTRA)
        self.seed = seed
        self.rng = random.Random(seed)
        self.state_file = state_file
        self._oid = 0
        self.regulator = Regulator(self)
        self.specs: list[StockSpec] = build_universe()
        if symbols:
            self.specs = [s for s in self.specs if s.symbol in symbols]
        self.sigma_market = 0.009
        # 全市场层：沪深京全部 A 股（data/universe/universe.json，tools/fetch_universe.py 生成）
        snap = load_universe() if (whole_market and WholeMarket is not None) else None
        self.l0 = WholeMarket(snap, seed) if snap else None
        self.idx_book = None
        self._hs300 = (snap or {}).get("hs300") or []
        self._np_rng = np.random.default_rng(seed + 7) if np is not None else None
        if self.l0 is not None:
            self.sigma_market = float(self.l0.market_sigma or self.sigma_market)
        if self.l0 is not None:
            # one market factor for everyone: curated stocks take the β estimated against it
            for sp in self.specs:
                i = self.l0.index.get(sp.symbol)
                if i is not None:
                    sp.beta = float(self.l0.beta_m[i])
        self._seed_syms = {s.symbol for s in self.specs}
        self.watchlist: list[str] = [s.symbol for s in self.specs]
        self.l1_extra_cap = l1_extra_cap          # promoted stocks beyond the curated set
        self._focus: dict[str, float] = {}
        self._dormant: dict[str, StockMarket] = {}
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
        last = max([s.history[-1]["date"] for s in self.specs if s.history] +
                   ([self.l0.trade_date] if self.l0 is not None and self.l0.trade_date else []),
                   default="2026-12-16")
        self.last_real_date = last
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
        if self.l0 is not None:
            for sym in self.markets:
                i = self.l0.index.get(sym)
                if i is not None:
                    self.l0.l1[i] = True
            self._load_l0_state()
        for m in self.markets.values():
            self._build_agents(m)
        self.derivatives = DerivativesDesk(self)
        self.funding = FundingPressureSystem(self)
        self.quant_sys = QuantStrategySystem(self)
        self.role_mgr = RoleManager(self)
        sr = getattr(self, "_saved_role", None)
        if isinstance(sr, dict) and sr.get("role_id"):
            from .roles import ROLES
            rid = str(sr["role_id"])
            if rid in ROLES:
                self.role_mgr.role_id = rid
                self.role_mgr.tier_index = int(sr.get("tier", 0))
                self.role_mgr.public_fund_style = str(sr.get("public_fund_style", "equity"))
        self.funding.configure_for_role(self.role_mgr.role_id, self.user_initial)
        self._start_day(first=True)
        for s, h in list(self.user.holdings.items()):       # positions keep full simulation
            if h.total > 0 and s not in self.markets and self.in_market(s):
                self.ensure_l1(s)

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
        P_cny = P * m.fx_rate
        A = spec.adv_shares * P_cny
        V = spec.adv_shares
        g = max(1.0, A / 15e8)
        sR, sQ, sI, sH = ev.TURNOVER_SHARE_TARGET[spec.style]
        if not spec.hot:
            sR += sH * 0.75
            sH *= 0.25
        lot = lot_of(spec.board)
        m.agents = []
        # 散户
        n_r = int(min(25000, max(2000, 5 * sR * A / (g * 0.72 * 82_000.0))))
        divs = (spec.holders or {}).get("dividends")
        dist = CH.build(spec.history, spec.float_shares, spec.board, dividends=divs) if spec.history else None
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
            tick_frac = 1.0 / max(1.0, sig_trade_c)
            touch = max(lot, round_lots(spec.board, vpm * (0.10 + 0.35 * min(1.0, tick_frac)) * 2.0 / n_mm))
            m.agents.append(QuantMM(f"Q{k + 1}.{spec.code}", m, random.Random(rng.random()), base_inv,
                                    base_inv * P_cny * 3.0, touch, h0))
        # 量化短线
        for k in range(2):
            base_inv = max(lot, round_lots(spec.board, 0.1 * sQ * V))
            m.agents.append(QuantAlpha(f"Q{8 + k}.{spec.code}", m, random.Random(rng.random()), base_inv, base_inv * P_cny * 1.5,
                                       max(lot, round_lots(spec.board, 0.06 * vpm)), 0.6))
        # 机构
        n_i = {"large": 12, "mid": 6, "small": 3}[spec.style]
        hold = max(lot, round_lots(spec.board, 20 * sI * V / n_i))
        for k in range(n_i):
            m.agents.append(Institution(f"I{k + 1}.{spec.code}", m, random.Random(rng.random()), hold, hold * P_cny * 1.0))
        # 游资（是否进场按交易日决定，见 _plan_day）
        float_cap = spec.float_shares * P_cny
        n_h = 3 if spec.hot else 1
        m.hot_today = False
        m.hot_late_entry = False
        for k in range(n_h):
            cash = min(2e8, max(2e7, 0.005 * float_cap)) * rng.uniform(0.6, 1.4)
            m.agents.append(HotMoney(f"H{k + 1}.{spec.code}", m, random.Random(rng.random()), cash))
        # 股东：大股东（减持需预披露）与其他产业资本/IPO前股东/个人大户（data/holders 快照）
        holders = build_holders(m, random.Random(rng.random()), dist)
        saved_hs = getattr(self, "_saved_holders", {}).get(m.sym, {})
        for ha in holders:
            st = saved_hs.get(ha.aid)
            if st:
                ha.acct.h(m.sym).old = int(st.get("old", ha.acct.h(m.sym).old))
                ha.sold_log = [(int(d), int(q)) for d, q in st.get("sold_log", [])]
                if "plan" in st and hasattr(ha, "plan"):
                    ha.plan = dict(st["plan"])
        m.agents.extend(holders)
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
        self._dormant.clear()
        self._l0_t, self._l0_dM = 0.0, 0.0
        if self.l0 is not None:
            self._l0_dI = np.zeros(len(self.l0.industries))
            self.l0.start_day(self.day_index, self.date, overnight, self.regime_shock)
            if self.idx_book is None:
                self.idx_book = IndexBook(self.l0, self._hs300)
            else:
                self.idx_book.roll()
        for idx in self.index_state:
            idx["idio"] = 0.0
            idx["last"] = idx["prev_close"] * math.exp(idx["beta"] * self.M)
        self._update_indices()
        suspend = {a["symbol"] for a in self.regulator.announcements
                   if a.get("suspend") and a["day"] == self.day_index - 1}
        for m in self.markets.values():
            m.suspended = (m.sym in suspend) or self.regulator.is_stock_suspended(m.sym)
            m.start_day(self.day_index, self.date, overnight)
            for a in self.regulator.announcements:
                if a["symbol"] == m.sym and a["day"] == self.day_index - 1:
                    m.attention += 1.5
                    m.announcements.append(a)
                    if a.get("belief_shock") and not m.suspended:
                        m.inject_public(float(a["belief_shock"]) * m.sigma, attention=1.5)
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
        if self.l0 is not None:
            self.l0.end_day()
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
        deriv_res = self.derivatives.end_of_day()
        fund_res = self.funding.end_of_day(day_bench.get("sh000300", 0.0))
        self.quant_sys.end_of_day()
        self.role_mgr.end_of_day(deriv_res, fund_res)
        self.save()
        self.emit({"type": "close", "day": self.day_index, "date": self.date})

    @staticmethod
    def _bench_for(spec: StockSpec, b: dict[str, float]) -> float:
        if spec.board == "US":
            return b.get("usSPX", 0.0)
        if spec.board == "BSE":
            return b.get("bj899050", 0.0)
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
            t_new = self.t + h
            if self.l0 is not None:
                # the whole-market layer moves in ~3-second steps (quote tables refresh every 2-3 s)
                self._l0_dM += dM
                self._l0_dI = self._l0_dI + self._industry_moves(k, prev_phase, h)
                due = (int(t_new // L0_STEP) != int(self._l0_t // L0_STEP)
                       or any(self._l0_t < x <= t_new for x in (R.T_0925, R.T_0930, R.T_1457, R.DAY_END)))
                if due:
                    self.l0.step(self._l0_t, t_new, self._l0_dM, self._l0_dI)
                    self._l0_t, self._l0_dM = t_new, 0.0
                    self._l0_dI = np.zeros(len(self.l0.industries))
            for m in self.markets.values():
                plan = getattr(m, "news_plan", None)
                while plan and plan[0][0] <= t_new:
                    _, j, title = plan.pop(0)
                    if not m.suspended:
                        m.inject_news(j, title)
                        self.emit({"type": "news", "symbol": m.sym, "title": title})
                m.step(h, dM)
            self.t = t_new
            if self.l0 is not None and self._l0_t == t_new:
                for sym, m in self.markets.items():
                    if sym in self.l0.index:
                        self.l0.sync_from_l1(sym, m)
                self._update_indices()
            elif self.l0 is None:
                self._update_indices()
            self.derivatives.step(h)
            self.quant_sys.step(h)
            self.role_mgr.step(h)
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

    def jump_to_open(self, live_secs: float = 4.0) -> None:
        """Fast-forward cleanly through 09:15-09:25 call auction and 09:25-09:30 pre-open into live continuous trading."""
        if self.t >= R.T_0930 + live_secs:
            return
        # 1) Build realistic opening call auction in coarse 60s steps, then uncross cleanly at 09:25:00
        while self.t < R.T_0925 - 1e-9:
            h = min(60.0, R.T_0925 - self.t)
            t_new = self.t + h
            if self.l0 is not None:
                self.l0.step(self.t, t_new, 0.0, np.zeros(len(self.l0.industries)))
                self._l0_t = t_new
            for m in self.markets.values():
                m.step(h, 0.0)
            self.t = t_new
        # 2) Jump across dead PRE_OPEN (09:25-09:30) in one clean step to enter CONTINUOUS at 09:30:00
        if self.t < R.T_0930 - 1e-9:
            h = R.T_0930 - self.t
            if self.l0 is not None:
                self.l0.step(self.t, R.T_0930, 0.0, np.zeros(len(self.l0.industries)))
                self._l0_t = R.T_0930
            for m in self.markets.values():
                m.step(h, 0.0)
            self.t = R.T_0930
            if self.l0 is not None:
                for sym, m in self.markets.items():
                    if sym in self.l0.index:
                        self.l0.sync_from_l1(sym, m)
            self._update_indices()
            if self.user_preopen and R.phase(self.t) == "CONTINUOUS":
                q, self.user_preopen = self.user_preopen, []
                for sym, side, otype, price, qty, tmp_id in q:
                    self.user_orders.pop(tmp_id, None)
                    self.place_order(sym, side, otype, price, qty)
        # 3) Run live_secs of real continuous trading so 10-level quotes, ticks, volume, and flow are immediately alive
        if live_secs > 0:
            self.run_until(R.T_0930 + live_secs)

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
        speed = self.speed
        if R.phase(self.t) in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "PRE_OPEN") and not self._user_in_auction():
            # 没有你的竞价委托时，9:15–9:30 快进（集合竞价照常撮合，只是不用干等 15 分钟）
            speed = max(speed, 30.0)
        self.step(real_dt * speed)

    def _user_in_auction(self) -> bool:
        if self.user_preopen:
            return True
        return any(o["status"] in ("已报", "部成") and o.get("date") == self.date
                   for o in self.user_orders.values())

    # ------------------------------------------------------- whole market (L0 ↔ L1)
    def _industry_moves(self, k: Optional[int], phase: str, h: float):
        n = len(self.l0.industries)
        if k is None or phase not in ("CONTINUOUS", "CLOSE_AUCTION"):
            return np.zeros(n)
        var = (self.l0.ind_sigma * self.v_market) ** 2 * ev.INTRADAY_VAR_W[k] / 300.0 * h
        return self._np_rng.standard_normal(n) * np.sqrt(var)

    def _update_indices(self) -> None:
        for idx in self.index_state:
            r = self.idx_book.ratio(idx["symbol"]) if self.idx_book is not None else None
            if r is not None:
                idx["last"] = idx["prev_close"] * r
            else:
                idx["last"] = idx["prev_close"] * math.exp(idx["beta"] * self.M + idx.get("idio", 0.0))

    def in_market(self, sym: str) -> bool:
        return sym in self.markets or (self.l0 is not None and sym in self.l0.index)

    def ensure_l1(self, sym: str) -> Optional[StockMarket]:
        """Full order-book simulation for `sym` (promotes it from the whole-market layer)."""
        m = self.markets.get(sym)
        self._focus[sym] = time.monotonic()
        if m is not None:
            return m
        if self.l0 is None or sym not in self.l0.index:
            return None
        st = self.l0.l1_init_state(sym)
        m = self._dormant.pop(sym, None)
        if m is not None and m.day_index == self.day_index:
            m.adopt_l0(st, self.t)
        else:
            spec = make_spec(sym, self.l0)
            if spec is None:
                return None
            m = StockMarket(spec, self, self.seed * 1000 + 100_000 + self.l0.index[sym])
            last_real = spec.history[-1]["date"] if spec.history else ""
            m.history = list(spec.history) + [b for b in self.l0.bar_history(sym) if b["date"] > last_real]
            m.prev_close = st["prev_close"]
            m.start_day(self.day_index, self.date, 0.0)
            m.adopt_l0(st, self.t)
            self._build_agents(m)
            for a in m.agents:
                a.on_day_start(m)
            self._plan_day(m)
            m.news_plan = [x for x in getattr(m, "news_plan", []) if x[0] > self.t]
            for a in m.agents:
                if hasattr(a, "on_promoted"):
                    a.on_promoted(m)
                p = getattr(a, "parent", None)
                if isinstance(a, Institution) and p and p["start"] < self.t:
                    dur = p["end"] - p["start"]          # an institution's programme starts from now
                    p["start"], p["end"] = self.t, self.t + dur
                    a.next_child = self.t
            if m.phase == "CONTINUOUS":
                for a in m.agents:              # market makers quote at once (no empty book on open)
                    if not isinstance(a, UserAgent):
                        a.step(m, 0.5)
        self.markets[sym] = m
        ua = next((a for a in m.agents if isinstance(a, UserAgent)), None)
        if ua is not None:
            self.user_agents[sym] = ua
        self.l0.l1[self.l0.index[sym]] = True
        self._evict()
        return m

    def _pinned(self, sym: str) -> bool:
        if sym in self._seed_syms or self.l0 is None or sym not in self.l0.index:
            return True
        h = self.user.holdings.get(sym)
        if h is not None and (h.total > 0 or h.frozen > 0):
            return True
        if any(o["symbol"] == sym and o["status"] in ("已报", "部成", "暂存") for o in self.user_orders.values()):
            return True
        return time.monotonic() - self._focus.get(sym, 0.0) < 5.0

    def _evict(self) -> None:
        extra = [s for s in self.markets if s not in self._seed_syms and self.l0 is not None and s in self.l0.index]
        over = len(extra) - self.l1_extra_cap
        if over <= 0:
            return
        cand = sorted((s for s in extra if not self._pinned(s)), key=lambda s: self._focus.get(s, 0.0))
        for s in cand[:over]:
            self.release_l1(s)

    def release_l1(self, sym: str) -> None:
        """Back to the whole-market layer; it continues from the last full-simulation state."""
        if self.l0 is None or sym not in self.l0.index or sym in self._seed_syms:
            return
        m = self.markets.pop(sym, None)
        if m is None:
            return
        self.user_agents.pop(sym, None)
        self.l0.sync_from_l1(sym, m)
        self.l0.copy_minutes_from_l1(sym, m)
        for o in m.book.expire_all():
            m._finish(o, "expired")
        for o in m.cage_pending:
            m._finish(o, "expired")
        m.cage_pending = []
        m.preopen_queue = []
        self.l0.l1[self.l0.index[sym]] = False
        self._dormant[sym] = m
        while len(self._dormant) > 30:
            self._dormant.pop(next(iter(self._dormant)))

    def watch(self, sym: str, action: str) -> list[str]:
        if action == "add" and sym not in self.watchlist and self.in_market(sym):
            self.watchlist.append(sym)
        elif action == "remove" and sym in self.watchlist:
            self.watchlist.remove(sym)
        return self.watchlist

    def _l0_state_file(self) -> Optional[Path]:
        return self.state_file.with_name("v4_l0_state.json") if self.state_file is not None else None

    def _load_l0_state(self) -> None:
        p = self._l0_state_file()
        saved_date = getattr(self, "_saved_date", None)
        if p is None or not saved_date or not p.exists():
            return
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return
        if st.get("date") != saved_date:
            return
        self.l0.load_state(st)
        for sym in self.markets:
            i = self.l0.index.get(sym)
            if i is not None:
                self.l0.pc[i] = self.markets[sym].prev_close / 100.0
        self.l0._limits()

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
            fee = sum(UserAgent.fees.calc(o.side, amt * m.fx_rate))
            f = {"time": R.clock_str(m.t), "date": self.date, "oid": o.oid, "symbol": rec["symbol"],
                 "name": rec["name"], "side": rec["side"], "price": price / 100.0, "qty": qty,
                 "amount": round(amt, 2), "fee": round(fee, 2)}
            self.user_fills.append(f)
            self.user_events.append({"type": "fill", **f})
            self.role_mgr.mm_desk.on_user_fill(rec["symbol"], amt * m.fx_rate)
            self.emit({"type": "user_fill", "fill": f})
        elif kind in ("cancelled", "expired", "stp_cancelled", "rejected"):
            if rec["filled"] == 0:
                rec["status"] = {"expired": "已撤(收盘)", "rejected": "废单"}.get(kind, "已撤")
            elif rec["filled"] < rec["qty"]:
                rec["status"] = "部撤"
            self.emit({"type": "user_order", "order": rec})
        elif kind == "filled":
            rec["status"] = "已成"
        elif kind == "cage_released":
            if rec["status"] == "暂存":
                rec["status"] = "已报"
                rec["msg"] = "价格回到笼子范围内，已进入交易所盘口"
        elif kind == "accept":
            pass

    def place_order(self, symbol: str, side: str, otype: str, price: Optional[float], qty: int) -> dict:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        m = self.markets.get(sym) or self.ensure_l1(sym)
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
            if pc is None or pc > m.up or pc < m.dn:
                return {"ok": False, "err": f"委托价格超出涨跌停限制 [{m.dn / 100:.2f}, {m.up / 100:.2f}]"}
            sellable = self.user.h(sym).sellable if sd == SELL else 0
            err = R.validate_qty(m.spec.board, m.spec.exchange, sd, int(qty), sellable, False)
            if err:
                return {"ok": False, "err": err}
            if sd == BUY:
                queued_cash = sum(
                    (p or 0.0) * q * 1.0005 + UserAgent.fees.commission_min
                    for _, s_, _, p, q, _ in self.user_preopen if s_.upper() in ("BUY", "B", "买入")
                )
                need = (pc / 100.0) * int(qty) * 1.0005 + UserAgent.fees.commission_min
                if need + queued_cash > self.user.free_cash + 1e-6:
                    return {"ok": False, "err": "可用资金不足"}
            else:
                queued_sh = sum(
                    q for sy, s_, _, _, q, _ in self.user_preopen
                    if sy == sym and s_.upper() not in ("BUY", "B", "买入")
                )
                if int(qty) + queued_sh > sellable:
                    return {"ok": False, "err": "可卖数量不足"}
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
        # 9:25-9:30 券商暂存单尚未送至交易所，允许撤回
        if oid < 0:
            before = len(self.user_preopen)
            self.user_preopen = [x for x in self.user_preopen if x[5] != oid]
            if len(self.user_preopen) < before:
                rec["status"] = "已撤"
                rec["msg"] = "开盘前暂存单已撤回"
                return {"ok": True, "order": rec}
            return {"ok": False, "err": "该暂存单已报送或不存在"}
        if not m.cancel(oid):
            ph = R.PHASE_CN.get(m.phase, m.phase)
            return {"ok": False, "err": f"{ph}阶段不接受撤单" if m.phase != "CONTINUOUS" else "撤单失败"}
        return {"ok": True, "order": rec}

    # ------------------------------------------------------------ persistence
    def save(self) -> None:
        if self.state_file is None:
            return
        from .holders import HolderBase
        holder_state: dict[str, dict[str, Any]] = {}
        for s, m in self.markets.items():
            hs: dict[str, Any] = {}
            for a in m.agents:
                if isinstance(a, HolderBase):
                    item: dict[str, Any] = {
                        "old": a.acct.h(s).old,
                        "sold_log": list(a.sold_log),
                    }
                    if getattr(a, "plan", None) is not None:
                        item["plan"] = dict(a.plan)
                    hs[a.aid] = item
            if hs:
                holder_state[s] = hs
        data = {
            "version": 2, "day_index": self.day_index, "date": self.date,
            "user": {"cash": self.user.cash, "realized": self.user.realized_pnl, "fees": self.user.fees_paid,
                     "initial": self.user_initial,
                     "holdings": {s: {"old": h.old + h.new, "cost": h.cost}
                                  for s, h in self.user.holdings.items() if h.total > 0}},
            "fills": self.user_fills[-500:],
            "stocks": {s: {"prev_close": m.prev_close, "fv": m.fv, "belief": m.belief,
                           "vol_z": m.vol_z, "S_slow": m.S_slow,
                           "sim_history": [b for b in m.history if b.get("sim")][-400:]}
                       for s, m in self.markets.items()},
            "holders_state": holder_state,
            "indices": {i["symbol"]: {"prev_close": i["prev_close"],
                                      "sim_history": [b for b in i["history"] if b.get("sim")][-400:]}
                        for i in self.index_state},
            "regulator": {"ledger": self.regulator.ledger,
                          "restrict": [[k[0], k[1], v] for k, v in self.regulator.restrict.items()],
                          "cases": [c for c in self.regulator.cases if c["owner"] == "U"][-200:],
                          "announcements": self.regulator.announcements[-100:],
                          "dev_hist": self.regulator.dev_hist},
            "role": {"role_id": self.role_mgr.role_id, "tier": self.role_mgr.tier_index,
                     "public_fund_style": self.role_mgr.public_fund_style},
            "watchlist": self.watchlist,
        }
        if self.l0 is not None:
            try:
                p = self._l0_state_file()
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.l0.state(), ensure_ascii=False, separators=(",", ":")),
                               encoding="utf-8")
                tmp.replace(p)
            except OSError:
                pass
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
        if d.get("watchlist"):
            self.watchlist = [s for s in d["watchlist"] if self.in_market(s) or s in self.markets]
        if d.get("date", "") <= self.last_real_date:
            # real data is newer than the saved simulation: keep the account, restart prices from real data
            self._apply_account_only(d)
            return
        self._saved_date = d.get("date")
        self.day_index = int(d.get("day_index", 0)) + 1
        self.date = _next_weekday(_dt.date.fromisoformat(d.get("date", self.date))).isoformat()
        self._saved_holders = d.get("holders_state", {})
        self._saved_role = d.get("role")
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
            if "vol_z" in st:
                m.vol_z = float(st["vol_z"])
            if "S_slow" in st:
                m.S_slow = float(st["S_slow"])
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

    def _apply_account_only(self, d: dict) -> None:
        self._saved_holders = {}
        self._saved_role = d.get("role")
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
        rg = d.get("regulator", {})
        self.regulator.ledger = {k: list(v) for k, v in rg.get("ledger", {}).items()}
        self.regulator.cases = rg.get("cases", [])

    def reset(self) -> None:
        p = self._l0_state_file()
        if p is not None and p.exists():
            try:
                p.unlink()
            except OSError:
                pass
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

    # ---------------------------------------------------------- role & workbench actions
    def select_role(self, role_id: str, tier: int = 0, custom_cash: Optional[float] = None,
                    quick_deploy: bool = False) -> dict[str, Any]:
        return self.role_mgr.select_role(role_id, tier, custom_cash, quick_deploy)

    def deriv_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        d = self.derivatives
        rm = self.role_mgr
        if action == "future":
            if not rm.has_tool("index_futures"):
                return {"ok": False, "err": "当前身份/资金档位未解锁股指期货，请在身份大厅升级资金规模或切换角色"}
            r = d.trade_future(str(payload.get("code", "IF")), str(payload.get("side", "SELL")), int(payload.get("qty", 1)))
        elif action == "option":
            if not rm.has_tool("options"):
                return {"ok": False, "err": "当前身份/资金档位未解锁期权工具，请升级资金档位或切换私募/做市角色"}
            r = d.trade_option(
                str(payload.get("underlying", "sh000300")),
                str(payload.get("kind", "PUT")),
                float(payload.get("strike_ratio", 0.95)),
                int(payload.get("qty", 1)),
                int(payload.get("days", 20)),
            )
        elif action == "margin_borrow":
            if not rm.has_tool("margin_short"):
                return {"ok": False, "err": "当前身份/资金档位未解锁融资融券，请升级资金档位或切换角色"}
            r = d.borrow_margin(float(payload.get("amount", 0)))
        elif action == "margin_repay":
            r = d.repay_margin(float(payload.get("amount", 0)))
        elif action == "short_sell":
            if not rm.has_tool("margin_short"):
                return {"ok": False, "err": "当前身份/资金档位未解锁融券做空，请升级资金档位或切换角色"}
            r = d.short_sell(str(payload.get("symbol", "")), int(payload.get("qty", 100)))
        elif action == "cover_short":
            r = d.cover_short(str(payload.get("symbol", "")), int(payload.get("qty", 100)))
        elif action == "sleeve":
            sl = str(payload.get("sleeve", "repo"))
            amt = float(payload.get("amount", 0))
            need_tool = "cb_sleeve" if sl == "cb" else "repo_bond"
            if amt > 0 and not rm.has_tool(need_tool):
                return {"ok": False, "err": f"当前身份/资金档位未解锁 {sl} 配置通道"}
            r = d.allocate_sleeve(sl, amt)
        elif action == "block_trade":
            if not rm.has_tool("block_trade"):
                return {"ok": False, "err": "大宗交易通道需较高资金体量（≥1亿或主力/公募高档位）解锁"}
            r = d.block_trade(str(payload.get("symbol", "")), str(payload.get("side", "BUY")), int(payload.get("qty", 0)))
        elif action == "lend":
            if int(payload.get("qty", 0)) > 0 and not rm.has_tool("sec_lending"):
                return {"ok": False, "err": "当前身份/资金档位未解锁转融通出借"}
            r = d.lend_shares(str(payload.get("symbol", "")), int(payload.get("qty", 0)))
        elif action == "etf_rebalance":
            r = d.rebalance_etf_basket(payload.get("code"), float(payload.get("target_invest", 0.95)))
        elif action == "etf_pcf":
            d.pcf_cash_sub = bool(payload.get("enabled", True))
            r = {"ok": True, "pcf_cash_sub": d.pcf_cash_sub}
        elif action == "etf_select":
            code = str(payload.get("code", "ETF_HS300"))
            from .derivatives import ETF_BASKETS
            if code not in ETF_BASKETS:
                return {"ok": False, "err": "未知 ETF 篮子"}
            d.active_etf = code
            r = {"ok": True, "code": code}
        elif action == "fund_style":
            st = str(payload.get("style", "equity"))
            rm.public_fund_style = "mixed" if st == "mixed" else "equity"
            r = {"ok": True, "style": rm.public_fund_style}
        else:
            return {"ok": False, "err": f"未知衍生品操作: {action}"}
        if r.get("ok"):
            rm._used_deriv = True
        return r

    def funding_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "borrow_peizi":
            if not self.role_mgr.has_tool("peizi_bridge"):
                return {"ok": False, "err": "仅主力/游资角色支持申请场外配资与过桥资金"}
            return self.funding.borrow_peizi(
                float(payload.get("amount", 0)),
                str(payload.get("kind", "peizi")),
                int(payload.get("days", 15)),
            )
        if action == "repay_debt":
            lid = payload.get("lid")
            return self.funding.repay_debt(float(payload.get("amount", 0)), int(lid) if lid is not None else None)
        return {"ok": False, "err": f"未知资金压力操作: {action}"}

    def quant_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        qs = self.quant_sys
        if action == "preset":
            return qs.create_from_preset(str(payload.get("key", "anti_spoof_micro")), bool(payload.get("auto_start", True)))
        if action == "toggle":
            return qs.toggle(str(payload.get("sid", "")), payload.get("run"))
        if action == "update":
            return qs.update_params(str(payload.get("sid", "")), dict(payload.get("params", {})))
        if action == "lock_stock":
            return qs.lock_stock(
                str(payload.get("symbol", "")),
                str(payload.get("mode", "MANUAL_BAN")),
                str(payload.get("reason", "人工锁定")),
                int(payload.get("days", 3)),
            )
        if action == "unlock_stock":
            return qs.unlock_stock(str(payload.get("symbol", "")))
        if action == "kill":
            return qs.kill(payload.get("sid"), bool(payload.get("flatten", False)))
        return {"ok": False, "err": f"未知量化操作: {action}"}

    def mm_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        mm = self.role_mgr.mm_desk
        if action == "toggle_auto":
            mm.auto_quote = not mm.auto_quote if "enabled" not in payload else bool(payload["enabled"])
            return {"ok": True, "auto_quote": mm.auto_quote}
        if action == "set_spread":
            mm.half_spread_bps = max(5.0, min(100.0, float(payload.get("bps", 18.0))))
            return {"ok": True, "half_spread_bps": mm.half_spread_bps}
        if action == "toggle_symbol":
            sym = R.normalize_symbol(str(payload.get("symbol", "")))
            if sym in mm.symbols:
                if len(mm.symbols) > 1:
                    mm.symbols.remove(sym)
            elif sym in self.markets:
                mm.symbols.append(sym)
            return {"ok": True, "symbols": list(mm.symbols)}
        if action == "hedge_futures":
            net_cny = sum(
                self.user.h(s).total * (self.markets[s].last_or_prev() / 100.0) * self.markets[s].fx_rate
                for s in mm.symbols if s in self.markets
            )
            if net_cny < 200_000:
                return {"ok": False, "err": "当前做市多头净头寸较小，无需股指对冲"}
            from .derivatives import FUTURE_SPECS
            c_val = self.derivatives.future_price("IF") * FUTURE_SPECS["IF"]["mult"]
            lots = max(1, int(round(net_cny / max(1.0, c_val))))
            return self.derivatives.trade_future("IF", "SELL", lots)
        return {"ok": False, "err": f"未知做市操作: {action}"}

    def guide_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        rm = self.role_mgr
        if action == "toggle":
            rm.guide_enabled = not rm.guide_enabled if "enabled" not in payload else bool(payload["enabled"])
            return {"ok": True, "enabled": rm.guide_enabled}
        if action == "dismiss_tip":
            tid = str(payload.get("id", ""))
            if tid:
                rm.dismissed_tips.add(tid)
            return {"ok": True}
        if action == "complete_quest":
            qid = str(payload.get("id", ""))
            if qid:
                rm.manual_done_quests.add(qid)
            return {"ok": True}
        return {"ok": False, "err": f"未知引导操作: {action}"}

