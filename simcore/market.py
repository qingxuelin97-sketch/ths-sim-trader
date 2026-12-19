"""One simulated stock: order entry, matching, settlement, latent impact state.

Price formation (see evidence.py for the literature):

* Prices are made only by orders in the book.  Aggressive orders walk the book
  (mechanical impact); liquidity providers then re-quote around a *quote
  centre*

      centre = exp(belief) · (1 + Y·σ·sign(S)·sqrt(|S| / V))

  where S is the exponentially-forgotten signed aggressive volume (latent
  liquidity is consumed, [DONIER-2015]) — a metaorder of size Q therefore moves
  the centre by ≈ Y·σ·sqrt(Q/V) (square-root law, [TOTH-2011]).
* `belief` (consensus value) absorbs displaced prices at a slow rate, so part
  of any impact becomes permanent ([BACRY-2015]); public news and the market
  factor move it directly; private information reaches it only through trades.
* Limit orders and cancellations never feed S.  They matter through what they
  do to the visible book: price-improving orders and level-emptying cancels move
  the best quotes (as in [EBK-2012]); queue changes shift the micro-price that
  quants quote around ([STOIKOV-2018]) and the imbalance they trade on
  ([GB-2016]) — a bounded, saturating and depth-dependent effect ([CKS-2014]).
  Orders outside the visible 5 levels are invisible to that logic.
"""
from __future__ import annotations

import math
import random
from collections import deque
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .book import BUY, SELL, Fill, LimitOrderBook, Order
from .universe import StockSpec

if TYPE_CHECKING:
    from .agents import Agent
    from .engine import SimEngine

CLASSES = ("R", "Q", "I", "H", "G", "M", "U")
CLASS_CN = {"R": "散户", "Q": "量化", "I": "机构", "H": "游资", "G": "产业资本/股东", "M": "主力", "U": "本账户"}


def size_bucket(amount: float) -> str:
    if amount < ev.SMALL_ORDER_MAX:
        return "small"
    if amount < ev.MEDIUM_ORDER_MAX:
        return "medium"
    if amount < ev.LARGE_ORDER_MAX:
        return "large"
    return "super"


