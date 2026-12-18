"""Stock universe and per-stock calibration from cached real daily bars."""
from __future__ import annotations

import json
import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .rules import classify, price_limits

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# float_shares: 流通股本（单位：股），用于换手率与持仓结构；
# 完整涵盖：上证主板 / 深证主板 / 创业板 / 科创板 / 北交所(北证) / ST风险警示 / 美股实盘现货与ETF。
SEED = [
    # symbol,    name,       sector,      float_shares,   style,   beta, hot
    # --- 上证主板 ---
    ("sh600519", "贵州茅台", "白酒",        12.56e8, "large", 0.85, False),
    ("sh600036", "招商银行", "银行",        206.0e8, "large", 0.85, False),
    ("sh601398", "工商银行", "银行",        2696.0e8, "large", 0.65, False),
    ("sh601127", "赛力斯",   "新能源车",    15.1e8,  "large", 1.35, False),
    ("sh600588", "用友网络", "软件AI",      34.1e8,  "mid",   1.40, False),
    ("sh600797", "浙大网新", "软件开发",    10.5e8,  "small", 1.50, True),
    # --- 深证主板 ---
    ("sz000001", "平安银行", "银行",        194.0e8, "large", 0.90, False),
    ("sz000858", "五粮液",   "白酒",        38.8e8,  "large", 0.95, False),
    ("sz002594", "比亚迪",   "汽车整车",    11.6e8,  "large", 1.10, False),
    ("sz002475", "立讯精密", "消费电子",    72.0e8,  "large", 1.25, False),
    ("sz002230", "科大讯飞", "人工智能",    21.6e8,  "mid",   1.30, False),
    ("sz000721", "西安饮食", "餐饮",        4.99e8,  "small", 1.20, True),
    ("sz000521", "长虹美菱", "家电",        7.8e8,   "small", 1.20, True),
    # --- 创业板 (20cm) ---
    ("sz300750", "宁德时代", "电池",        39.0e8,  "large", 1.20, False),
    ("sz300059", "东方财富", "证券",        135.0e8, "mid",   1.40, False),
    # --- 科创板 (20cm, 200+1股) ---
    ("sh688981", "中芯国际", "半导体",      19.7e8,  "large", 1.35, False),
    ("sh688256", "寒武纪-U", "半导体",      4.2e8,   "mid",   1.60, False),
    ("sh688027", "国盾量子", "量子科技",    0.80e8,  "small", 1.65, True),
    # --- 北交所 / 北证 (30cm, 100+1股) ---
    ("bj920799", "艾融软件", "金融科技",    1.40e8,  "small", 1.75, True),
    ("bj920185", "贝特瑞",   "电池材料",    11.1e8,  "mid",   1.30, False),
    ("bj920982", "锦波生物", "生物医药",    0.60e8,  "small", 1.45, True),
    # --- 风险警示 ST (10cm, 50万股限买) ---
    ("sz002024", "ST易购",   "商贸零售",    92.6e8,  "small", 1.15, True),
    # --- 美股实盘 (T+0, 无涨跌幅+LULD, 1股起买, USD报价/CNY统一结算) ---
    ("usNVDA",   "英伟达",   "美股AI芯片",  245.0e8, "large", 1.55, True),
    ("usAAPL",   "苹果",     "美股科技",    151.0e8, "large", 0.95, False),
    ("usTSLA",   "特斯拉",   "美股电车",    31.8e8,  "large", 1.75, True),
    ("usMSFT",   "微软",     "美股云计算",  74.3e8,  "large", 0.95, False),
    ("usSPY",    "标普500ETF", "美股宽基ETF", 9.2e8,  "large", 1.00, False),
    ("usQQQ",    "纳指100ETF", "美股科技ETF", 3.9e8,  "large", 1.25, False),
]

