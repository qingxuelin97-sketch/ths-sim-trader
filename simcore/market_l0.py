"""全市场层（L0）：沪深京全部 A 股（含 ST、*ST，不含新三板）每一只都在动。

为什么分两层
  完整撮合（订单簿 + 各类对手盘账户）一只股票就要几千到几万个账户，5,000 多只股票
  不可能全部这样跑。L0 用每只股票自己的真实日 K 标定的统计模型驱动价格和成交量，
  负责报价表、排行榜、涨跌家数、指数；你看哪只、持有哪只、在哪只上挂单，那一只就升
  到 L1（simcore.market.StockMarket，完整订单簿和对手盘），从 L0 当时的价格、高低点、
  成交量接着走，没有跳变。不再需要 L1 时降回 L0，从 L1 最后的状态继续。

L0 价格模型（每只股票 i，单位：相对昨收的对数价格 x）
  开盘：x = β_m·隔夜市场 + 个股跳空，跳空 s.d. 来自该股真实日K的 |开盘/昨收−1| 均值
  盘中：dx = β_m·dM + β_i·dI_行业 + σ_c·v·√(w_k·dt/300)·ε + 事件
        dM 市场因子（由引擎给出，与 L1 共用），dI 申万一级行业因子，
        β_m、β_i、σ_idio 由 tools/fetch_universe.py 用近 120 个交易日回归得到，
        w_k 为真实 5 分钟波动 U 型（evidence.INTRADAY_VAR_W），ε 标准正态，σ_c 为扣除事件方差后的连续部分，
        v 为日波动状态（AR(1)，evidence.VOL_REGIME_*）。
  消息跳变：泊松到达，幅度 ~ N(0, (2.5σ)²)，热门股频率更高（ASSUMPTION，见 JUMP_* 常量）。
  涨跌停：价格被限制在涨跌停价，潜在价格继续演化；潜在价格回到板内即「炸板」。
  成交量：日均量 × 真实 5 分钟成交量分布（evidence.INTRADAY_VOL_SHARE）× 日成交状态，
        和价格变动幅度正相关，封板时缩量。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Optional

import numpy as np

from . import evidence as ev
from . import rules as R

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
UNIVERSE_FILE = DATA_DIR / "universe" / "universe.json"

# 消息跳变：到达率（每只股票每个交易日，热门股 ×3）、幅度 s.d. = 2.5σ、向上占比。
# 到达率与向上占比由 tools/calib_breadth.py 用真实引擎对照真实日K标定（2026-07-06 起 113 个交易日）：
# 跌停 26.4 家/日（主板新增 18.6）、涨停 70.5 家/日，截面标准差 3.0%。幅度 s.d. 仍是假设（ASSUMPTION）。
JUMP_PER_DAY = 0.033
JUMP_HOT_MULT = 3.0
JUMP_SD_SIGMA = 2.5
JUMP_UP_SHARE = 0.65
JUMP_DOWN_SCALE = 0.92  # 非对称消息冲击，按分板块新增跌停和主板大波动频率标定
SESSION_SEC = R.T_1500 - R.T_0930          # 4 h of trading on the sim clock (lunch skipped)

BOARD_CODE = {"MAIN": 0, "ST": 1, "STAR": 2, "CHINEXT": 3, "BSE": 4}

# 题材 / 消息事件：大涨大跌、涨停跌停、连板的频率按板块校准到真实日K（近 120 个交易日，
# 5,580 只股票，tools/fetch_universe.py 数据；校准脚本 tools/calib_l0.py）。
# 每只股票每天以一定概率出现一个「事件」：方向、幅度（对数收益）、开始时间、持续时间；
# 昨日涨停 / 跌停的股票今天出现同向事件的概率更高（连板效应：真实主板涨停次日再涨停 21%）。
EVENT_UP = {"MAIN": 0.014, "ST": 0.012, "STAR": 0.017, "CHINEXT": 0.016, "BSE": 0.011}
EVENT_DN = {"MAIN": 0.005, "ST": 0.010, "STAR": 0.010, "CHINEXT": 0.008, "BSE": 0.007}
# fresh (non-continuation) down events are smaller: real main-board limit-down closes are 0.76% of
# stock-days against 2.02% limit-up (asymmetric)
DN_SIZE_SCALE = {"MAIN": 0.75, "ST": 0.85, "STAR": 0.8, "CHINEXT": 0.8, "BSE": 0.9}
EVENT_SIZE = {"MAIN": (0.03, 0.14), "ST": (0.03, 0.14), "STAR": (0.04, 0.17), "CHINEXT": (0.04, 0.17),
              "BSE": (0.04, 0.22)}
CONT_UP = {"MAIN": 0.48, "ST": 0.38, "STAR": 0.40, "CHINEXT": 0.36, "BSE": 0.20}   # P(上涨事件 | 昨日涨停)
CONT_DN = {"MAIN": 0.50, "ST": 0.80, "STAR": 0.55, "CHINEXT": 0.40, "BSE": 0.40}   # P(下跌事件 | 昨日跌停)
EVENT_MEAN_ONSET_MIN = 50.0
HOT_EVENT_MULT = 1.6


def load_universe(path: Path = UNIVERSE_FILE) -> Optional[dict]:
    try:
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
        if snap.get("rows"):
            return snap
    except Exception:
        return None
    return None


def _round_price(p: np.ndarray) -> np.ndarray:
    return np.maximum(0.01, np.floor(p * 100.0 + 0.5 + 1e-7) / 100.0)


class WholeMarket:
    """Vectorised state of every A share; L1 rows are written by `sync_from_l1`."""

    def __init__(self, snap: dict, seed: int = 0) -> None:
        F = snap["fields"]
        cols = {f: [r[i] for r in snap["rows"]] for i, f in enumerate(F)}
        self.syms: list[str] = [s.lower() for s in cols["symbol"]]
        self.N = len(self.syms)
        self.index = {s: i for i, s in enumerate(self.syms)}
        self.names: list[str] = list(cols["name"])
        self.codes: list[str] = [s[2:] for s in self.syms]
        self.py: list[str] = [str(p or "") for p in cols.get("py", [""] * self.N)]
        self.board: list[str] = list(cols["board"])
        self.exchange: list[str] = [s[:2].upper() for s in self.syms]
        self.industries: list[str] = list(snap.get("industries") or ["其他"])
        self.ind = np.array(cols["industry"], dtype=np.int32)
        self.trade_date: str = snap.get("trade_date") or ""
        f = lambda k, d=0.0: np.array([d if v is None else float(v) for v in cols.get(k, [d] * self.N)], dtype=float)
        self.pc = np.maximum(0.01, f("prev_close", 1.0))
        self.total_shares = np.maximum(1.0, f("total_shares", 1e8))
        self.float_shares = np.maximum(1.0, f("float_shares", 1e8))
        self.sigma = np.clip(f("sigma", 0.025), 0.004, 0.10)
        self.beta_m = np.clip(f("beta_m", 1.0), 0.0, 2.5)
        self.beta_i = np.clip(f("beta_i", 0.5), 0.0, 2.0)
        self.sig_id = np.clip(f("sigma_idio", 0.02), 0.002, 0.10)
        self.adv = np.maximum(1e4, f("adv", 1e6))
        self.gap = np.clip(f("gap", 0.006), 0.0005, 0.05)
        self.range_real = f("range", 0.03)
        self.turn_real = f("turnover_pct", 1.0)
        self.hot = np.array([bool(v) for v in cols.get("hot", [0] * self.N)])
        self.n_days = f("n_days", 250)
        self.market_sigma = float(snap.get("market_sigma") or 0.009)
        isd = snap.get("industry_sigma") or []
        self.ind_sigma = np.array([float(x) for x in isd] if len(isd) == len(self.industries)
                                  else [0.008] * len(self.industries))
        self.lim_pct = np.array([R.LIMIT_PCT.get(b, 0.10) for b in self.board])
        self.ev_up = np.array([EVENT_UP.get(b, 0.03) for b in self.board]) * np.where(self.hot, HOT_EVENT_MULT, 1.0)
        self.ev_dn = np.array([EVENT_DN.get(b, 0.02) for b in self.board])
        self.ev_lo = np.array([EVENT_SIZE.get(b, (0.03, 0.15))[0] for b in self.board])
        self.ev_hi = np.array([EVENT_SIZE.get(b, (0.03, 0.15))[1] for b in self.board])
        self.cont_up = np.array([CONT_UP.get(b, 0.3) for b in self.board])
        self.dn_scale = np.array([DN_SIZE_SCALE.get(b, 0.9) for b in self.board])
        self.cont_dn = np.array([CONT_DN.get(b, 0.3) for b in self.board])
        # the stock's real σ already contains its big-move days: the continuous part is what is left
        # after the expected event variance (rate × E[size²]) is taken out
        ev_var = (self.ev_up + self.ev_dn) * (self.ev_lo ** 2 + self.ev_lo * self.ev_hi + self.ev_hi ** 2) / 3.0
        # …and after the expected news-jump variance (rate × (JUMP_SD_SIGMA·σ)²): before this was taken out
        # the jumps were counted twice — cross-sectional s.d. 3.5% vs real 3.0%, 41 limit-downs/day vs 26.5
        jump_var = JUMP_PER_DAY * np.where(self.hot, JUMP_HOT_MULT, 1.0) * (JUMP_SD_SIGMA * self.sigma) ** 2
        self.sig_id = np.sqrt(np.maximum(0.25 * self.sig_id ** 2, self.sig_id ** 2 - ev_var - jump_var))
        self.lu_prev = np.array([bool(v) for v in cols.get("lu_last", [0] * self.N)])
        self.ld_prev = np.array([bool(v) for v in cols.get("ld_last", [0] * self.N)])
        self.ev_drift = np.zeros(self.N)
        self.ev_t0 = np.zeros(self.N)
        self.ev_dur = np.ones(self.N)
        self.ev_prog = np.zeros(self.N)
        # 新股：N 开头为上市首日；C 开头为创业板/科创板上市前 5 日（无涨跌幅限制）
        self.first_day = np.array([n.startswith("N") for n in self.names])
        self.no_limit = np.array([(n.startswith(("N", "C")) and b in ("STAR", "CHINEXT", "BSE"))
                                  for n, b in zip(self.names, self.board)])
        self.rng = np.random.default_rng(seed)
        self.vol_z = np.zeros(self.N)
        self.v = np.ones(self.N)
        self.vmult = np.ones(self.N)
        self.l1 = np.zeros(self.N, dtype=bool)
        self.attention = np.zeros(self.N)            # added on news / announcements, decays
        # 大小盘风格暴露：流通市值对数的标准化值 × κ；κ 使上证指数（沪市按总市值加权）的风格波动
        # 等于 evidence.STYLE_INDEX_SD（每单位风格因子）
        lcap = np.log(np.maximum(1e6, self.float_shares * self.pc))
        z = np.clip((lcap - lcap.mean()) / max(1e-9, lcap.std()), -2.5, 3.5)
        z = z - z.mean()
        sh = np.array([s.startswith("sh") for s in self.syms])
        w = self.total_shares * self.pc * sh
        b_sse = float((w * z).sum() / max(1.0, w.sum()))
        self.style = z * (ev.STYLE_INDEX_SD / b_sse if b_sse > 0.1 else 0.0)
        self.hist: list[dict[str, Any]] = []         # simulated daily bars (one dict of arrays per day)
        self.day_index = 0
        self.date = ""
        self._new_day_arrays()

    # ------------------------------------------------------------------ limits
    def _limits(self) -> None:
        up = _round_price(self.pc * (1.0 + self.lim_pct))
        dn = _round_price(self.pc * (1.0 - self.lim_pct))
        # 主板新股上市首日：+44% / −36%（有效申报价格范围）；双创、北交所新股前 5 日 / 首日不设涨跌幅
        main_new = self.first_day & ~self.no_limit
        up = np.where(main_new, _round_price(self.pc * 1.44), up)
        dn = np.where(main_new, _round_price(self.pc * 0.64), dn)
        up = np.where(self.no_limit, _round_price(self.pc * 20.0), up)
        dn = np.where(self.no_limit, 0.01, dn)
        self.up, self.dn = up, dn

    def _new_day_arrays(self) -> None:
        N = self.N
        self._limits()
        self.open = np.full(N, np.nan)
        self.high = np.full(N, np.nan)
        self.low = np.full(N, np.nan)
        self.last = self.pc.copy()
        self.vol = np.zeros(N)
        self.amt = np.zeros(N)
        self.x = np.zeros(N)
        self.open_plan = self.pc.copy()
        self.sealed = np.zeros(N, dtype=np.int8)
        self.last_qty = np.zeros(N, dtype=np.int32)     # 现手 (lots) of the latest print
        self.mp = np.full((N, 241), np.nan, dtype=np.float32)
        self.mv = np.zeros((N, 241), dtype=np.float32)
        self.opened = False

    # --------------------------------------------------------------- day cycle
    def start_day(self, day_index: int, date: str, overnight_market: float, regime_shock: float,
                  overnight_style: float = 0.0) -> None:
        self.day_index = day_index
        self.date = date
        self._new_day_arrays()
        rng = self.rng
        phi, sd = ev.VOL_REGIME_PHI, ev.VOL_REGIME_SD
        eps = 0.6 * regime_shock + 0.8 * rng.standard_normal(self.N)
        self.vol_z = phi * self.vol_z + math.sqrt(1.0 - phi * phi) * eps
        self.v = np.exp(sd * self.vol_z - sd * sd)
        # 日成交状态：与波动状态正相关，外加个股噪声（ASSUMPTION：对数 s.d. 0.25）
        self.vmult = self.v * np.exp(0.25 * rng.standard_normal(self.N) - 0.03125)
        self.attention *= 0.5
        # 隔夜跳空：|gap| 的真实均值 → 正态 s.d.（×√(π/2)）；市场部分由 β_m·overnight 给出
        s_gap = self.gap * 1.2533 * self.v
        mkt_part = (self.beta_m * abs(overnight_market))
        idio_sd = np.sqrt(np.maximum(0.15 * s_gap ** 2, s_gap ** 2 - mkt_part ** 2))
        g = self.beta_m * overnight_market + self.style * overnight_style + idio_sd * rng.standard_normal(self.N)
        # 事件：方向、幅度、开始时间、持续时间
        p_up = np.where(self.lu_prev, self.cont_up, self.ev_up)
        p_dn = np.where(self.ld_prev, self.cont_dn, self.ev_dn)
        u = rng.random(self.N)
        sign = np.where(u < p_up, 1.0, np.where(u < p_up + p_dn, -1.0, 0.0))
        size = self.ev_lo + (self.ev_hi - self.ev_lo) * rng.random(self.N)
        cont = (self.lu_prev & (sign > 0)) | (self.ld_prev & (sign < 0))
        size = np.where((sign < 0) & ~cont, size * self.dn_scale, size)
        self.ev_drift = sign * size
        gap_share = np.where(cont, 0.25 + 0.6 * rng.random(self.N), 0.25 * rng.random(self.N))
        g = g + self.ev_drift * gap_share
        self.ev_prog = gap_share * (sign != 0)
        self.ev_t0 = R.T_0930 + np.minimum(rng.exponential(EVENT_MEAN_ONSET_MIN * 60.0, self.N), SESSION_SEC - 600)
        self.ev_dur = 60.0 * (5.0 + 55.0 * rng.random(self.N))
        self.vmult = self.vmult * (1.0 + 6.0 * np.abs(self.ev_drift))
        self.open_plan = np.clip(_round_price(self.pc * np.exp(g)), self.dn, self.up)
        self.x = np.log(self.open_plan / self.pc)
        self.last = self.open_plan.copy()             # 9:15–9:25 显示虚拟匹配价

    def _open_auction(self) -> None:
        rows = ~self.l1
        o = self.open_plan
        self.open = np.where(rows, o, self.open)
        self.high = np.where(rows, o, self.high)
        self.low = np.where(rows, o, self.low)
        self.last = np.where(rows, o, self.last)
        av = self.adv * ev.OPEN_AUCTION_VOL_SHARE / 100.0 * self.vmult
        av = np.floor(av / 100.0) * 100.0
        self.vol = np.where(rows, self.vol + av, self.vol)
        self.amt = np.where(rows, self.amt + av * o, self.amt)
        self.mp[rows, 0] = o[rows]
        self.mv[rows, 0] += av[rows]
        self.opened = True

    def end_day(self) -> None:
        o = np.where(np.isnan(self.open), self.last, self.open)
        h = np.where(np.isnan(self.high), self.last, self.high)
        l = np.where(np.isnan(self.low), self.last, self.low)
        self.hist.append({"date": self.date, "o": o.astype(np.float32), "h": h.astype(np.float32),
                          "l": l.astype(np.float32), "c": self.last.astype(np.float32),
                          "v": self.vol.astype(np.float64), "a": self.amt.astype(np.float64)})
        if len(self.hist) > 250:
            self.hist.pop(0)
        traded = ~np.isnan(self.open)
        self.lu_prev = traded & (self.last >= self.up - 1e-9) & ~self.no_limit
        self.ld_prev = traded & (self.last <= self.dn + 1e-9) & ~self.no_limit
        self.pc = self.last.copy()
        self.first_day[:] = False

    # ------------------------------------------------------------------- step
    def step(self, t_prev: float, t_new: float, dM: float, dI: np.ndarray, dS: float = 0.0) -> None:
        if t_new < R.T_0925:
            return
        if not self.opened and t_prev < R.T_0925 + 1e-9 <= t_new + 1e-9:
            self._open_auction()
        if t_new <= R.T_0930:
            return
        k = R.slot5(t_new)
        if k is None:
            return
        h = t_new - max(t_prev, R.T_0930)
        if h <= 0:
            return
        rng = self.rng
        rows = ~self.l1
        w = ev.INTRADAY_VAR_W[k] * h / 300.0
        eps = rng.standard_normal(self.N)          # fat tails come from the event process
        # idiosyncratic intraday part: the overnight share of variance is taken out
        sid = self.sig_id * np.sqrt(np.maximum(0.2, 1.0 - (self.gap * 1.2533 / self.sigma) ** 2))
        dx = self.beta_m * dM + self.beta_i * dI[self.ind] + self.style * dS + sid * self.v * math.sqrt(w) * eps
        active = self.ev_drift != 0
        if active.any():
            f = np.clip((t_new - self.ev_t0) / self.ev_dur, 0.0, 1.0)
            f = np.maximum(f, self.ev_prog)
            dx = dx + np.where(active, self.ev_drift * (f - self.ev_prog), 0.0)
            self.ev_prog = np.where(active, f, self.ev_prog)
        lam = (JUMP_PER_DAY * h / SESSION_SEC) * np.where(self.hot, JUMP_HOT_MULT, 1.0) * (1.0 + self.attention)
        jump = rng.random(self.N) < lam
        if jump.any():
            nj = int(jump.sum())
            # news jumps are skewed up in A shares (real limit-ups outnumber limit-downs ≈2.7:1)
            sgn = np.where(rng.random(nj) < JUMP_UP_SHARE, 1.0, -JUMP_DOWN_SCALE)
            dx[jump] += sgn * np.abs(rng.standard_normal(nj)) * JUMP_SD_SIGMA * self.sigma[jump]
            self.attention[jump] += 1.0
        self.x = np.where(rows, self.x + dx, self.x)
        lat = self.pc * np.exp(self.x)
        price = np.clip(_round_price(lat), self.dn, self.up)
        sealed = np.where(lat >= self.up, 1, np.where(lat <= self.dn, -1, 0)).astype(np.int8)
        # volume: real 5-min volume share × daily turnover state, more when the price moves
        base = self.adv * (ev.INTRADAY_VOL_SHARE[k] / 100.0) * (h / 300.0) * self.vmult
        move = np.abs(eps) * (1.0 + 2.0 * jump)
        # E[0.55 + 0.45·|ε|] = 0.909 for a standard normal: normalised so the day's volume matches ADV
        mult = (0.55 + 0.45 * move) / 0.909 * np.where(sealed != 0, 0.25, 1.0)
        dv = base * mult * rng.gamma(2.0, 0.5, self.N)
        dv = np.where(rows, dv, 0.0)
        self.last = np.where(rows, price, self.last)
        self.sealed = np.where(rows, sealed, self.sealed)
        self.vol += dv
        self.amt += dv * self.last
        # 现手: the step's volume split into prints of ~¥50k (ASSUMPTION on the typical trade size)
        n_tr = np.maximum(1.0, dv * self.last / 50_000.0)
        lq = np.maximum(1.0, np.round(dv / n_tr / 100.0 * rng.uniform(0.4, 1.8, self.N)))
        self.last_qty = np.where(rows & (dv > 0), lq, self.last_qty).astype(np.int32)
        self.high = np.where(rows, np.fmax(self.high, self.last), self.high)
        self.low = np.where(rows, np.fmin(self.low, self.last), self.low)
        mi = R.minute_index(t_new)
        self.mp[rows, mi] = self.last[rows]
        self.mv[rows, mi] += dv[rows].astype(np.float32)
        self.attention *= math.exp(-h / 1800.0)

    # ------------------------------------------------------------ L1 bridge
    def sync_from_l1(self, sym: str, m: Any) -> None:
        i = self.index.get(sym)
        if i is None:
            return
        last = m.last_or_prev() / 100.0
        self.last[i] = last
        if m.open is not None:
            self.open[i] = m.open / 100.0
        if m.high is not None:
            self.high[i] = m.high / 100.0
        if m.low is not None:
            self.low[i] = m.low / 100.0
        self.vol[i] = m.volume
        self.amt[i] = m.amount
        self.x[i] = math.log(max(0.01, last) / self.pc[i])
        self.sealed[i] = 1 if m.sealed_up() else (-1 if m.sealed_dn() else 0)

    def copy_minutes_from_l1(self, sym: str, m: Any) -> None:
        i = self.index.get(sym)
        if i is None:
            return
        for k, b in enumerate(m.bars):
            if b is not None:
                self.mp[i, k] = b["c"] / 100.0
                self.mv[i, k] = b["v"]

    def l1_init_state(self, sym: str) -> Optional[dict]:
        """Today's state for a stock being promoted to full simulation."""
        i = self.index.get(sym)
        if i is None:
            return None
        bars: list[Optional[dict]] = [None] * 241
        for k in range(241):
            p = self.mp[i, k]
            v = float(self.mv[i, k])
            if not np.isnan(p) and v > 0:
                pc = int(round(float(p) * 100))
                bars[k] = {"o": pc, "h": pc, "l": pc, "c": pc, "v": int(v), "a": v * float(p)}
        f = lambda a: None if np.isnan(a[i]) else int(round(float(a[i]) * 100))
        return {"prev_close": int(round(float(self.pc[i]) * 100)), "open": f(self.open), "high": f(self.high),
                "low": f(self.low), "last": int(round(float(self.last[i]) * 100)) if self.opened else None,
                "volume": int(self.vol[i]), "amount": float(self.amt[i]), "bars": bars,
                "open_plan": int(round(float(self.open_plan[i]) * 100)), "vol_z": float(self.vol_z[i]),
                "event_left": float(self.ev_drift[i] * (1.0 - self.ev_prog[i])),
                "event_end": float(self.ev_t0[i] + self.ev_dur[i]),
                "attention": float(self.attention[i]), "sealed": int(self.sealed[i])}

    # --------------------------------------------------------------- queries
    def board_mask(self, board: str) -> np.ndarray:
        b = np.array(self.board)
        if board in ("all", "", None):
            return np.ones(self.N, dtype=bool)
        if board == "sh":
            return np.array([e == "SH" for e in self.exchange])
        if board == "sz":
            return np.array([e == "SZ" for e in self.exchange])
        if board in ("bj", "bse"):
            return b == "BSE"
        if board in ("cyb", "chinext"):
            return b == "CHINEXT"
        if board in ("kcb", "star"):
            return b == "STAR"
        if board == "st":
            return np.array(["ST" in n.upper() for n in self.names])
        if board == "main":
            return (b == "MAIN") | (b == "ST")
        return np.ones(self.N, dtype=bool)

    def speed5(self, mi_now: int) -> np.ndarray:
        """5-minute price change % (涨速)."""
        if mi_now <= 0:
            return np.zeros(self.N)
        j = max(0, mi_now - 5)
        ref = self.mp[:, j].astype(float)
        ref = np.where(np.isnan(ref), self.pc, ref)
        return (self.last / ref - 1.0) * 100.0

    def columns(self, mi_now: int, elapsed_min: float) -> dict[str, np.ndarray]:
        pc = self.pc
        chg = self.last - pc
        pct = chg / pc * 100.0
        amp = np.where(np.isnan(self.high), 0.0, (np.nan_to_num(self.high) - np.nan_to_num(self.low)) / pc * 100.0)
        turnover = self.vol / self.float_shares * 100.0
        per_min = self.adv / 240.0
        vol_ratio = np.where(elapsed_min > 0.5, (self.vol / max(1.0, elapsed_min)) / per_min, 0.0)
        return {"price": self.last, "change": chg, "pct": pct, "amplitude": amp, "turnover": turnover,
                "vol_ratio": vol_ratio, "volume": self.vol, "amount": self.amt,
                "speed": self.speed5(mi_now), "float_cap": self.float_shares * self.last,
                "total_cap": self.total_shares * self.last}

    def bar_history(self, sym: str) -> list[dict]:
        i = self.index.get(sym)
        if i is None:
            return []
        out = []
        for d in self.hist:
            out.append({"date": d["date"], "open": round(float(d["o"][i]), 2), "high": round(float(d["h"][i]), 2),
                        "low": round(float(d["l"][i]), 2), "close": round(float(d["c"][i]), 2),
                        "volume": int(d["v"][i]), "amount": round(float(d["a"][i]), 2), "sim": True})
        return out

    def breadth(self) -> dict[str, Any]:
        chg = self.last - self.pc
        traded = self.vol > 0
        up = int(((chg > 1e-9) & traded).sum())
        dn = int(((chg < -1e-9) & traded).sum())
        lu = int(((self.last >= self.up - 1e-9) & traded & ~self.no_limit).sum())
        ld = int(((self.last <= self.dn + 1e-9) & traded & ~self.no_limit).sum())
        return {"up": up, "down": dn, "flat": int(self.N - up - dn), "limit_up": lu, "limit_down": ld,
                "amount": float(self.amt.sum()), "total": self.N}

    # ------------------------------------------------------------ persistence
    def state(self, keep_days: int = 60) -> dict[str, Any]:
        def r2(a):
            return [round(float(x), 3) for x in a]
        return {"syms": self.syms, "pc": r2(self.pc), "vol_z": [round(float(x), 3) for x in self.vol_z],
                "day_index": self.day_index, "date": self.date,
                "hist": [{"date": d["date"], "o": r2(d["o"]), "h": r2(d["h"]), "l": r2(d["l"]), "c": r2(d["c"]),
                          "v": [int(x) for x in d["v"]], "a": [round(float(x), 0) for x in d["a"]]}
                         for d in self.hist[-keep_days:]]}

    def load_state(self, st: dict[str, Any]) -> None:
        pos = [self.index.get(s) for s in st.get("syms", [])]

        def put(dst: np.ndarray, src: list) -> None:
            for j, i in enumerate(pos):
                if i is not None and j < len(src):
                    dst[i] = src[j]
        put(self.pc, st.get("pc", []))
        put(self.vol_z, st.get("vol_z", []))
        for d in st.get("hist", []):
            day = {"date": d["date"]}
            for k in ("o", "h", "l", "c"):
                arr = self.pc.astype(np.float32).copy()
                put(arr, d.get(k, []))
                day[k] = arr
            for k in ("v", "a"):
                arr = np.zeros(self.N)
                put(arr, d.get(k, []))
                day[k] = arr
            self.hist.append(day)
        self._new_day_arrays()


