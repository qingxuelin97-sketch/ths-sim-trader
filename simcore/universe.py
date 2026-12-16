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

# float_shares: 流通A股股本（近似值，单位：股），用于换手率与持仓结构；
# style 决定参与者结构（见 evidence.TURNOVER_SHARE_TARGET）。
SEED = [
    # symbol,    name,       sector,      float_shares,   style,   beta, hot
    ("sh600519", "贵州茅台", "白酒",        12.56e8, "large", 0.85, False),
    ("sz000001", "平安银行", "银行",        194.0e8, "large", 0.90, False),
    ("sh600036", "招商银行", "银行",        206.0e8, "large", 0.85, False),
    ("sz300750", "宁德时代", "电池",        39.0e8,  "large", 1.20, False),
    ("sh688981", "中芯国际", "半导体",      19.7e8,  "large", 1.35, False),
    ("sh688256", "寒武纪-U", "半导体",      4.2e8,   "mid",   1.60, False),
    ("sz300059", "东方财富", "证券",        135.0e8, "mid",   1.40, False),
    ("sz002594", "比亚迪",   "汽车整车",    11.6e8,  "large", 1.10, False),
    ("sz002230", "科大讯飞", "人工智能",    21.6e8,  "mid",   1.30, False),
    ("sh600797", "浙大网新", "软件开发",    10.5e8,  "small", 1.50, True),
    ("sz000721", "西安饮食", "餐饮",        4.99e8,  "small", 1.20, True),
    ("sz000521", "长虹美菱", "家电",        7.8e8,   "small", 1.20, True),
]

# Fallback stats if the kline cache is missing: (prev_close, sigma_d, adv_shares)
FALLBACK = {
    "sh600519": (1514.02, 0.0133, 4.10e6), "sz000001": (11.85, 0.0106, 1.53e8),
    "sh600036": (42.11, 0.0100, 9.45e7), "sz300750": (206.16, 0.0302, 4.43e7),
    "sh688981": (119.72, 0.0345, 4.65e7), "sh688256": (1001.55, 0.0470, 1.14e7),
    "sz300059": (18.17, 0.0202, 1.68e8), "sz002594": (73.36, 0.0158, 2.85e7),
    "sz002230": (35.14, 0.0182, 2.25e7), "sh600797": (9.26, 0.0367, 2.00e7),
    "sz000721": (8.97, 0.0408, 9.47e6), "sz000521": (7.00, 0.0398, 2.28e7),
}

INDICES = [
    ("sh000001", "上证指数", 1.00),
    ("sz399001", "深证成指", 1.15),
    ("sz399006", "创业板指", 1.35),
    ("sh000688", "科创50", 1.55),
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

    @property
    def code(self) -> str:
        return self.symbol[2:]

    @property
    def adv_amount(self) -> float:
        return self.adv_shares * self.prev_close_c / 100.0

    def limits(self) -> tuple[int, int]:
        return price_limits(self.prev_close_c, self.board)


def _load_history(sym: str) -> list[dict]:
    p = DATA_DIR / "kline_cache" / f"{sym}_1d.json"
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
        out = []
        for r in rows:
            out.append({
                "date": r["time"], "open": float(r["open"]), "high": float(r["high"]),
                "low": float(r["low"]), "close": float(r["close"]),
                "volume": int(r.get("volume_lots", 0)) * 100, "amount": float(r.get("turnover", 0.0)),
            })
        return out
    except Exception:
        return []


def _calibrate(sym: str, hist: list[dict]) -> tuple[float, float, float]:
    if len(hist) >= 30:
        h = hist[-61:]
        rets = [math.log(h[i]["close"] / h[i - 1]["close"]) for i in range(1, len(h)) if h[i - 1]["close"] > 0]
        sigma = statistics.pstdev(rets) if len(rets) > 5 else 0.02
        vols = [x["volume"] for x in h[-40:] if x["volume"] > 0]
        adv = statistics.median(vols) if vols else 1e7
        return h[-1]["close"], min(0.06, max(0.008, sigma)), adv
    return FALLBACK.get(sym, (10.0, 0.02, 2e7))


def build_universe() -> list[StockSpec]:
    specs = []
    for sym, name, sector, fs, style, beta, hot in SEED:
        hist = _load_history(sym)
        pc, sigma, adv = _calibrate(sym, hist)
        ex, board = classify(sym, name)
        specs.append(StockSpec(sym, name, sector, ex, board, fs, style, beta, hot,
                               int(round(pc * 100)), sigma, adv, hist))
    return specs


def load_index_history(sym: str) -> list[dict]:
    return _load_history(sym)


def find(specs: list[StockSpec], sym: str) -> Optional[StockSpec]:
    for s in specs:
        if s.symbol == sym:
            return s
    return None