# Fallback stats if the kline cache is missing: (prev_close, sigma_d, adv_shares)
FALLBACK = {
    "sh600519": (1542.00, 0.0133, 4.10e6), "sz000001": (12.10, 0.0106, 1.53e8),
    "sh600036": (42.51, 0.0100, 9.45e7),   "sh601398": (8.93, 0.0095, 2.80e8),
    "sh601127": (40.66, 0.0320, 3.20e7),   "sh600588": (8.33, 0.0280, 4.50e7),
    "sz000858": (77.61, 0.0160, 2.10e7),   "sz002475": (44.75, 0.0240, 5.50e7),
    "sz300750": (206.34, 0.0302, 4.43e7),  "sh688981": (119.34, 0.0345, 4.65e7),
    "sh688256": (1001.55, 0.0470, 1.14e7), "sh688027": (367.00, 0.0420, 3.20e6),
    "sz300059": (18.17, 0.0202, 1.68e8),   "sz002594": (73.36, 0.0158, 2.85e7),
    "sz002230": (35.14, 0.0182, 2.25e7),   "sh600797": (8.13, 0.0367, 2.00e7),
    "sz000721": (9.14, 0.0408, 9.47e6),    "sz000521": (7.00, 0.0398, 2.28e7),
    "bj920799": (28.87, 0.0480, 6.00e6),   "bj920185": (16.71, 0.0310, 1.20e7),
    "bj920982": (123.17, 0.0380, 1.80e6),  "sz002024": (1.03, 0.0340, 8.50e7),
    "usNVDA":   (123.28, 0.0340, 1.80e8),  "usAAPL":   (326.57, 0.0155, 5.50e7),
    "usTSLA":   (363.56, 0.0390, 6.50e7),  "usMSFT":   (422.29, 0.0145, 2.50e7),
    "usSPY":    (696.15, 0.0105, 6.00e7),  "usQQQ":    (638.94, 0.0135, 4.50e7),
}

INDICES = [
    ("sh000001", "上证指数", 1.00),
    ("sz399001", "深证成指", 1.15),
    ("sh000300", "沪深300",  0.98),
    ("sh000016", "上证50",   0.90),
    ("sh000905", "中证500",  1.10),
    ("sh000852", "中证1000", 1.20),
    ("sz399006", "创业板指", 1.35),
    ("sh000688", "科创50",   1.55),
    ("bj899050", "北证50",   1.65),
    ("usSPX",    "标普500",  0.85),
    ("usNDX",    "纳斯达克", 1.10),
]


@dataclass
class StockSpec:
    symbol: str
    name: str
    sector: str
    exchange: str
    board: str
    float_shares: float
    style: str
    beta: float
    hot: bool
    prev_close_c: int
    sigma_d: float
    adv_shares: float
    history: list[dict] = field(default_factory=list)   # real daily bars (oldest→newest)
    gap_frac: float = 0.33          # overnight s.d. / σ, from the stock's real opening gaps
    regime_z0: float = 0.0          # starting daily-vol regime (real last-20d range vs 120d)
    holders: dict = field(default_factory=dict)          # data/holders/<sym>.json (东方财富F10 snapshot)
    noise_frac: float = 0.0         # intraday mean-reverting sentiment s.d. / σ (from real 30-min variance ratio)
    range_scale: float = 1.0        # fitted so simulated daily ranges match real ones (data/sim_calibration.json)

    @property
    def code(self) -> str:
        return self.symbol[2:]

    @property
    def currency(self) -> str:
        return "USD" if self.board == "US" else "CNY"

    @property
    def adv_amount(self) -> float:
        return self.adv_shares * self.prev_close_c / 100.0

    def limits(self) -> tuple[int, int]:
        return price_limits(self.prev_close_c, self.board)


def _bars_from_rows(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append({
            "date": r["time"], "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"]),
            "volume": int(r.get("volume_lots", 0)) * 100, "amount": float(r.get("turnover", 0.0)),
        })
    return out