# ---------------------------------------------------------------------------- indices

class IndexBook:
    """Exchange indices computed from simulated constituent prices (chain-linked daily).

    上证指数 = 沪市全部 A 股（不含 ST、上市不满一年新股，2020 年修订规则）按总股本加权；
    其余指数在拿到官方成分股名单前用「按流通市值排名」近似（标注为近似）：
    深证成指 500 只、创业板指 100 只、科创50 50 只、北证50 50 只；沪深300 用新浪 hs300 名单。
    """

    def __init__(self, wm: WholeMarket, hs300: Optional[list[str]] = None) -> None:
        self.wm = wm
        n = wm.N
        b = np.array(wm.board)
        ex = np.array(wm.exchange)
        st = np.array(["ST" in nm.upper() for nm in wm.names])
        young = wm.n_days < 240
        fcap = wm.float_shares * wm.pc
        self.defs: dict[str, tuple[np.ndarray, np.ndarray, bool]] = {}

        def top(mask: np.ndarray, k: int) -> np.ndarray:
            idx = np.where(mask)[0]
            keep = idx[np.argsort(-fcap[idx])[:k]]
            out = np.zeros(n, dtype=bool)
            out[keep] = True
            return out
        sh_mask = (ex == "SH") & ((b == "MAIN") | (b == "STAR")) & ~st & ~young
        self.defs["sh000001"] = (sh_mask, wm.total_shares, False)
        self.defs["sz399001"] = (top((ex == "SZ") & ~st, 500), wm.float_shares, True)
        self.defs["sz399006"] = (top((b == "CHINEXT") & ~st, 100), wm.float_shares, True)
        self.defs["sh000688"] = (top((b == "STAR") & ~st, 50), wm.float_shares, True)
        self.defs["bj899050"] = (top(b == "BSE", 50), wm.float_shares, True)
        if hs300:
            m = np.zeros(n, dtype=bool)
            for s in hs300:
                i = wm.index.get(s)
                if i is not None:
                    m[i] = True
            self.defs["sh000300"] = (m, wm.float_shares, False)
        else:
            self.defs["sh000300"] = (top(~st & ((b == "MAIN") | (b == "STAR") | (b == "CHINEXT")), 300),
                                     wm.float_shares, True)
        # 上证50 / 中证500 / 中证1000：官方名单按日均总市值与成交额选样，这里用总市值排名近似（标注为近似）
        tcap = wm.total_shares * wm.pc
        big = ~st & ~young & ((b == "MAIN") | (b == "STAR") | (b == "CHINEXT"))
        order = np.where(big)[0][np.argsort(-tcap[np.where(big)[0]])]
        hs300_mask = self.defs["sh000300"][0]
        rest = [i for i in order if not hs300_mask[i]]

        def mask_of(ix: list) -> np.ndarray:
            out = np.zeros(n, dtype=bool)
            out[np.array(ix, dtype=int)] = True if len(ix) else False
            return out
        self.defs["sh000016"] = (top((ex == "SH") & big, 50), wm.float_shares, True)
        self.defs["sh000905"] = (mask_of(rest[:500]), wm.float_shares, True)
        self.defs["sh000852"] = (mask_of(rest[500:1500]), wm.float_shares, True)
        self._base: dict[str, float] = {}
        self.roll()

    def roll(self) -> None:
        """Start of day: weights × previous close become the chain-link base."""
        for k, (mask, w, _) in self.defs.items():
            self._base[k] = float((w[mask] * self.wm.pc[mask]).sum()) or 1.0

    def ratio(self, sym: str) -> Optional[float]:
        d = self.defs.get(sym)
        if d is None:
            return None
        mask, w, _ = d
        return float((w[mask] * self.wm.last[mask]).sum()) / self._base[sym]

    def approx(self, sym: str) -> bool:
        d = self.defs.get(sym)
        return bool(d and d[2])