class StockMarket:
    def __init__(self, spec: StockSpec, engine: "SimEngine", seed: int) -> None:
        self.spec = spec
        self.sym = spec.symbol
        self.eng = engine
        self.rng = random.Random(seed)
        self.book = LimitOrderBook()
        self.agents: list["Agent"] = []
        self.order_agent: dict[int, "Agent"] = {}
        self.reserved: dict[int, float] = {}          # buy oid -> reserved cash left
        self.order_type: dict[int, str] = {}
        self.order_filled_amt: dict[int, float] = {}  # oid -> cumulative filled notional for min-commission calc
        self.order_comm_paid: dict[int, float] = {}   # oid -> cumulative commission already charged
        self.cage_pending: list[Order] = []            # 深交所：超出价格笼子暂存的申报
        self.preopen_queue: list[tuple] = []           # 9:25-9:30 券商暂存
        self.granularity = 1.0                         # >1 → coarser background simulation
        self.prev_close = spec.prev_close_c
        self.dn, self.up = spec.limits()
        self.is_us = spec.board == "US"
        self.fx_rate = R.USD_CNY_FX if self.is_us else 1.0
        self.suspended = False
        self.sigma = spec.sigma_d
        self.V = spec.adv_shares
        self.day_index = 0
        self.date = ""
        self._reset_day_state()
        lp = math.log(self.prev_close / 100.0)
        self.fv = lp
        self.belief = lp
        self.S = 0.0            # fast signed-flow memory (shares)
        self.S_slow = 0.0       # slow signed-flow memory (shares)
        self.attention = 1.0
        # daily volatility regime (see evidence.VOL_REGIME_*); starts from the real recent regime
        self.vol_z = spec.regime_z0
        self.v_day = 1.0
        self.gap_frac = spec.gap_frac           # overnight s.d. as a fraction of σ (from real gaps)
        self._var_i = 0.0                       # idiosyncratic intraday latent variance for the day
        self.u = 0.0                            # intraday sentiment (OU, mean-reverting, log units)
        self._close_latent = lp                 # latent level at the last close (for the open anchor)
        self.open_anchor_c = float(self.prev_close)
        self.news: list[dict] = []
        self.announcements: list[dict] = []
        self.history: list[dict] = list(spec.history)   # daily bars, real then simulated
        self.minute_hist: deque = deque(maxlen=5)        # past days' minute lines for 五日分时

    # ------------------------------------------------------------------ state
    style_exp = 0.0            # size-style exposure (set by the engine from the whole-market layer)

    def _reset_day_state(self) -> None:
        self.ev_left = 0.0
        self.ev_end = 0.0
        self.t = 0.0
        self.phase = "OPEN_AUCTION"
        self.open: Optional[int] = None
        self.high: Optional[int] = None
        self.low: Optional[int] = None
        self.last: Optional[int] = None
        self.volume = 0
        self.amount = 0.0
        self.n_trades = 0
        self.outer = 0
        self.inner = 0
        self.tape: deque = deque(maxlen=4000)
        # Raw aggressors drive signals. Published A-share prints combine fills
        # within one feed interval, never crossing an auction or lunch break.
        self.prints: deque = deque(maxlen=6000)
        # real prints per minute of this stock (cached tape sample, else the turnover/ST fit)
        self.print_rate = ev.PRINTS_PER_MIN.get(self.sym) or ev.target_prints_per_min(
            self.sym, self.spec.adv_shares * self.prev_close / 100.0 * self.fx_rate, self.spec.board == "ST")
        self.price_volume: dict[int, list[int]] = {}
        self.bars: list[Optional[dict]] = [None] * 241
        self.class_vol = {c: 0 for c in CLASSES}
        self.class_amt = {c: 0.0 for c in CLASSES}
        self.flow = {b: [0.0, 0.0] for b in ("small", "medium", "large", "super")}
        self.mid_hist: deque = deque(maxlen=800)       # (t, mid) every ~2s
        self.vol_marks: deque = deque(maxlen=800)      # (t, cum volume)
        self._last_mark = -1e9
        self.limit_up_touched = False
        self.limit_dn_touched = False
        self.opened_board = 0                           # 炸板次数
        self.seal_hist: deque = deque(maxlen=400)       # (t, seal qty at up limit)
        self.auction_indicative: tuple[Optional[int], int, int] = (None, 0, 0)
        self.order_count = 0
        self.cancel_count = 0
        self.close_ref: Optional[int] = None
        self.flash_cancels: dict[tuple[int, int], deque] = {}  # (side, price) -> deque of (t, qty) cancelled within 15s
        self.recent_side_flow: deque = deque(maxlen=400)       # (t, side, qty) aggressive fills
        self._cache: dict = {}

    # ----------------------------------------------------------------- prices
    def session_regime(self) -> tuple[str, dict]:
        return R.session_regime(self.t)

    def last_or_prev(self) -> int:
        return self.last if self.last is not None else self.prev_close

    def mid_c(self) -> float:
        m = self.book.mid()
        if m is not None:
            return m
        b, a = self.book.best_bid(), self.book.best_ask()
        if b is not None and b >= self.up:
            return float(self.up)
        if a is not None and a <= self.dn:
            return float(self.dn)
        return float(self.last_or_prev())

    def impact_frac(self) -> float:
        """Square-root impact of remembered signed flow: Y·σ·[(1-ψ)·√(S/V) + ψ·√(S_slow/V)]."""
        V = max(1.0, self.V)
        psi = ev.PERMANENT_FRACTION_TARGET

        def f(x: float) -> float:
            return math.copysign(math.sqrt(abs(x) / V), x) if x else 0.0

        x = ev.SQRT_LAW_Y * self.sigma * ((1.0 - psi) * f(self.S) + psi * f(self.S_slow))
        band = R.LIMIT_PCT.get(self.spec.board, 0.20)
        return max(-band, min(band, x))

    def centre_c(self) -> float:
        """Latent-liquidity centre in cents (see module docstring); u = intraday sentiment swing."""
        return math.exp(self.belief + self.u) * 100.0 * (1.0 + self.impact_frac())

    def latent_level(self) -> float:
        return self.belief + self.u + math.log(max(1e-6, 1.0 + self.impact_frac()))

    def auction_anchor_c(self) -> float:
        """Where opening-auction orders centre: the previous close moved by the overnight change
        in the latent state (news, market factor) — real auctions take the last close as their
        reference, so a close that sat away from consensus does not snap back at the open."""
        return self.open_anchor_c

    def trade_flow_imbalance(self, seconds: float = 60.0) -> float:
        """Signed real aggressive trade imbalance in [-1, 1] over the last `seconds`."""
        key = ("tfi", seconds)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        buy_q = 0
        sell_q = 0
        t0 = self.t - seconds
        for tt, sd, q in reversed(self.recent_side_flow):
            if tt < t0:
                break
            if sd == BUY:
                buy_q += q
            elif sd == SELL:
                sell_q += q
        val = (buy_q - sell_q) / (buy_q + sell_q) if (buy_q + sell_q) > 0 else 0.0
        self._cache[key] = val
        return val

    def effective_qty_at(self, side: int, price: int) -> float:
        """Credibility-weighted resting depth at (side, price) with anti-spoofing filters.

        - Brand-new resting orders (<20s) are watched skeptically before gaining full weight.
        - A lone dominant order (>50% of the level and disproportionately large) is discounted
          heavily so unexecuted fake walls cannot freely push micro-price or bait quants.
        - Price levels with recent flash cancels (<15s lifetime) carry an additional discount.
        - Real aggressive trade confirmation on the same side restores weight toward 1.0.
        """
        lv = self.book.levels[side].get(price)
        if not lv:
            return 0.0
        tot = self.book.totals[side].get(price, 0)
        if tot <= 0:
            return 0.0
        # cached within a step: any order added, filled or cancelled at the level changes (tot, count)
        ckey = ("eq", side, price, tot, len(lv))
        hit = self._cache.get(ckey)
        if hit is not None:
            return hit
        t_now = self.t
        # Typical single-level scale: ~15 seconds of ADV
        typical = self.V / 960.0
        if typical < 500.0:
            typical = 500.0
        # Flash-cancel skepticism at this (side, price) over the last 90s
        flash_mult = 1.0
        fc = self.flash_cancels.get((side, price))
        if fc:
            while fc and t_now - fc[0][0] > 90.0:
                fc.popleft()
            if fc:
                fc_q = sum(q for _, q in fc)
                if fc_q > 0.5 * tot and fc_q > typical:
                    flash_mult = 0.45
        # Trade-flow confirmation: real aggressive buying validates bid support, real selling validates ask resistance
        tfi = self.trade_flow_imbalance(60.0)
        confirmed = tfi > 0.25 if side == BUY else tfi < -0.25
        # Lone huge wall: one owner > 50% of the level and > 2.5× typical (impossible if the level is small)
        wall_q = 2.5 * typical
        dom_owner = None
        if tot > wall_q:
            by_owner: dict[str, int] = {}
            for o in lv:
                by_owner[o.owner] = by_owner.get(o.owner, 0) + o.rem
            half = 0.5 * tot
            for ow, q in by_owner.items():
                if q > half and q > wall_q:
                    dom_owner = ow
                    break
        young = t_now - 20.0
        eff = 0.0
        for o in lv:
            ts = o.ts
            if ts <= young:
                age_w = 1.0                                   # ≥ 20 s old: full weight
            else:
                age = t_now - ts
                age_w = 0.25 + 0.0375 * (age if age > 0.0 else 0.0)
                if confirmed:
                    age_w = age_w + 0.35 if age_w < 0.65 else 1.0
            if dom_owner is not None and o.owner == dom_owner:
                if confirmed:
                    dom_w = 0.45
                else:
                    dom_w = 0.10 if t_now - ts < 12.0 else 0.18
                eff += o.rem * age_w * dom_w
            else:
                eff += o.rem * age_w
        eff *= flash_mult
        self._cache[ckey] = eff
        return eff

    def spoof_pressure(self, side: Optional[int] = None) -> float:
        """0..1 estimate of how suspiciously 'spoofy' top-of-book is; if side is None, returns signed (BUY - SELL)."""
        if side is None:
            return self.spoof_pressure(BUY) - self.spoof_pressure(SELL)
        ckey = ("sp", side, self.book.version)
        hit = self._cache.get(ckey)
        if hit is not None:
            return hit
        val = self._spoof_pressure(side)
        self._cache[ckey] = val
        return val

    def _spoof_pressure(self, side: int) -> float:
        p = self.book.best(side)
        if p is None:
            return 0.0
        raw = self.book.qty_at(side, p)
        if raw <= 0:
            return 0.0
        eff = self.effective_qty_at(side, p)
        discount = max(0.0, 1.0 - eff / max(1.0, float(raw)))
        tfi = self.trade_flow_imbalance(60.0)
        # Confirmed by aggressive trades -> not spoofing
        if (side == BUY and tfi > 0.3) or (side == SELL and tfi < -0.3):
            discount *= 0.35
        return min(1.0, discount)

    def microprice_c(self) -> float:
        ckey = ("mp", self.book.version)
        hit = self._cache.get(ckey)
        if hit is not None:
            return hit
        val = self._microprice_c()
        self._cache[ckey] = val
        return val

    def _microprice_c(self) -> float:
        b, a = self.book.best_bid(), self.book.best_ask()
        if b is None or a is None:
            return self.mid_c()
        qb, qa = self.effective_qty_at(BUY, b), self.effective_qty_at(SELL, a)
        if qb + qa <= 1e-6:
            return (a + b) / 2.0
        return (b * qa + a * qb) / (qa + qb)

    def calib_h0(self) -> float:
        c = getattr(self, "calib", None)
        return c["h0_c"] if c else 1.0

    def mm_centre_c(self) -> float:
        """Market makers quote between the credible micro-price and their fair-value estimate (latent centre)."""
        micro = self.microprice_c()
        cen = self.centre_c()
        sig5 = self.sigma * math.sqrt(300.0 / 14400.0)
        gap = abs(math.log(max(1.0, micro) / max(1.0, cen)))
        # Reduce micro-price trust further if top-of-book shows spoofing pressure
        sp = max(self.spoof_pressure(BUY), self.spoof_pressure(SELL))
        w_base = ev.MM_MICRO_WEIGHT * (1.0 - 0.65 * sp)
        w = w_base * math.exp(-gap / max(1e-6, 2.0 * sig5))
        return w * micro + (1.0 - w) * cen

    def quote_centre_c(self) -> float:
        w = ev.MICROPRICE_WEIGHT
        return w * self.microprice_c() + (1.0 - w) * self.centre_c()

    def imbalance(self, levels: int = 1, credible: bool = True) -> float:
        ckey = ("imb", levels, credible, self.book.version)
        hit = self._cache.get(ckey)
        if hit is not None:
            return hit
        val = self._imbalance(levels, credible)
        self._cache[ckey] = val
        return val

    def _imbalance(self, levels: int, credible: bool) -> float:
        if not credible:
            qb = self.book.depth_qty(BUY, levels)
            qa = self.book.depth_qty(SELL, levels)
            return (qb - qa) / (qb + qa) if qb + qa > 0 else 0.0
        qb = sum(self.effective_qty_at(BUY, p) for p, _, _ in self.book.depth(BUY, levels))
        qa = sum(self.effective_qty_at(SELL, p) for p, _, _ in self.book.depth(SELL, levels))
        if qb + qa <= 1e-6:
            return 0.0
        return (qb - qa) / (qb + qa)

    def ret_over(self, seconds: float) -> float:
        """Log return of the mid over the last `seconds` (0 if not enough data).  Cached per step."""
        key = ("r", seconds)
        c = self._cache.get(key)
        if c is not None:
            return c
        c = self._ret_over(seconds)
        self._cache[key] = c
        return c

    def _ret_over(self, seconds: float) -> float:
        """Log return of the mid over the last `seconds`, measured from the opening print at the earliest
        during continuous trading: the overnight gap is news already in the price, not an intraday move
        (otherwise every gap looks like a crash or a squeeze to momentum and herd traders at 09:30)."""
        if not self.mid_hist:
            return 0.0
        t_now, m_now = self.mid_hist[-1]
        floor_t = R.T_0930 if t_now >= R.T_0930 else -1e18
        m_first = None
        for t0, m0 in reversed(self.mid_hist):
            if t0 < floor_t:
                break
            m_first = m0
            if t_now - t0 >= seconds:
                return math.log(m_now / m0) if m0 > 0 else 0.0
        if m_first is None:
            return 0.0
        return math.log(m_now / m_first) if m_first > 0 else 0.0

    def volume_over(self, seconds: float) -> int:
        key = ("v", seconds)
        c = self._cache.get(key)
        if c is not None:
            return c
        c = self._volume_over(seconds)
        self._cache[key] = c
        return c

    def _volume_over(self, seconds: float) -> int:
        if not self.vol_marks:
            return 0
        t_now, v_now = self.t, self.volume
        for t0, v0 in reversed(self.vol_marks):
            if t_now - t0 >= seconds:
                return v_now - v0
        return v_now - self.vol_marks[0][1]

    def amount_over(self, seconds: float) -> float:
        v = self.volume_over(seconds)
        return v * self.mid_c() / 100.0

    def vwap(self) -> float:
        return self.amount / self.volume if self.volume > 0 else self.last_or_prev() / 100.0

    def seal_strength(self) -> float:
        """封单强度 = 涨停封单量 / 近10分钟成交量（>1 视为稳固）。"""
        q = self.book.qty_at(BUY, self.up)
        if q <= 0:
            return 0.0
        v = max(self.volume_over(600.0), int(self.V / 240.0))
        return q / max(1, v)

    def seal_weakening(self) -> bool:
        """封单 60 秒内减少 ≥25% 或强度 < 0.8 — 炸板前兆。"""
        if not self.seal_hist:
            return False
        q_now = self.book.qty_at(BUY, self.up)
        t_now = self.t
        ref = None
        for t0, q0 in reversed(self.seal_hist):
            if t_now - t0 >= 60.0:
                ref = q0
                break
        drop = ref is not None and ref > 0 and q_now < 0.75 * ref
        return drop or self.seal_strength() < 0.8

    def consensus_gap(self) -> float:
        """Log distance of the mid above the consensus (latent centre) — what contrarians fade."""
        return math.log(max(1.0, self.mid_c()) / max(1.0, self.centre_c()))

    def day_return(self) -> float:
        return self.last_or_prev() / self.prev_close - 1.0

    def limit_proximity(self) -> float:
        """0 at prev close, 1 at 涨停 (negative toward 跌停)."""
        p = self.mid_c()
        if p >= self.prev_close:
            return (p - self.prev_close) / max(1, self.up - self.prev_close)
        return -(self.prev_close - p) / max(1, self.prev_close - self.dn)

    def sealed_up(self) -> bool:
        b, a = self.book.best_bid(), self.book.best_ask()
        return b == self.up and a is None

    def sealed_dn(self) -> bool:
        b, a = self.book.best_bid(), self.book.best_ask()
        return a == self.dn and b is None

    def tick_bps(self) -> float:
        return 1e4 / max(1.0, self.mid_c())

    def u_shape(self) -> float:
        """Agent activity multiplier from the real 5-minute volume profile (mean 1 over the session)."""
        k = R.slot5(self.t)
        if k is None:
            return 1.0
        return ev.INTRADAY_ACTIVITY[k]

    # ------------------------------------------------------------ order entry
    def new_oid(self) -> int:
        return self.eng.next_oid()

    def _phase_accepts(self) -> Optional[str]:
        if self.suspended:
            return "该股票停牌中"
        if self.phase == "CLOSED":
            return "已收盘，不接受申报"
        if self.is_us:
            hu = max(getattr(self, "halt_until", -1.0), getattr(self.eng, "us_halt_until", -1.0))
            if self.t < hu:
                why = getattr(self.eng, "us_halt_reason", "") if getattr(self.eng, "us_halt_until", -1.0) >= hu \
                    else "LULD 价格带触发 5 分钟交易暂停"
                return f"美股交易暂停中（{why}），{R.clock_str(hu)} 恢复"
        return None

    def _luld_update(self) -> None:
        """US: price band around the 5-minute average price; a limit state that lasts 15 s pauses trading 5 min."""
        t = self.t
        if t - getattr(self, "_luld_t", -1e9) < 5.0:
            return
        self._luld_t = t
        pts = [mid for tt, mid in self.mid_hist if t - tt <= R.LULD_REF_WINDOW]
        ref = sum(pts) / len(pts) if pts else float(self.last or self.prev_close)
        pct = R.luld_pct(self.spec.code, ref / 100.0, t)
        self.dn = max(1, int(round(ref * (1 - pct))))
        self.up = max(self.dn + 1, int(round(ref * (1 + pct))))
        self.luld = {"ref": round(ref / 100.0, 2), "pct": pct, "lo": self.dn / 100.0, "hi": self.up / 100.0}
        b, a = self.book.best_bid(), self.book.best_ask()
        at_band = (b is not None and b >= self.up) or (a is not None and a <= self.dn)
        if at_band:
            since = getattr(self, "_limit_state_since", None)
            if since is None:
                self._limit_state_since = t
            elif t - since >= R.LULD_LIMIT_STATE_SEC and t >= getattr(self, "halt_until", -1.0):
                self.halt_until = t + R.LULD_PAUSE_SEC
                self._limit_state_since = None
                self.eng.regulator.alerts.append({"time": R.clock_str(t), "symbol": self.sym, "name": self.spec.name,
                                                  "kind": "LULD交易暂停", "value": f"{pct:.0%}价格带"})
        else:
            self._limit_state_since = None

    def submit(self, agent: "Agent", owner: str, cls: str, side: int, otype: str, price: Optional[int],
               qty: int, tag: str = "", validate_lots: bool = False) -> dict[str, Any]:
        """Common order-entry pipeline for every participant (user and agents)."""
        err = self._phase_accepts()
        if err:
            return {"ok": False, "err": err}
        if self.phase == "PRE_OPEN":
            self.preopen_queue.append((agent, owner, cls, side, otype, price, qty, tag, validate_lots))
            return {"ok": True, "queued": True, "msg": "9:25-9:30 暂存，开盘后报送"}
        is_mkt = otype != "LIMIT"
        if is_mkt and self.phase != "CONTINUOUS":
            return {"ok": False, "err": "集合竞价阶段仅接受限价申报"}
        if is_mkt and otype not in R.allowed_order_types(self.spec.exchange):
            return {"ok": False, "err": f"{R.ORDER_TYPES.get(otype, otype)} 不适用于该市场"}
        sellable = agent.sellable(owner, self.sym) if side == SELL else 0
        if validate_lots:
            e = R.validate_qty(self.spec.board, self.spec.exchange, side, qty, sellable, is_mkt)
            if e:
                return {"ok": False, "err": e}
        elif side == SELL and qty > sellable:
            return {"ok": False, "err": "可卖数量不足"}
        # regulation pre-trade (restrictions, ST cap, programmatic counters)
        e = self.eng.regulator.pre_trade(self, owner, cls, side, qty)
        if e:
            return {"ok": False, "err": e}

        best_opp = self.book.best(-side)
        best_own = self.book.best(side)
        cage_lo, cage_hi = R.price_cage(side, self.spec.board, self.book.best_bid(), self.book.best_ask(),
                                        self.last, self.prev_close)
        max_levels = None
        if otype == "LIMIT":
            if price is None:
                return {"ok": False, "err": "限价委托须填写价格"}
            if price > self.up or price < self.dn:
                return {"ok": False, "err": f"委托价格超出涨跌停限制 [{self.dn / 100:.2f}, {self.up / 100:.2f}]"}
            lim = price
        else:
            if otype == "OWN_BEST":
                if best_own is None:
                    return {"ok": False, "err": "本方无申报，本方最优价格申报无效"}
                price = best_own
                lim = price
            else:
                if best_opp is None:
                    return {"ok": False, "err": "对手方无申报，市价申报无效"}
                if otype == "CP_BEST":
                    price = best_opp
                    lim = price
                else:
                    lim = min(cage_hi, self.up) if side == BUY else max(cage_lo, self.dn)
                    price = lim
                    if otype in ("B5_IOC", "B5_TL"):
                        max_levels = 5
        # reservation (finite capital / holdings; US equities convert USD price to unified CNY account via fx_rate)
        fx = self.fx_rate
        if side == BUY:
            fee_pad = (1.0 * fx if self.is_us else agent.fees.commission_min) + price * qty / 100.0 * fx * 0.0005
            need = price * qty / 100.0 * fx + fee_pad
            if not agent.reserve_buy(owner, need):
                return {"ok": False, "err": "可用资金不足"}
        else:
            if not agent.reserve_sell(owner, self.sym, qty):
                return {"ok": False, "err": "可卖数量不足"}
            need = 0.0
        o = Order(self.new_oid(), owner, cls, side, price, qty, self.t, tag)
        self.order_agent[o.oid] = agent
        self.order_type[o.oid] = otype
        if side == BUY:
            self.reserved[o.oid] = need
        self.order_count += 1
        self.eng.regulator.on_order(self, o, otype)

        # call auctions: rest only
        if self.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "CLOSE_AUCTION"):
            self.book.rest(o)
            agent.on_accept(o)
            return {"ok": True, "order": o, "fills": []}

        # continuous: price cage for limit orders
        if otype == "LIMIT" and not (cage_lo <= price <= cage_hi):
            if self.spec.exchange == "SZ":
                self.cage_pending.append(o)
                agent.on_accept(o)
                return {"ok": True, "order": o, "fills": [], "msg": "超出价格笼子，暂存于交易主机"}
            self._finish(o, "rejected")
            return {"ok": False, "err": f"超出有效申报价格范围（价格笼子 {cage_lo / 100:.2f}-{min(cage_hi, self.up) / 100:.2f}）"}

        if otype == "FOK" and self.book.available_to(side, lim, exclude_owner=owner) < qty:
            self._finish(o, "cancelled")
            return {"ok": True, "order": o, "fills": [], "msg": "全额成交或撤销：对手方数量不足，已撤销"}

        agent.on_accept(o)
        stp: list[Order] = []
        fills = self.book.match(o, lim, self.t, max_levels=max_levels, stp_cancels=stp)
        for r in stp:
            self.eng.regulator.on_stp(self, r)
            self._finish(r, "stp_cancelled")
        if fills:
            self._on_fills(fills, o)
        if o.rem > 0:
            if otype in ("LIMIT", "CP_BEST", "OWN_BEST"):
                self.book.rest(o)
                self.eng.regulator.after_rest(self, o)
            elif otype == "B5_TL" and fills:
                o.price = fills[-1].price
                self.book.rest(o)
                self.eng.regulator.after_rest(self, o)
            else:
                self._finish(o, "cancelled")
        else:
            self._finish(o, "filled")
        return {"ok": True, "order": o, "fills": fills}

    def cancel(self, oid: int, force: bool = False) -> bool:
        if not force and self.phase in ("OPEN_AUCTION_NC", "PRE_OPEN", "CLOSE_AUCTION", "CLOSED"):
            return False
        o = self.book.cancel(oid)
        if o is None:
            for i, p in enumerate(self.cage_pending):
                if p.oid == oid:
                    o = self.cage_pending.pop(i)
                    break
        if o is None:
            return False
        self.cancel_count += 1
        if self.phase == "CONTINUOUS" and self.t - o.ts < 15.0 and o.rem > 0:
            dq = self.flash_cancels.setdefault((o.side, o.price), deque(maxlen=60))
            dq.append((self.t, o.rem))
        self.eng.regulator.on_cancel(self, o)
        self._finish(o, "cancelled")
        return True

    def _finish(self, o: Order, reason: str) -> None:
        agent = self.order_agent.pop(o.oid, None)
        self.order_type.pop(o.oid, None)
        self.order_filled_amt.pop(o.oid, None)
        self.order_comm_paid.pop(o.oid, None)
        if agent is None:
            return
        if o.side == BUY:
            left = self.reserved.pop(o.oid, 0.0)
            if left > 0:
                agent.release_buy(o.owner, left)
        elif o.rem > 0:
            agent.release_sell(o.owner, self.sym, o.rem)
        agent.on_done(o, reason)

    def _calc_fill_fee(self, agent: "Agent", o: Order, side: int, amt: float) -> float:
        """Compute incremental fee for a partial/full fill so commission_min applies once per order."""
        prev_amt = self.order_filled_amt.get(o.oid, 0.0)
        cum_amt = prev_amt + amt
        self.order_filled_amt[o.oid] = cum_amt
        prev_comm = self.order_comm_paid.get(o.oid, 0.0)
        if self.is_us:
            cum_comm = max(1.0 * self.fx_rate, round(cum_amt * 0.0002, 2)) if cum_amt > 0 else 0.0
        else:
            cum_comm = max(agent.fees.commission_min, round(cum_amt * agent.fees.commission_rate, 2)) if cum_amt > 0 else 0.0
        delta_comm = max(0.0, round(cum_comm - prev_comm, 2))
        self.order_comm_paid[o.oid] = prev_comm + delta_comm
        _, stamp, transfer = agent.fees.calc(side, amt, is_us=self.is_us)
        return delta_comm + stamp + transfer

    # ------------------------------------------------------------- settlement
    def _on_fills(self, fills: list[Fill], aggressor: Optional[Order]) -> None:
        self.aggressor = aggressor          # read by the engine to tell taker from maker fills
        try:
            self._on_fills_inner(fills, aggressor)
        finally:
            self.aggressor = None

    def _on_fills_inner(self, fills: list[Fill], aggressor: Optional[Order]) -> None:
        agg_amt = 0.0
        fx = self.fx_rate
        for f in fills:
            px = f.price / 100.0
            px_cny = px * fx
            amt = px * f.qty
            amt_cny = amt * fx
            ba = self.order_agent.get(f.buy.oid)
            sa = self.order_agent.get(f.sell.oid)
            if ba is not None:
                fee_t = self._calc_fill_fee(ba, f.buy, BUY, amt_cny)
                res_part = f.buy.price / 100.0 * fx * f.qty + fee_t
                left = self.reserved.get(f.buy.oid, 0.0)
                use = min(left, res_part) if f.buy.rem > 0 else left
                self.reserved[f.buy.oid] = left - use
                ba.settle_buy(f.buy.owner, self.sym, f.qty, px_cny, fee_t, use)
                ba.on_fill(f.buy, f.qty, f.price, self)
            if sa is not None:
                fee_s = self._calc_fill_fee(sa, f.sell, SELL, amt_cny)
                sa.settle_sell(f.sell.owner, self.sym, f.qty, px_cny, fee_s)
                sa.on_fill(f.sell, f.qty, f.price, self)
            self._record_trade(f)
            agg_amt += amt_cny
            self.eng.regulator.on_fill(self, f)
        for f in fills:
            for o in (f.buy, f.sell):
                if o.rem == 0 and o is not aggressor and o.oid in self.order_agent:
                    self._finish(o, "filled")
        if aggressor is not None and fills:
            q = sum(f.qty for f in fills)
            w = 1.0
            gap = self.consensus_gap()
            if (aggressor.side == BUY and gap < 0) or (aggressor.side == SELL and gap > 0):
                scale = max(2.0 / max(1.0, self.mid_c()), 0.1 * self.sigma)
                w = 1.0 - 0.8 * min(1.0, abs(gap) / (3.0 * scale))
            self.S += aggressor.side * q * w
            self.S_slow += aggressor.side * q * w
            self.recent_side_flow.append((self.t, aggressor.side, q))
            b = size_bucket(agg_amt)
            self.flow[b][0 if aggressor.side == BUY else 1] += agg_amt
            self.tape.append((self.t, fills[-1].price, q, aggressor.side, aggressor.cls))

    def _record_trade(self, f: Fill) -> None:
        p = f.price
        q = f.qty
        row = self.price_volume.setdefault(p, [0, 0, 0])
        row[f.aggressor] += q  # index 0 auction, 1 buy, -1 sell
        if not self.is_us:
            self._publish_fill(f)
        amt = p / 100.0 * q
        self.last = p
        if self.open is None:
            self.open = p
        self.high = p if self.high is None else max(self.high, p)
        self.low = p if self.low is None else min(self.low, p)
        self.volume += q
        self.amount += amt
        self.n_trades += 1
        if f.aggressor == BUY:
            self.outer += q
        elif f.aggressor == SELL:
            self.inner += q
        for c in (f.buy.cls, f.sell.cls):
            self.class_vol[c] += q
            self.class_amt[c] += amt
        if p >= self.up:
            self.limit_up_touched = True
        if p <= self.dn:
            self.limit_dn_touched = True
        mi = R.minute_index(self.t) if self.phase != "CLOSE_AUCTION" else 240
        if self.phase == "CLOSED":
            mi = 240
        bar = self.bars[mi]
        if bar is None:
            bar = {"o": p, "h": p, "l": p, "c": p, "v": 0, "a": 0.0}
            self.bars[mi] = bar
        bar["h"] = max(bar["h"], p)
        bar["l"] = min(bar["l"], p)
        bar["c"] = p
        bar["v"] += q
        bar["a"] += amt
        if f.aggressor == 0:
            self.tape.append((self.t, p, q, 0, "A"))

    def _publish_fill(self, fill: Fill) -> None:
        """Use the last price, true turnover and net aggressive side of the interval."""
        if not fill.aggressor:
            slot = -1 if self.t < R.T_0930 else -2
        else:
            # one print per Level-1 snapshot (3 s) with volume, as on the real feed
            start = R.T_0930 if self.t < R.T_1300 else R.T_1300
            slot = start + int((self.t - start) / ev.PRINT_INTERVAL_SEC)
        if not self.prints or self.prints[-1][0] != slot:
            self.prints.append([slot, self.t, fill.price, 0, 0, 0])
        row = self.prints[-1]
        row[1], row[2] = self.t, fill.price
        row[3] += fill.qty
        row[4] += fill.qty * fill.aggressor
        row[5] += fill.price * fill.qty

    # ------------------------------------------------------------- auctions
    aggressor: Optional[Order] = None
    in_auction = False

    def _auction(self, final: bool) -> None:
        self.in_auction = True
        try:
            self._auction_inner(final)
        finally:
            self.in_auction = False

    def _auction_inner(self, final: bool) -> None:
        ref = self.prev_close if self.open is None else (self.last or self.prev_close)
        price, vol, imb = self.book.auction_equilibrium(ref, self.dn, self.up)
        self.auction_indicative = (price, vol, imb)
        if not final or price is None:
            return
        stp: list[Order] = []
        fills = self.book.auction_uncross(price, self.t, stp_cancels=stp)
        for r in stp:
            self.eng.regulator.on_stp(self, r)
            self._finish(r, "stp_cancelled")
        fx = self.fx_rate
        for f in fills:
            ba = self.order_agent.get(f.buy.oid)
            sa = self.order_agent.get(f.sell.oid)
            px_cny = f.price / 100.0 * fx
            amt_cny = px_cny * f.qty
            if ba is not None:
                fee_t = self._calc_fill_fee(ba, f.buy, BUY, amt_cny)
                res_part = f.buy.price / 100.0 * fx * f.qty + fee_t
                left = self.reserved.get(f.buy.oid, 0.0)
                use = min(left, res_part) if f.buy.rem > 0 else left
                self.reserved[f.buy.oid] = left - use
                ba.settle_buy(f.buy.owner, self.sym, f.qty, px_cny, fee_t, use)
                ba.on_fill(f.buy, f.qty, f.price, self)
            if sa is not None:
                fee_s = self._calc_fill_fee(sa, f.sell, SELL, amt_cny)
                sa.settle_sell(f.sell.owner, self.sym, f.qty, px_cny, fee_s)
                sa.on_fill(f.sell, f.qty, f.price, self)
            self._record_trade(f)
            self.eng.regulator.on_fill(self, f)
        for f in fills:
            for o in (f.buy, f.sell):
                if o.rem == 0 and o.oid in self.order_agent:
                    self._finish(o, "filled")
        if not fills and self.open is None and final:
            pass

    # ----------------------------------------------------------------- clock
    def set_phase(self, new: str) -> None:
        old = self.phase
        if new == old:
            return
        if old in ("OPEN_AUCTION", "OPEN_AUCTION_NC") and new in ("PRE_OPEN", "CONTINUOUS"):
            self._auction(final=True)
            self.eng.regulator.auction_checks(self, "open")
        if new == "CLOSE_AUCTION":
            self.close_ref = self.last_or_prev()
        self.phase = new
        if new == "CONTINUOUS" and old in ("PRE_OPEN", "OPEN_AUCTION", "OPEN_AUCTION_NC"):
            q = self.preopen_queue
            self.preopen_queue = []
            for args in q:
                self.submit(*args)
        if new == "CLOSED":
            if old == "CLOSE_AUCTION":
                self._auction(final=True)
                self.eng.regulator.auction_checks(self, "close")
            self._expire_all()
        for a in self.agents:
            a.on_phase(self, old, new)

    def _expire_all(self) -> None:
        for o in self.book.expire_all():
            self._finish(o, "expired")
        for o in self.cage_pending:
            self._finish(o, "expired")
        self.cage_pending = []

    def _release_cage(self) -> None:
        if not self.cage_pending or self.phase != "CONTINUOUS":
            return
        keep = []
        for o in self.cage_pending:
            lo, hi = R.price_cage(o.side, self.spec.board, self.book.best_bid(), self.book.best_ask(),
                                  self.last, self.prev_close)
            if lo <= o.price <= hi:
                ag = self.order_agent.get(o.oid)
                if ag is not None:
                    ag.on_cage_release(o)
                stp: list[Order] = []
                fills = self.book.match(o, o.price, self.t, stp_cancels=stp)
                for r in stp:
                    self.eng.regulator.on_stp(self, r)
                    self._finish(r, "stp_cancelled")
                if fills:
                    self._on_fills(fills, o)
                if o.rem > 0:
                    self.book.rest(o)
                    self.eng.regulator.after_rest(self, o)
                else:
                    self._finish(o, "filled")
            else:
                keep.append(o)
        self.cage_pending = keep

    def step(self, dt: float, d_market: float, d_style: float = 0.0) -> None:
        """Advance this stock by dt sim-seconds.  d_market = market factor increment (log);
        d_style = size-style factor increment (exposure self.style_exp, see market_l0)."""
        if self.suspended:
            self.t = min(R.DAY_END, self.t + dt)
            return
        t_new = min(R.DAY_END, self.t + dt)
        new_phase = R.phase(t_new)
        self.t = t_new
        if new_phase != self.phase:
            self.set_phase(new_phase)
        if self.phase == "CLOSED":
            return
        self._cache = {}
        # latent dynamics: variance follows the real intraday U-profile (evidence.INTRADAY_VAR_W)
        k = R.slot5(self.t)
        if k is not None and self.phase in ("CONTINUOUS", "CLOSE_AUCTION"):
            w = ev.INTRADAY_VAR_W[k] / 300.0
            dW = self.rng.gauss(0.0, 1.0) * math.sqrt(self._var_i * w * dt)
        else:
            dW = 0.0
        d_pub = self.spec.beta * d_market + self.style_exp * d_style + dW
        # intraday sentiment: Ornstein–Uhlenbeck, e-folding 30 min, s.d. from the real variance ratio
        if self.spec.noise_frac > 0 and k is not None and self.phase == "CONTINUOUS":
            a = math.exp(-dt / ev.SENTIMENT_TAU_SEC)
            s_u = self.spec.noise_frac * ev.LATENT_VOL_FRACTION * self.sigma * self.v_day
            self.u = self.u * a + math.sqrt(max(0.0, 1.0 - a * a)) * s_u * self.rng.gauss(0.0, 1.0)
        ev_left = getattr(self, "ev_left", 0.0)
        if ev_left and self.phase == "CONTINUOUS":
            d_ev = ev_left * min(1.0, dt / max(dt, self.ev_end - self.t))
            self.ev_left = ev_left - d_ev
            d_pub += d_ev
        self.fv += d_pub
        self.belief += d_pub
        # private information slowly becomes public (fv → belief over days)
        self.belief += ev.INFO_DIFFUSION_PER_SEC * dt * (self.fv - self.belief)
        self.S *= math.exp(-dt / ev.IMPACT_MEMORY_SEC)
        self.S_slow *= math.exp(-dt / ev.IMPACT_SLOW_MEMORY_SEC)
        self.attention = 1.0 + (self.attention - 1.0) * math.exp(-dt / 1800.0)
        # agents
        for a in self.agents:
            a.step(self, dt)
        self._release_cage()
        if self.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "CLOSE_AUCTION") and \
                self.t - getattr(self, "_last_ind", -1e9) >= 3.0:
            self._last_ind = self.t
            self._auction(final=False)
        # marks for momentum / volume statistics
        if self.t - self._last_mark >= 2.0:
            self._last_mark = self.t
            self.mid_hist.append((self.t, self.mid_c()))
            self.vol_marks.append((self.t, self.volume))
            if self.book.best_bid() == self.up:
                self.seal_hist.append((self.t, self.book.qty_at(BUY, self.up)))
        if self.is_us and self.phase == "CONTINUOUS":
            self._luld_update()
        self.eng.regulator.on_step(self)

    # ------------------------------------------------------------------ news
    def inject_news(self, jump: float, title: str) -> None:
        """Fundamental news: fv jumps fully, the public part reaches belief at once."""
        self.fv += jump
        self.belief += 0.5 * jump
        self.attention += 2.5 + 40.0 * abs(jump)
        self.news.append({"t": self.t, "time": R.clock_str(self.t), "title": title, "jump": jump})
        for a in self.agents:
            a.on_news(self, jump)

    def inject_public(self, jump: float, attention: float = 1.0) -> None:
        """A public announcement (e.g. 减持计划): consensus and value move at once."""
        self.fv += jump
        self.belief += jump
        self.attention += attention
        for a in self.agents:
            a.on_news(self, jump)

    # --------------------------------------------------------------- day roll
    def start_day(self, day_index: int, date: str, overnight_market: float, overnight_style: float = 0.0) -> None:
        self.day_index = day_index
        self.date = date
        self._reset_day_state()
        self.dn, self.up = R.price_limits(self.prev_close, self.spec.board)
        # daily volatility regime: AR(1) in log-vol, part common to the market
        phi, sd = ev.VOL_REGIME_PHI, ev.VOL_REGIME_SD
        if day_index > 0 or getattr(self, "_regime_started", False):
            eps = 0.6 * self.eng.regime_shock + 0.8 * self.rng.gauss(0.0, 1.0)
            self.vol_z = phi * self.vol_z + math.sqrt(1.0 - phi * phi) * eps
        self._regime_started = True
        self.v_day = math.exp(sd * self.vol_z - sd * sd)
        sig_gap = ev.LATENT_VOL_FRACTION * self.sigma * self.v_day
        sig = sig_gap * self.spec.range_scale          # intraday part, per-stock fitted scale
        g = self.gap_frac
        sm, gm, vm = self.eng.sigma_market, self.eng.gap_frac_market, self.eng.v_market
        b = self.spec.beta
        # intraday idiosyncratic latent variance (market part arrives through d_market)
        tot_intra = sig * sig * (1.0 - g * g)
        mkt_intra = (b * sm * vm) ** 2 * (1.0 - gm * gm)
        self._var_i = max(0.15 * tot_intra, tot_intra - mkt_intra)
        # overnight: the gap s.d. matches the stock's real |open/prev_close − 1|
        tot_gap = (g * sig_gap) ** 2
        var_gap_i = max(0.15 * tot_gap, tot_gap - (b * gm * sm * vm) ** 2)
        d = b * overnight_market + self.style_exp * overnight_style + self.rng.gauss(0.0, math.sqrt(var_gap_i))
        self.fv += d
        self.belief += d
        self.S = 0.0                      # transient impact does not survive the night
        self.S_slow *= math.exp(-3 * 3600.0 / ev.IMPACT_SLOW_MEMORY_SEC)
        self.attention = 1.0 + (self.attention - 1.0) * 0.5
        self.open_anchor_c = self.prev_close * math.exp(self.latent_level() - self._close_latent)
        for a in self.agents:
            a.on_day_start(self)

    def adopt_l0(self, st: dict, t: float) -> None:
        """Continue today from the whole-market layer (simcore.market_l0) without any jump.

        Called right after start_day() when a stock is promoted to full simulation mid-session:
        previous close, open, high/low, cumulative volume and minute bars are taken over; the
        consensus (belief) and fundamental value start at the current price; the daily volatility
        state is the one L0 drew for this stock today."""
        self.prev_close = int(st["prev_close"])
        self.dn, self.up = R.price_limits(self.prev_close, self.spec.board)
        self.open = st.get("open")
        self.high = st.get("high")
        self.low = st.get("low")
        self.last = st.get("last")
        self.volume = int(st.get("volume", 0))
        self.amount = float(st.get("amount", 0.0))
        bars = st.get("bars")
        if bars and len(bars) == 241:
            self.bars = bars
        ref = self.last or st.get("open_plan") or self.prev_close
        lp = math.log(max(1, ref) / 100.0)
        self.fv = lp
        self.belief = lp
        self.u = 0.0
        self.S = 0.0
        self.S_slow = 0.0
        self._close_latent = math.log(self.prev_close / 100.0)
        self.open_anchor_c = float(st.get("open_plan") or self.prev_close)
        if "vol_z" in st:
            phi, sd = ev.VOL_REGIME_PHI, ev.VOL_REGIME_SD
            self.vol_z = float(st["vol_z"])
            self.v_day = math.exp(sd * self.vol_z - sd * sd)
            sig = ev.LATENT_VOL_FRACTION * self.sigma * self.v_day * self.spec.range_scale
            g = self.gap_frac
            sm, gm, vm = self.eng.sigma_market, self.eng.gap_frac_market, self.eng.v_market
            tot_intra = sig * sig * (1.0 - g * g)
            mkt_intra = (self.spec.beta * sm * vm) ** 2 * (1.0 - gm * gm)
            self._var_i = max(0.15 * tot_intra, tot_intra - mkt_intra)
        self.t = t
        self.phase = R.phase(t)
        if self.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
            self.auction_indicative = (int(st.get("open_plan") or self.prev_close), 0, 0)
        self.mid_hist.clear()
        self.vol_marks.clear()
        self._last_mark = -1e9
        self._cache = {}
        # an unfinished theme/news move of the whole-market layer keeps unfolding here at the same pace
        self.ev_left = float(st.get("event_left", 0.0))
        self.ev_end = max(t + 60.0, float(st.get("event_end", t)))
        self.attention = 1.0 + float(st.get("attention", 0.0)) + (3.0 if st.get("sealed") else 0.0)

    def end_day(self) -> dict:
        close = self.last_or_prev()
        bar = {
            "date": self.date, "open": (self.open or close) / 100.0, "high": (self.high or close) / 100.0,
            "low": (self.low or close) / 100.0, "close": close / 100.0, "volume": self.volume,
            "amount": round(self.amount, 2), "sim": True,
            "main_net": round(sum(self.flow[k][0] - self.flow[k][1] for k in ("super", "large")), 0),
        }
        self._close_latent = self.latent_level()
        if not self.suspended:
            self.history.append(bar)
            pts = []
            cum_v, cum_a, lastp = 0, 0.0, None
            for i in range(241):
                b = self.bars[i]
                if b is not None:
                    cum_v += b["v"]
                    cum_a += b["a"]
                    lastp = b["c"]
                if lastp is None:
                    continue
                pts.append({"i": i, "price": round(lastp / 100.0, 2),
                            "avg": round(cum_a / cum_v, 3) if cum_v else round(lastp / 100.0, 2),
                            "vol": (b["v"] // 100) if b else 0, "amt": round(b["a"], 0) if b else 0.0})
            self.minute_hist.append({"date": self.date, "prev_close": round(self.prev_close / 100.0, 2), "points": pts})
        for a in self.agents:
            a.on_day_end(self)
        self.prev_close = close
        return bar

    # ------------------------------------------------------------- reporting
    def participant_shares(self) -> dict[str, float]:
        tot = sum(self.class_amt.values())
        if tot <= 0:
            return {c: 0.0 for c in CLASSES}
        return {c: self.class_amt[c] / tot for c in CLASSES}