def _read_rows(p: Path) -> list[dict]:
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _load_history(sym: str, *, fetch_missing: bool = True) -> list[dict]:
    """Real daily bars: the curated cache (data/kline_cache) or the whole-market cache
    (data/universe/klines, refreshed by tools/fetch_universe.py) — whichever is more recent."""
    a = _read_rows(DATA_DIR / "kline_cache" / f"{sym}_1d.json")
    b = _read_rows(DATA_DIR / "universe" / "klines" / f"{sym}.json")
    if not b:
        from . import browser
        if browser.in_browser():
            b = browser.remote_klines(sym)
        elif fetch_missing and not a and not sym.startswith("us") and not sym.startswith(("sh000", "sz399", "bj899")):
            from .datafeed import fetch_daily        # local server: this one stock, fetched once
            b = fetch_daily(sym)
    if b and (not a or b[-1].get("time", "") > a[-1].get("time", "")):
        # whole-market bars are unadjusted: show and calibrate them 前复权 (ex-rights gaps removed)
        from .chips import forward_adjust
        bars = _bars_from_rows(b)
        try:
            return forward_adjust(bars, classify(sym)[1])
        except Exception:
            return bars
    return _bars_from_rows(a)


CALIB_WINDOW = 120      # trading days; same window as tools/real_targets.py


def _calibrate(sym: str, hist: list[dict], board: str) -> tuple[float, float, float, float, float]:
    """prev close, σ_daily, ADV (shares), gap fraction, starting regime z from real daily bars."""
    from .chips import forward_adjust
    if len(hist) >= 30:
        h = forward_adjust(hist, board)[-(CALIB_WINDOW + 1):]
        rets, gaps, rngs = [], [], []
        for a, b in zip(h, h[1:]):
            if a["close"] > 0:
                rets.append(math.log(b["close"] / a["close"]))
                gaps.append(abs(b["open"] / a["close"] - 1.0))
                rngs.append((b["high"] - b["low"]) / a["close"])
        sigma = statistics.pstdev(rets) if len(rets) > 5 else 0.02
        sigma = min(0.06, max(0.008, sigma))
        vols = [x["volume"] for x in h[-40:] if x["volume"] > 0]
        adv = statistics.median(vols) if vols else 1e7
        gap_frac = min(0.6, max(0.15, statistics.mean(gaps) / 0.798 / sigma)) if gaps else 0.33
        z0 = 0.0
        if len(rngs) >= 40:
            r20 = statistics.mean(rngs[-20:])
            rall = statistics.mean(rngs)
            z0 = max(-2.0, min(2.0, math.log(max(1e-6, r20 / rall)) / 0.30))
        return h[-1]["close"], sigma, adv, gap_frac, z0
    pc, sg, adv = FALLBACK.get(sym, (10.0, 0.02, 2e7))
    return pc, sg, adv, 0.33, 0.0


def _noise_frac(sym: str) -> float:
    """Intraday mean-reversion strength from real 5-minute bars (data/real_intraday).

    VR30 = Σ(30-min r²) / (open-to-close r²).  An OU component with stationary s.d. s and
    e-folding 30 min gives VR30 ≈ (1 + 10.1x)/(1 + 2x), x = s²/σ_intraday².  The 21-day
    estimate is shrunk halfway toward 1 (no mean reversion) to limit noise.
    """
    p = DATA_DIR / "real_intraday" / f"{sym}_5m.json"
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))["bars"]
    except Exception:
        return 0.0
    by_day: dict[str, list] = {}
    for t, o, h, l, c, v in raw:
        by_day.setdefault(t[:10], []).append((o, c))
    rv30, oc = [], []
    for d, s in by_day.items():
        if len(s) != 48 or s[0][0] <= 0:
            continue
        o = s[0][0]
        pts = [o] + [s[k][1] for k in range(5, 48, 6)]
        rv30.append(sum(math.log(pts[i + 1] / pts[i]) ** 2 for i in range(len(pts) - 1)))
        oc.append(math.log(s[-1][1] / o) ** 2)
    if len(oc) < 10 or sum(oc) <= 0:
        return 0.0
    vr = 1.0 + 0.5 * (sum(rv30) / sum(oc) - 1.0)
    if vr <= 1.0:
        return 0.0
    x = (vr - 1.0) / max(1e-6, 10.1 - 2.0 * vr)
    return min(0.6, math.sqrt(max(0.0, x)))


_F10_SHARDS: dict[int, dict] = {}


