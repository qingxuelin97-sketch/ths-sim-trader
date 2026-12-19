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
from .derivatives import DerivativesDesk, step_futures_basis
from .funding import FundingPressureSystem
from .market import CLASS_CN, StockMarket
from .quant_sys import QuantStrategySystem
from .live import LiveDesk
from .mainforce import MainForceManager
from .profiles import ROLE_OWNER, Profile, is_user, role_of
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
    arena = None  # created on first use, also the default for pre-arena checkpoints

    def get_arena(self):
        if self.arena is None:
            from .arena import Arena
            self.arena = Arena()
        return self.arena

    # game layer (class defaults also cover checkpoints written before it existed)
    control = None              # ControlBook: shareholder meetings and control contests
    game_events = True          # random events, including the market-wide black swan (fiction)
    _game_rng = None

    def __init__(self, seed: int = 20261217, user_cash: float = 1_000_000.0,
                 state_file: Optional[Path] = STATE_FILE, load_state: bool = True,
                 symbols: Optional[list[str]] = None, whole_market: bool = True,
                 l1_extra_cap: int = 24) -> None:
        from . import browser
        if browser.in_browser():
            # in the browser: a few stocks in full simulation, the rest of the market in the fast layer
            symbols = symbols or browser.BROWSER_SEED
            l1_extra_cap = min(l1_extra_cap, browser.BROWSER_L1_EXTRA)
        self.state_file = state_file
        saved = self._load() if load_state and state_file is not None else None
        if saved and saved.get("version") == 3:
            from .checkpoint import restore
            restore(self, saved)
            return
        self.seed = seed
        self.rng = random.Random(seed)
        self._oid = 0
        self.regulator = Regulator(self)
        self.mainforce = MainForceManager(self)
        self.live = LiveDesk(self)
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
        self._l0_dS, self._style_on = 0.0, 0.0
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
        # 快进（跑到收盘 / 下一交易日）：按时间预算分块推进，不冻结界面
        self.ff_target: Optional[float] = None
        self.ff_then: Optional[str] = None            # "next_day" → open the next trading day after the close
        self._ff_released: list[str] = []
        self._ff_stage = ""                            # "" running | "next_day" | "open" (next morning's auction)
        self.day_index = 0
        last = max([s.history[-1]["date"] for s in self.specs if s.history] +
                   ([self.l0.trade_date] if self.l0 is not None and self.l0.trade_date else []),
                   default="2026-12-16")
        self.last_real_date = last
        self.date = _next_weekday(_dt.date.fromisoformat(last)).isoformat()
        self.t = 0.0
        self.fut_basis: dict[str, float] = {"IF": -0.004, "IH": -0.002, "IC": -0.008, "IM": -0.011, "ES": 0.001}
        # 本人名下的身份账户（每个身份独立账户，切换身份不清空；监管视为关联账户）
        self.us_halt_until = -1.0          # 美股全市场熔断（标普500 跌 7%/13%/20%）
        self.us_halt_reason = ""
        self.mwcb_level = 0
        self.profiles: dict[str, Profile] = {}
        self.active_role = "main_force"
        self._tmp_oid = 0
        self.profiles["main_force"] = Profile(self, "main_force", 0, user_cash)
        self.listeners: list[Callable[[dict], None]] = []
        self.index_state = []
        for sym, name, beta in INDICES:
            hist = load_index_history(sym)
            pc = hist[-1]["close"] if hist else {"sz399006": 2464.51, "sh000688": 1347.97}.get(sym, 1000.0)
            self.index_state.append({"symbol": sym, "name": name, "beta": beta, "prev_close": pc,
                                     "last": pc, "idio": 0.0, "history": hist[-250:]})
        self.markets: dict[str, StockMarket] = {}
        self.user_agents: dict[str, UserAgent] = {}
        for i, spec in enumerate(self.specs):
            m = StockMarket(spec, self, seed * 1000 + i)
            m.style_exp = self._style_exp(spec.symbol)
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
        for prof in self.profiles.values():
            prof.funding.configure_for_role(prof.role_id, prof.initial)
            prof.statement.open(prof.funding.own_equity_init)
        self._start_day(first=True)
        for prof in list(self.profiles.values()):          # positions keep full simulation
            for s in sorted(prof.algos.active_symbols()):
                self.ensure_l1(s)
            for s, h in list(prof.account.holdings.items()):
                if h.total > 0 and s not in self.markets and self.in_market(s):
                    self.ensure_l1(s)
            if prof.statement.migrated:
                prof.statement.day_start = prof.equity()
                prof.statement.points.clear()
                prof.statement.sample(prof)

    # ------------------------------------------------------------------ role accounts
    @property
    def prof(self) -> Profile:
        return self.profiles[self.active_role]

    def profile_of_owner(self, owner: str) -> Optional[Profile]:
        rid = role_of(owner)
        return self.profiles.get(rid) if rid else None

    def _account_of(self, owner: str) -> Account:
        p = self.profile_of_owner(owner)
        return p.account if p is not None else self.prof.account

    def _get_user(self) -> Account:
        return self.prof.account

    def _set_user(self, v: Account) -> None:
        v.statement = self.prof.statement
        self.prof.account = v

    user = property(_get_user, _set_user)
    user_orders = property(lambda s: s.prof.orders, lambda s, v: setattr(s.prof, "orders", v))
    user_fills = property(lambda s: s.prof.fills, lambda s, v: setattr(s.prof, "fills", v))
    user_events = property(lambda s: s.prof.events, lambda s, v: setattr(s.prof, "events", v))
    user_preopen = property(lambda s: s.prof.preopen, lambda s, v: setattr(s.prof, "preopen", v))
    user_initial = property(lambda s: s.prof.initial, lambda s, v: setattr(s.prof, "initial", v))
    derivatives = property(lambda s: s.prof.derivatives, lambda s, v: setattr(s.prof, "derivatives", v))
    funding = property(lambda s: s.prof.funding, lambda s, v: setattr(s.prof, "funding", v))
    quant_sys = property(lambda s: s.prof.quant_sys, lambda s, v: setattr(s.prof, "quant_sys", v))
    role_mgr = property(lambda s: s.prof.role, lambda s, v: setattr(s.prof, "role", v))

    def all_user_accounts(self) -> list[Account]:
        return [p.account for p in self.profiles.values()]

    def person_holding(self, sym: str) -> int:
        """本人全部身份账户合计持股（一致行动/关联账户合并计算）。"""
        return sum(p.account.h(sym).total for p in self.profiles.values() if sym in p.account.holdings)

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
        from .browser import in_browser
        # Keep the same aggregate funding and T+1 rules in the smaller browser population.
        n_orig = n_r
        if in_browser():
            n_r = min(1200, n_orig)
        divs = (spec.holders or {}).get("dividends")
        dist = CH.build(spec.history, spec.float_shares, spec.board, dividends=divs) if spec.history else None
        m.chips0 = dist
        retail = RetailPopulation("R", m, random.Random(rng.random()), n_r, g, sR * A, dist)
        # Pace retail orders to the stock's real tape: same turnover in k× as many orders of 1/k the size,
        # so the share of 3-second snapshots with a trade matches the cached sample or the turnover fit.
        k = ev.retail_split(spec.symbol, A, spec.board == "ST")
        retail.mean_amt /= k
        retail.base_rate *= k
        retail.split = k
        if n_orig > n_r:
            scale = n_orig / n_r
            retail.scale = scale          # each browser account stands for `scale` real ones
            for i in range(n_r):
                retail.cash[i] *= scale
                retail.debt[i] *= scale
                if retail.old[i]:
                    retail.old[i] = max(lot, round_lots(spec.board, retail.old[i] * scale))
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
        self._attach_user_agent(m)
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
        self.mainforce.plan_day(m)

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
        if not first:
            from .career import FICTION, market_black_swan
            swan = market_black_swan(self)
            if swan is not None:
                overnight += swan
                for p_ in self.profiles.values():
                    c_ = p_.get_career()
                    c_.stats["swan_quarter"] = True
                    c_._event("swan", "黑天鹅：突发利空冲击全市场",
                              f"隔夜消息面突变（虚构），大盘低开约 {swan * 100:.1f}%。", level="error")
        self.M = overnight
        self.regulator.new_day()
        self.us_halt_until, self.us_halt_reason, self.mwcb_level = -1.0, "", 0
        self._dormant.clear()
        self._l0_t, self._l0_dM, self._l0_dS = 0.0, 0.0, 0.0
        # 大小盘风格：隔夜部分（与市场因子同样按隔夜方差占比）
        self._style_on = (float(self._np_rng.standard_normal()) * self.gap_frac_market * self.v_market
                          if self._np_rng is not None else 0.0)
        if self.l0 is not None:
            self._l0_dI = np.zeros(len(self.l0.industries))
            self.l0.start_day(self.day_index, self.date, overnight, self.regime_shock, self._style_on)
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
            m.start_day(self.day_index, self.date, overnight, self._style_on)
            for a in self.regulator.announcements:
                if a["symbol"] == m.sym and a["day"] == self.day_index - 1:
                    m.attention += 1.5
                    m.announcements.append(a)
                    if a.get("belief_shock") and not m.suspended:
                        m.inject_public(float(a["belief_shock"]) * m.sigma, attention=1.5)
            self._plan_day(m)
        self.emit({"type": "day", "day": self.day_index, "date": self.date})

    def _attach_user_agent(self, m: StockMarket) -> UserAgent:
        ua = UserAgent(self._account_of, self._on_user_event)
        m.agents.append(ua)
        self.user_agents[m.sym] = ua
        return ua

    def _end_day(self) -> None:
        day_bench: dict[str, float] = {}
        for idx in self.index_state:
            day_bench[idx["symbol"]] = idx["last"] / idx["prev_close"] - 1.0
        for m in self.markets.values():
            bench = self._bench_for(m.spec, day_bench)
            self.regulator.end_of_day(m, bench)
        # 龙虎榜 and person-level housekeeping need today's prices before the day rolls
        self.regulator.end_of_day_person(day_bench)
        self.mainforce.on_day_end()
        for m in self.markets.values():
            m.end_day()
        if self.l0 is not None:
            self.l0.end_day()
        for idx in self.index_state:
            bar = {"date": self.date, "open": idx["prev_close"], "high": max(idx["prev_close"], idx["last"]),
                   "low": min(idx["prev_close"], idx["last"]), "close": idx["last"], "volume": 0, "amount": 0,
                   "sim": True}
            idx["history"].append(bar)
            idx["prev_close"] = idx["last"]
        for prof in self.profiles.values():
            prof.account.roll_day()
            # Expire stock orders without releasing collateral on open contracts.
            prof.account.frozen_cash = prof.derivatives.locked_margin()
            prof.preopen = []
            for o in list(prof.orders.values()):
                if o["status"] in ("已报", "部成", "暂存"):
                    o["status"] = "已撤(收盘)" if o["filled"] == 0 else "部撤(收盘)"
            deriv_res = prof.derivatives.end_of_day()
            fund_res = prof.funding.end_of_day(day_bench.get("sh000300", 0.0))
            prof.quant_sys.end_of_day()
            prof.role.end_of_day(deriv_res, fund_res)
            prof.algos.end_of_day()
            prof.statement.sample(prof, close=True)
            prof.get_career().end_of_day()
        self.get_control().end_of_day()
        if self.arena is not None:
            self.arena.end_of_day(self)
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

    @staticmethod
    def _bench_for_symbol(sym: str, board: str, b: dict[str, float]) -> float:
        if board == "BSE":
            return b.get("bj899050", 0.0)
        if board == "STAR":
            return b.get("sh000688", 0.0)
        if board == "CHINEXT":
            return b.get("sz399006", 0.0)
        if sym.startswith("sz"):
            return b.get("sz399001", 0.0)
        return b.get("sh000001", 0.0)

    def total_shares(self, sym: str) -> float:
        """总股本（股）：F10 快照优先，其次全市场数据，最后用流通股本近似。"""
        m = self.markets.get(sym)
        if m is not None:
            ts = (m.spec.holders or {}).get("total_shares")
            if ts:
                return float(ts)
        if self.l0 is not None and sym in self.l0.index:
            return float(self.l0.total_shares[self.l0.index[sym]])
        return float(m.spec.float_shares) if m is not None else 0.0

    def next_day(self) -> None:
        if self.t < R.DAY_END:
            self.run_until(R.DAY_END)
        for prof in self.profiles.values():
            prof.statement.day_start = prof.equity() - prof.statement.net_subscriptions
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
                dS = (float(self._np_rng.standard_normal()) * self.v_market
                      * math.sqrt((1.0 - self.gap_frac_market ** 2) * ev.INTRADAY_VAR_W[k] / 300.0 * h)
                      if self._np_rng is not None else 0.0)
            else:
                dM = dS = 0.0
            self.M += dM
            for idx in self.index_state:
                idx["idio"] += self.rng.gauss(0.0, 0.002 * math.sqrt(h / R.DAY_END))
            t_new = self.t + h
            if self.l0 is not None:
                # the whole-market layer moves in ~3-second steps (quote tables refresh every 2-3 s)
                self._l0_dM += dM
                self._l0_dS += dS
                self._l0_dI = self._l0_dI + self._industry_moves(k, prev_phase, h)
                due = (int(t_new // L0_STEP) != int(self._l0_t // L0_STEP)
                       or any(self._l0_t < x <= t_new for x in (R.T_0925, R.T_0930, R.T_1457, R.DAY_END)))
                if due:
                    self.l0.step(self._l0_t, t_new, self._l0_dM, self._l0_dI, self._l0_dS)
                    self._l0_t, self._l0_dM, self._l0_dS = t_new, 0.0, 0.0
                    self._l0_dI = np.zeros(len(self.l0.industries))
            for m in self.markets.values():
                plan = getattr(m, "news_plan", None)
                while plan and plan[0][0] <= t_new:
                    _, j, title = plan.pop(0)
                    if not m.suspended:
                        m.inject_news(j, title)
                        self.emit({"type": "news", "symbol": m.sym, "title": title})
                m.step(h, dM, dS)
            self.t = t_new
            if self.l0 is not None and self._l0_t == t_new:
                for sym, m in self.markets.items():
                    if sym in self.l0.index:
                        self.l0.sync_from_l1(sym, m)
                self._update_indices()
            elif self.l0 is None:
                self._update_indices()
            step_futures_basis(self, h)
            self._mwcb_check()
            for prof in list(self.profiles.values()):
                if self.t < R.DAY_END and self.t >= prof.statement.next_sample:
                    prof.statement.sample(prof)
                prof.quant_sys.step(h)
                prof.role.step(h)
                if prof.algos.tasks:
                    prof.algos.step()
                if prof.alert_rules:
                    from .price_alerts import evaluate
                    evaluate(self, prof)
                prof.get_guard().step()
            if self.arena is not None:
                self.arena.step(self)
            remaining -= h
            if R.phase(self.t) == "CONTINUOUS":
                self._release_preopen()
        if self.t >= R.DAY_END:
            self._end_day()

    def run_until(self, t_target: float) -> None:
        while self.t < min(t_target, R.DAY_END) - 1e-9:
            self.step(min(30.0, t_target - self.t))

    def jump_to_open(self, live_secs: float = 4.0) -> None:
        """Fast-forward cleanly through 09:15-09:25 call auction and 09:25-09:30 pre-open into live continuous trading."""
        while not self._open_chunk(live_secs):
            pass

    def _open_chunk(self, live_secs: float = 4.0) -> bool:
        """One coarse piece of jump_to_open; True once continuous trading is live."""
        if self.t >= R.T_0930 + live_secs - 1e-9:
            return True
        # 1) Build realistic opening call auction in coarse 60s steps, then uncross cleanly at 09:25:00
        if self.t < R.T_0925 - 1e-9:
            h = min(60.0, R.T_0925 - self.t)
            t_new = self.t + h
            if self.l0 is not None:
                self.l0.step(self.t, t_new, 0.0, np.zeros(len(self.l0.industries)))
                self._l0_t = t_new
            for m in self.markets.values():
                m.step(h, 0.0)
            self.t = t_new
            return False
        # 2) Jump across dead PRE_OPEN (09:25-09:30) in one clean step to enter CONTINUOUS at 09:30:00
        if self.t < R.T_0930 - 1e-9:
            h = R.T_0930 - self.t
            if self.l0 is not None:
                self.l0.step(self.t, R.T_0930, 0.0, np.zeros(len(self.l0.industries)))
                self._l0_t = R.T_0930
            # stay in PRE_OPEN until 09:29:59.5, then enter continuous trading with a normal 0.5 s slice:
            # one step landing on 09:30:00 would give every agent 5 minutes of continuous-trading flow at once
            for m in self.markets.values():
                if h > 0.5:
                    m.step(h - 0.5, 0.0)
                m.step(min(h, 0.5), 0.0)
            self.t = R.T_0930
            if self.l0 is not None:
                for sym, m in self.markets.items():
                    if sym in self.l0.index:
                        self.l0.sync_from_l1(sym, m)
            self._update_indices()
            if R.phase(self.t) == "CONTINUOUS":
                self._release_preopen()
            return False
        # 3) Run live_secs of real continuous trading so 10-level quotes, ticks, volume, and flow are immediately alive
        if live_secs > 0:
            self.run_until(R.T_0930 + live_secs)
        return True

    # ------------------------------------------------------------------ fast-forward
    FF_BUDGET_SEC = 0.25          # wall-clock compute per tick while fast-forwarding

    def _ff_keep(self, sym: str) -> bool:
        """Stocks that stay in full simulation while fast-forwarding: anything you hold or have orders in,
        an active AI main force, US stocks (not in the whole-market layer) and the stock on screen."""
        if self.l0 is None or sym not in self.l0.index:
            return True
        if self.arena is not None and self.arena.needs_quotes(self, sym):
            return True
        for prof in self.profiles.values():
            if prof.needs_quotes(sym):
                return True
            h = prof.account.holdings.get(sym)
            if h is not None and (h.total > 0 or h.frozen > 0):
                return True
            if any(o["symbol"] == sym and o["status"] in ("已报", "部成", "暂存") for o in prof.orders.values()):
                return True
        if self.mainforce.active_in(sym):
            return True
        return time.monotonic() - self._focus.get(sym, 0.0) < 5.0

    def start_fast_forward(self, target: float = R.DAY_END, then: Optional[str] = None) -> dict:
        """Run to `target` as fast as possible without blocking: the other fully simulated stocks pause
        their order books (the whole-market layer moves them) and resume, same state, just before the close."""
        if self.t >= R.DAY_END:
            if then == "next_day":                    # already closed: roll the day, auction in slices
                self.ff_target, self.ff_then, self._ff_stage = R.T_0930 + 4.0, None, "next_day"
            return {"ok": True, "done": then != "next_day"}
        self._ff_stage = ""
        self.ff_target = min(float(target), R.DAY_END)
        self.ff_then = then
        if self.l0 is not None:
            for sym in list(self.markets):
                if not self._ff_keep(sym):
                    self._release(sym, force=True)
                    self._ff_released.append(sym)
        return {"ok": True, "done": False, "released": len(self._ff_released)}

    def cancel_fast_forward(self) -> None:
        if self.ff_target is None:
            return
        if self._ff_stage == "open":
            self.jump_to_open(4.0)                    # do not leave the market half-way through the auction
        self.ff_target, self.ff_then, self._ff_stage = None, None, ""
        self._ff_restore()

    def _ff_restore(self) -> None:
        for sym in self._ff_released:
            if sym not in self.markets:
                self.ensure_l1(sym)
        self._ff_released = []

    def _ff_tick(self) -> None:
        tgt = self.ff_target
        assert tgt is not None
        t_wall = time.perf_counter()
        if self._ff_stage == "open":                               # next morning's call auction, in slices
            while time.perf_counter() - t_wall < self.FF_BUDGET_SEC:
                if self._open_chunk(4.0):
                    self.ff_target, self._ff_stage = None, ""
                    break
            return
        if self._ff_stage == "next_day":
            self.closed_wait = 0.0
            self.next_day()                                        # day roll only; the auction follows
            self._ff_stage = "open"
            return
        stop = tgt if tgt < R.DAY_END else R.DAY_END - 1.0        # resume paused stocks just before the close
        while self.t < stop - 1e-9 and time.perf_counter() - t_wall < self.FF_BUDGET_SEC:
            self.step(min(30.0, stop - self.t))
        if self.t >= stop - 1e-9:
            self._ff_restore()
            if tgt >= R.DAY_END and self.t < R.DAY_END:
                self.step(R.DAY_END - self.t)                      # the last second, with every stock back
            then, self.ff_then = self.ff_then, None
            if then == "next_day" and self.t >= R.DAY_END:
                self._ff_stage = "next_day"
            else:
                self.ff_target = None

    def tick_realtime(self, real_dt: float) -> None:
        if self.ff_target is not None:
            self._ff_tick()
            return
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

    def _mwcb_check(self) -> None:
        """US market-wide circuit breakers on the S&P 500 ([US-LULD]): −7% / −13% before the last 35
        minutes halt trading 15 minutes; −20% at any time halts for the rest of the day."""
        spx = next((i for i in self.index_state if i["symbol"] == "usSPX"), None)
        if spx is None or R.phase(self.t) != "CONTINUOUS":
            return
        drop = 1.0 - spx["last"] / spx["prev_close"]
        for lvl, (thr, dur) in enumerate(R.MWCB_LEVELS, start=1):
            if lvl <= self.mwcb_level or drop < thr:
                continue
            if dur is not None and self.t >= R.T_1500 - 35 * 60:
                continue
            self.mwcb_level = lvl
            self.us_halt_until = R.DAY_END if dur is None else self.t + dur
            self.us_halt_reason = f"标普500较前收下跌{drop:.1%}，触发第{lvl}级全市场熔断"
            self.regulator.alerts.append({"time": R.clock_str(self.t), "symbol": "usSPX", "name": "标普500",
                                          "kind": f"美股熔断L{lvl}", "value": f"-{drop:.1%}"})

    def _release_preopen(self) -> None:
        """9:30: orders held by the broker during 9:25-9:30 go to the exchange (every role account)."""
        for prof in list(self.profiles.values()):
            if not prof.preopen:
                continue
            q, prof.preopen = prof.preopen, []
            for sym, side, otype, price, qty, tmp_id in q:
                prof.orders.pop(tmp_id, None)
                self.place_order(sym, side, otype, price, qty, role=prof.role_id)

    def _user_in_auction(self) -> bool:
        for prof in self.profiles.values():
            if prof.preopen:
                return True
            if any(o["status"] in ("已报", "部成") and o.get("date") == self.date for o in prof.orders.values()):
                return True
        return False

    # ------------------------------------------------------- whole market (L0 ↔ L1)
    def _style_exp(self, sym: str) -> float:
        if self.l0 is None or sym not in self.l0.index:
            return 0.0
        return float(self.l0.style[self.l0.index[sym]])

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
            m.adopt_l0(st, self.t)              # same day: same agents, accounts and holders resume
            if m.phase == "CONTINUOUS":
                for a in m.agents:              # its book was cleared when paused: quote again at once
                    if not isinstance(a, UserAgent):
                        a.step(m, 0.5)
        else:
            spec = make_spec(sym, self.l0)
            if spec is None:
                return None
            m = StockMarket(spec, self, self.seed * 1000 + 100_000 + self.l0.index[sym])
            m.style_exp = self._style_exp(sym)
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
        if self.arena is not None and self.arena.needs_quotes(self, sym):
            return True
        for prof in self.profiles.values():
            if prof.needs_quotes(sym):
                return True
            h = prof.account.holdings.get(sym)
            if h is not None and (h.total > 0 or h.frozen > 0):
                return True
            if any(o["symbol"] == sym and o["status"] in ("已报", "部成", "暂存") for o in prof.orders.values()):
                return True
        if getattr(self, "mainforce", None) is not None and self.mainforce.active_in(sym):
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
        self._release(sym, force=False)

    def _release(self, sym: str, force: bool) -> None:
        if self.l0 is None or sym not in self.l0.index or (sym in self._seed_syms and not force):
            return
        m = self.markets.pop(sym, None)
        if m is None:
            return
        self.user_agents.pop(sym, None)
        c = self.mainforce.campaigns.get(sym)
        if c is not None:
            self.mainforce._sync_from_agent(m, c)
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
        keep = set(self._ff_released)
        while len(self._dormant) > 30 + len(keep):
            k = next((x for x in self._dormant if x not in keep), None)
            if k is None:
                break
            self._dormant.pop(k)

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
        prof = self.profile_of_owner(o.owner)
        if prof is None:
            return
        rec = prof.orders.get(o.oid)
        if rec is None:
            return
        if kind == "fill":
            amt = qty * price / 100.0
            rec["filled"] += qty
            rec["amount"] += amt
            rec["avg_price"] = round(rec["amount"] / rec["filled"], 3)
            rec["status"] = "已成" if rec["filled"] >= rec["qty"] else "部成"
            m = self.markets[rec["symbol"]]
            # Settlement has already posted the incremental commission for this fill.
            entry = prof.statement.entries[-1]
            entry.update(oid=o.oid, time=R.clock_str(m.t))
            fee = entry["fee"]
            f = {"time": R.clock_str(m.t), "date": self.date, "oid": o.oid, "symbol": rec["symbol"],
                 "name": rec["name"], "side": rec["side"], "price": price / 100.0, "qty": qty,
                 "amount": round(amt, 2), "fee": round(fee, 2), "role": prof.role_id}
            f["sequence"] = entry["id"]
            if rec.get("strategy"):
                f["strategy"] = rec["strategy"]
            # 成交明细：主动/被动/集合竞价，费用拆分，下单时盘口中间价（成本分析用）
            f["liq"] = "auction" if m.in_auction else ("taker" if m.aggressor is o else "maker")
            _c, stamp, transfer = UserAgent.fees.calc(o.side, amt * m.fx_rate, is_us=m.is_us)
            f["stamp"], f["transfer"] = round(stamp, 2), round(transfer, 2)
            f["commission"] = round(max(0.0, fee - stamp - transfer), 2)
            if rec.get("arrival"):
                f["arrival"] = rec["arrival"]
            f["day"] = self.day_index
            f["t"] = round(m.t, 1)
            prof.audit("成交", f"{rec['side']} {rec['name']} {qty} 股 @ {price / 100.0:.2f}，费用 {fee:.2f} 元"
                       f"（{ {'auction': '集合竞价', 'taker': '主动成交', 'maker': '被动成交'}[f['liq']] }）",
                       rec["symbol"], o.oid)
            prof.quant_sys.on_execution(rec, qty, price * m.fx_rate / 100.0, fee)
            prof.get_career().on_fill(rec, qty, price, m)
            if not m.is_us:
                self.get_control().on_fill(rec["symbol"], rec["side"], price * m.fx_rate / 100.0)
            prof.fills.append(f)
            if len(prof.fills) > 2000:
                del prof.fills[:500]
            prof.events.append({"type": "fill", **f})
            prof.role.mm_desk.on_user_fill(rec["symbol"], amt * m.fx_rate)
            self.regulator.on_user_fill(prof, m, o.side, qty, price)
            self.emit({"type": "user_fill", "fill": f})
        elif kind in ("cancelled", "expired", "stp_cancelled", "rejected"):
            if rec["filled"] == 0:
                rec["status"] = {"expired": "已撤(收盘)", "rejected": "废单"}.get(kind, "已撤")
            elif rec["filled"] < rec["qty"]:
                rec["status"] = "部撤"
            rec["done_t"] = round(self.markets[rec["symbol"]].t, 1)
            what = {"cancelled": "撤单成功", "expired": "收盘未成交部分自动撤销", "stp_cancelled": "防自成交撤销",
                    "rejected": "交易所废单"}[kind]
            prof.audit("撤单" if kind != "rejected" else "废单",
                       f"{what}：{rec['side']} {rec['name']} 已成 {rec['filled']}/{rec['qty']} 股", rec["symbol"], o.oid,
                       level="警告" if kind in ("rejected", "stp_cancelled") else "信息")
            self.emit({"type": "user_order", "order": rec})
        elif kind == "filled":
            rec["status"] = "已成"
        elif kind == "cage_released":
            if rec["status"] == "暂存":
                rec["status"] = "已报"
                rec["msg"] = "价格回到笼子范围内，已进入交易所盘口"
        elif kind == "accept":
            pass

    def place_order(self, symbol: str, side: str, otype: str, price: Optional[float], qty: int,
                    role: Optional[str] = None, *, strategy: Optional[str] = None) -> dict:
        r = self._place_order(symbol, side, otype, price, qty, role, strategy=strategy)
        prof = self.profiles.get(role) if role else self.prof
        if prof is not None:
            sd = "买入" if str(side).upper() in ("BUY", "B", "买入") else "卖出"
            how = f"{R.ORDER_TYPES.get((otype or 'LIMIT').upper(), otype)}" + (f" {price:.2f}" if price else "")
            tag = f"（{strategy}）" if strategy else ""
            if r.get("ok"):
                rec = r["order"]
                prof.get_guard().note_order()
                prof.audit("委托", f"{sd} {rec['name']} {qty} 股 {how}{tag}" + (f"；{rec['msg']}" if rec.get("msg") else ""),
                           rec["symbol"], rec["oid"])
            else:
                prof.audit(r.pop("blocked_by", "拒单"), f"{sd} {symbol} {qty} 股 {how}{tag} 未报出：{r.get('err', '')}",
                           str(symbol), level="警告")
        return r

    def _place_order(self, symbol: str, side: str, otype: str, price: Optional[float], qty: int,
                     role: Optional[str] = None, *, strategy: Optional[str] = None) -> dict:
        prof = self.profiles.get(role) if role else self.prof
        if prof is None:
            return {"ok": False, "err": "该身份尚未开户"}
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        m = self.markets.get(sym) or self.ensure_l1(sym)
        if m is None:
            return {"ok": False, "err": "该股票不在模拟股票池中"}
        if side.upper() not in ("BUY", "B", "买入", "SELL", "S", "卖出"):
            return {"ok": False, "err": "无效的委托方向"}
        if price is not None and (not math.isfinite(price) or price <= 0):
            return {"ok": False, "err": "委托价必须是有效正数"}
        sd = BUY if side.upper() in ("BUY", "B", "买入") else SELL
        why = prof.get_guard().check_order(sym, side, int(qty), reduces=(sd == SELL))
        if why:
            return {"ok": False, "err": why, "blocked_by": "熔断"}
        why = prof.get_career().check_order(sym, side, int(qty), price) or \
            self.get_control().check_order(prof, sym, side, int(qty))
        if why:
            return {"ok": False, "err": why, "blocked_by": "风控拦截"}
        otype = (otype or "LIMIT").upper()
        pc = int(round(price * 100)) if (price is not None and otype == "LIMIT") else None
        ua = self.user_agents[sym]
        acct = prof.account
        rec = {"oid": 0, "role": prof.role_id, "symbol": sym, "name": m.spec.name, "side": "买入" if sd == BUY else "卖出",
               "otype": otype, "otype_cn": R.ORDER_TYPES.get(otype, otype),
               "price": (pc / 100.0) if pc else None, "qty": int(qty), "filled": 0, "amount": 0.0,
               "avg_price": 0.0, "status": "已报", "time": R.clock_str(m.t), "date": self.date, "msg": ""}
        bb, ba = m.book.best_bid(), m.book.best_ask()
        mid = (bb + ba) / 2 if bb and ba else (bb or ba or m.last_or_prev())
        rec["arrival"] = round(mid / 100.0, 4)      # 下单时盘口中间价（执行落差的基准）
        rec["t"], rec["day"] = round(m.t, 1), self.day_index
        if strategy:
            rec["strategy"] = strategy  # must precede synchronous fills in m.submit
        if m.phase == "PRE_OPEN":
            if otype != "LIMIT":
                return {"ok": False, "err": "开盘前仅接受限价委托"}
            if pc is None or pc > m.up or pc < m.dn:
                return {"ok": False, "err": f"委托价格超出涨跌停限制 [{m.dn / 100:.2f}, {m.up / 100:.2f}]"}
            sellable = acct.h(sym).sellable if sd == SELL else 0
            err = R.validate_qty(m.spec.board, m.spec.exchange, sd, int(qty), sellable, False)
            if err:
                return {"ok": False, "err": self._t1_err(prof, sym, int(qty), err) if sd == SELL else err}
            err = self.regulator.pre_trade(m, prof.owner, "U", sd, int(qty))
            if err:
                return {"ok": False, "err": err}
            if sd == BUY:
                queued_cash = sum(
                    (p or 0.0) * q * 1.0005 + UserAgent.fees.commission_min
                    for _, s_, _, p, q, _ in prof.preopen if s_.upper() in ("BUY", "B", "买入")
                )
                need = (pc / 100.0) * int(qty) * 1.0005 + UserAgent.fees.commission_min
                if need + queued_cash > acct.free_cash + 1e-6:
                    return {"ok": False, "err": "可用资金不足"}
            else:
                queued_sh = sum(
                    q for sy, s_, _, _, q, _ in prof.preopen
                    if sy == sym and s_.upper() not in ("BUY", "B", "买入")
                )
                if int(qty) + queued_sh > sellable:
                    return {"ok": False, "err": self._t1_err(prof, sym, int(qty), "可卖数量不足")}
            self._tmp_oid -= 1
            rec["oid"] = self._tmp_oid
            rec["status"] = "暂存"
            rec["msg"] = "9:25-9:30 交易所不接收申报，已暂存，9:30 自动报送"
            prof.orders[rec["oid"]] = rec
            prof.preopen.append((sym, side, otype, price, qty, rec["oid"]))
            return {"ok": True, "order": rec}
        oid_peek = self._oid + 1
        rec["oid"] = oid_peek
        prof.orders[oid_peek] = rec
        r = m.submit(ua, prof.owner, "U", sd, otype, pc, int(qty), "user", validate_lots=True)
        o = r.get("order")
        if not r.get("ok") or o is None:
            prof.orders.pop(oid_peek, None)
            err = r.get("err", r.get("msg", "委托失败"))
            return {"ok": False, "err": self._t1_err(prof, sym, int(qty), err) if sd == SELL else err}
        if o.oid != oid_peek:
            prof.orders.pop(oid_peek, None)
            rec["oid"] = o.oid
            prof.orders[o.oid] = rec
        if rec["price"] is None:
            rec["price"] = o.price / 100.0
        if r.get("msg"):
            rec["msg"] = r["msg"]
        if o in m.cage_pending:
            rec["status"] = "暂存"
        return {"ok": True, "order": rec}

    def _t1_err(self, prof: Profile, sym: str, qty: int, err: str) -> str:
        """Name T+1 when shares bought today are what keeps a sale from going in."""
        h = prof.account.holdings.get(sym)
        m = self.markets.get(sym)
        if h is None or h.new <= 0 or qty <= h.sellable or (m is not None and m.is_us):
            return err
        prof.get_career().on_reject("T+1")
        if "T+1" in err or "次日" in err:
            return err
        return f"{err}：今日买入的 {h.new} 股按 T+1 下一交易日才能卖出，当前可卖 {h.sellable} 股"

    def get_control(self) -> "ControlBook":
        if self.control is None:
            from .control import ControlBook
            self.control = ControlBook(self)
        return self.control

    def cancel_order(self, oid: int, role: Optional[str] = None) -> dict:
        prof = self.profiles.get(role) if role else self.prof
        rec = prof.orders.get(oid) if prof is not None else None
        if rec is None:
            # an order of another role account (e.g. from the all-accounts order list)
            for p2 in self.profiles.values():
                if oid in p2.orders:
                    prof, rec = p2, p2.orders[oid]
                    break
        if rec is None:
            return {"ok": False, "err": "委托不存在"}
        m = self.markets.get(rec["symbol"])
        if m is None:
            return {"ok": False, "err": "委托已失效"}
        if rec["status"] not in ("已报", "部成", "暂存"):
            return {"ok": False, "err": "该委托当前状态不可撤"}
        # 9:25-9:30 券商暂存单尚未送至交易所，允许撤回
        if oid < 0:
            before = len(prof.preopen)
            prof.preopen = [x for x in prof.preopen if x[5] != oid]
            if len(prof.preopen) < before:
                rec["status"] = "已撤"
                rec["msg"] = "开盘前暂存单已撤回"
                return {"ok": True, "order": rec}
            return {"ok": False, "err": "该暂存单已报送或不存在"}
        if not m.cancel(oid):
            ph = R.PHASE_CN.get(m.phase, m.phase)
            return {"ok": False, "err": f"{ph}阶段不接受撤单" if m.phase != "CONTINUOUS" else "撤单失败"}
        prof.get_guard().note_order()
        return {"ok": True, "order": rec}

    # ------------------------------------------------------------ persistence
    def save(self) -> None:
        if self.state_file is None:
            return
        from .checkpoint import dump
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(dump(self), encoding="utf-8")
        tmp.replace(self.state_file)

    def _load(self) -> Optional[dict]:
        if not self.state_file or not self.state_file.exists():
            return None
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        if data.get("version") not in (2, 3):
            raise ValueError("模拟存档版本无法识别，已保留原文件")
        return data

    # Version 2 saved an end-of-day summary. Only these legacy saves need a day roll.
    def _restore_profiles(self, d: dict) -> None:
        profs = d.get("profiles")
        if not profs:                         # older save: one account under the saved role
            u = d.get("user", {})
            role = (d.get("role") or {}).get("role_id") or "main_force"
            if role not in ROLE_OWNER:
                role = "main_force"
            profs = {role: {"tier": int((d.get("role") or {}).get("tier", 0)), "initial": u.get("initial", 1e6),
                            "cash": u.get("cash", 1e6), "realized": u.get("realized", 0.0), "fees": u.get("fees", 0.0),
                            "style": (d.get("role") or {}).get("public_fund_style", "equity"),
                            "holdings": u.get("holdings", {}), "fills": d.get("fills", [])}}
            d = dict(d, active_role=role)
        self.profiles = {}
        for rid, st in profs.items():
            if rid not in ROLE_OWNER:
                continue
            prof = Profile(self, rid, int(st.get("tier", 0)), float(st.get("initial", 1e6)))
            u = prof.account
            u.cash = float(st.get("cash", u.cash))
            u.realized_pnl = float(st.get("realized", 0.0))
            u.fees_paid = float(st.get("fees", 0.0))
            for s, h in st.get("holdings", {}).items():
                x = u.h(s)
                x.old = int(h["old"])
                x.cost = float(h["cost"])
            prof.fills = list(st.get("fills", []))
            prof.statement.migrated = True
            prof.opened_day = int(st.get("opened_day", 0))
            prof.opened_date = str(st.get("opened_date", self.date))
            prof.role.public_fund_style = str(st.get("style", "equity"))
            prof.prog_reported = bool(st.get("prog_reported", False))
            if st.get("algos"):
                prof.algos.load_state(st["algos"])
            self.profiles[rid] = prof
        if not self.profiles:
            self.profiles["main_force"] = Profile(self, "main_force", 0, 1_000_000.0)
        ar = d.get("active_role")
        self.active_role = ar if ar in self.profiles else next(iter(self.profiles))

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
        self._restore_profiles(d)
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
        self.regulator.load_state(d.get("regulator", {}), full=True)
        self.mainforce.load_state(d.get("mainforce", {}))
        self.live.load_state(d.get("live", {}))

    def _apply_account_only(self, d: dict) -> None:
        self._saved_holders = {}
        self._restore_profiles(d)
        self.regulator.load_state(d.get("regulator", {}), full=False)
        self.live.load_state(d.get("live", {}))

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
        if is_user(case["owner"]):
            prof = self.profile_of_owner(case.get("account", "")) or self.prof
            prof.events.append({"type": "regulation", **case})
            prof.audit("监管", f"{case.get('name', '')} {case['kind']}：{case.get('detail', '')}；措施：{case.get('measure', '')}"
                       + (f"（依据：{case['basis']}）" if case.get("basis") else ""), case.get("symbol", ""), level="警告")
        self.emit({"type": "regulation", "case": case})

    # ---------------------------------------------------------- role & workbench actions
    def select_role(self, role_id: str, tier: Optional[int] = None, custom_cash: Optional[float] = None,
                    quick_deploy: bool = False, reset: bool = False) -> dict[str, Any]:
        """Switch to a role account (opening it on first use).

        Switching never clears another role's account.  A role's own account is
        re-opened (its positions closed out) only when asked to: reset=True,
        a different capital tier, or quick_deploy (开户一键建仓).
        """
        from .roles import ROLES
        if role_id not in ROLES:
            return {"ok": False, "err": f"未知身份: {role_id}"}
        tiers = ROLES[role_id]["tiers"]
        old = self.profiles.get(role_id)
        ti = max(0, min(len(tiers) - 1, int(tier))) if tier is not None else (old.tier if old else 0)
        reopen = old is None or reset or quick_deploy or ti != old.tier or (custom_cash is not None and custom_cash >= 50_000)
        if not reopen:
            self.active_role = role_id
            return {"ok": True, "role_id": role_id, "tier": old.tier, "capital": old.initial, "reopened": False,
                    "msg": f"已切换到「{ROLES[role_id]['short']}」账户（各身份账户独立，持仓保留）"}
        cap = float(custom_cash) if (custom_cash and custom_cash >= 50_000) else float(tiers[ti]["capital"])
        if old is not None:
            self._close_profile(old)
        prof = Profile(self, role_id, ti, cap)
        if old is not None:
            prof.get_career().inherit(old.get_career())
        self.profiles[role_id] = prof
        self.active_role = role_id
        prof.role.open_account(quick_deploy=quick_deploy)
        prof.statement.open(prof.funding.own_equity_init)
        return {"ok": True, "role_id": role_id, "tier": ti, "capital": cap, "reopened": True,
                "msg": f"「{ROLES[role_id]['short']}」账户已按{tiers[ti]['label']}开立"}

    def _close_profile(self, prof: Profile) -> None:
        """Cancel the account's resting orders before it is re-opened."""
        for o in list(prof.orders.values()):
            if o["status"] in ("已报", "部成", "暂存"):
                self.cancel_order(o["oid"], role=prof.role_id)
        prof.preopen = []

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
        if payload.get("role") and payload["role"] != self.active_role:
            return {"ok": False, "err": "账户已切换，请重新确认策略"}
        qs = self.quant_sys
        starting = (action == "preset" and payload.get("auto_start", True)) or \
                   (action == "toggle" and payload.get("run") is not False)
        if starting and not self.prof.prog_reported:
            # 程序化交易管理规定（试行）：先向券商报告账户、资金、策略类型与交易软件，再进行程序化交易
            self.prof.prog_reported = True
            qs._log("SYS", "程序化交易报告", "已向证券公司报告：账户信息、资金规模、策略类型、交易指令执行方式、交易软件")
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