def load_f10(sym: str) -> dict:
    """F10 股东资料 for any A share: curated snapshot → whole-market bulk shards
    (tools/fetch_f10_bulk.py) → in the browser the published shards → (local server) one request."""
    from . import browser
    if browser.in_browser():
        return browser.remote_f10(sym)
    k = browser.shard_of(sym)
    sh = _F10_SHARDS.get(k)
    if sh is None:
        try:
            sh = json.loads((DATA_DIR / "universe" / "f10" / f"shard_{k:02d}.json").read_text(encoding="utf-8"))
        except Exception:
            sh = {}
        _F10_SHARDS[k] = sh
    rec = sh.get(sym)
    if rec:
        return dict(rec)
    try:
        from .datafeed import fetch_f10
        return fetch_f10(sym)
    except Exception:
        return {}


def _load_holders(sym: str) -> dict:
    p = DATA_DIR / "holders" / f"{sym}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_sim_calibration() -> dict:
    """Per-stock scales fitted by tools/calib_range.py --fit (simulated vs real daily range)."""
    p = DATA_DIR / "sim_calibration.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("range_scale", {})
    except Exception:
        return {}


def build_universe() -> list[StockSpec]:
    specs = []
    scales = _load_sim_calibration()
    for sym, name, sector, fs, style, beta, hot in SEED:
        hist = _load_history(sym)
        ex, board = classify(sym, name)
        pc, sigma, adv, gap_frac, z0 = _calibrate(sym, hist, board)
        hold = _load_holders(sym)
        if hold.get("float_a_shares"):
            fs = float(hold["float_a_shares"])          # real 流通A股 from F10 snapshot
        specs.append(StockSpec(sym, name, sector, ex, board, fs, style, beta, hot,
                               int(round(pc * 100)), sigma, adv, hist, gap_frac, z0, hold, _noise_frac(sym),
                               float(scales.get(sym, 1.0))))
    return specs


def load_index_history(sym: str) -> list[dict]:
    hist = _load_history(sym)
    try:
        fresh = json.loads((DATA_DIR / "universe" / "indices.json").read_text(encoding="utf-8")).get(sym) or []
    except Exception:
        fresh = []
    if fresh and (not hist or fresh[-1]["time"] > hist[-1]["date"]):
        return _bars_from_rows(fresh)
    return hist


STYLE_CAP = (5e10, 1e10)        # ASSUMPTION: 流通市值 ≥500 亿为大盘、≥100 亿为中盘，其余小盘


def make_spec(sym: str, wm) -> Optional[StockSpec]:
    """StockSpec for any A share of the whole market (data/universe), for full (L1) simulation.

    Uses the stock's own real daily bars and, when a F10 snapshot exists, its holder structure;
    β and the hot flag come from the whole-market regression in tools/fetch_universe.py."""
    i = wm.index.get(sym)
    if i is None:
        return None
    name = wm.names[i]
    ex, board = classify(sym, name)
    hist = _load_history(sym)
    pc, sigma, adv, gap_frac, z0 = _calibrate(sym, hist, board)
    if not hist:
        pc, sigma, adv = float(wm.pc[i]), float(wm.sigma[i]), float(wm.adv[i])
    fs = float(wm.float_shares[i])
    hold = _load_holders(sym)
    if not hold:
        hold = load_f10(sym)
        if hold:
            hold.setdefault("total_shares", float(wm.total_shares[i]))
            hold.setdefault("float_a_shares", float(wm.float_shares[i]))
    if hold.get("float_a_shares"):
        fs = float(hold["float_a_shares"])
    fcap = fs * pc
    style = "large" if fcap >= STYLE_CAP[0] else ("mid" if fcap >= STYLE_CAP[1] else "small")
    sector = wm.industries[int(wm.ind[i])] if wm.industries else "其他"
    return StockSpec(sym, name, sector, ex, board, fs, style, float(wm.beta_m[i]) or 1.0, bool(wm.hot[i]),
                     int(round(pc * 100)), sigma, adv, hist, gap_frac, z0, hold, _noise_frac(sym),
                     float(_load_sim_calibration().get(sym, 1.0)))


def find(specs: list[StockSpec], sym: str) -> Optional[StockSpec]:
    for s in specs:
        if s.symbol == sym:
            return s
    return None
