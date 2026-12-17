"""筹码分布（成本分布）—— 行情软件同类的换手衰减算法。

只用日K的开高低收、成交量、成交额和流通股本来估算，不读取任何账户的真实持仓，
所以界面上看到的筹码和真实行情软件一样，是「估算」而不是上帝视角：

* 每个交易日，旧筹码按当日换手率 tr 衰减：W ← W·(1 − tr)
* 当日成交量按三角分布摊到 [最低价, 最高价]，峰值在当日成交均价：W ← W + tr·D
* 历史起点之前的筹码未知，用最早 20 个交易日的价格区间均匀铺开（权重为剩余未换手部分）。

同一个函数也用于开局时给持有人分配持仓成本（holders.py），
这样开局的套牢盘、获利盘结构来自这只股票真实的历史成交。
"""
from __future__ import annotations

import bisect
from typing import Optional, Sequence


import re


def _parse_div_map(dividends: Optional[Sequence[dict]]) -> dict[str, float]:
    """Extract ex-date -> cash dividend per share (RMB) from F10 dividend plans like '10派30.88元'."""
    out: dict[str, float] = {}
    if not dividends:
        return out
    pat = re.compile(r"(\d+(?:\.\d+)?)股?派(\d+(?:\.\d+)?)")
    for d in dividends:
        dt = d.get("date")
        plan = d.get("plan") or ""
        if not dt or "派" not in plan:
            continue
        m = pat.search(plan)
        if m:
            base = float(m.group(1))
            amt = float(m.group(2))
            if base > 0 and amt > 0:
                out[dt[:10]] = out.get(dt[:10], 0.0) + amt / base
    return out


def forward_adjust(bars: Sequence[dict], board: str, dividends: Optional[Sequence[dict]] = None) -> list[dict]:
    """前复权：检测超出涨跌幅限制的隔夜跳空（送转/大额除权）以及常规现金分红除息，把之前的价格按比例调整。"""
    if not bars:
        return []
    lim = {"STAR": 0.2, "CHINEXT": 0.2, "BSE": 0.3, "US": 0.5}.get(board, 0.1)
    div_map = _parse_div_map(dividends)
    adj = [dict(b) for b in bars]
    f = 1.0                      # cumulative factor applied to bars before the current one
    res: list[dict] = [dict(adj[-1])]
    for i in range(len(adj) - 1, 0, -1):
        prev, cur = adj[i - 1], adj[i]
        pc = prev["close"] * f
        # 1) 低开幅度超过跌停 2 个百分点以上：送转或大比例除权
        if pc > 0 and cur["open"] > 0 and cur["open"] / pc - 1.0 < -(lim + 0.02):
            f *= cur["open"] / pc
        # 2) 常规现金分红除息日（当跳空本身未超过跌停检测阈值时按分红比例调整）
        elif pc > 0 and cur.get("date") in div_map:
            div_ps = div_map[cur["date"]]
            if 0 < div_ps < pc * 0.5:
                f *= (pc - div_ps) / pc
        b = dict(prev)
        for k in ("open", "high", "low", "close"):
            b[k] = prev[k] * f
        if f != 1.0 and b.get("volume"):
            b["volume"] = int(prev["volume"] / f)
        res.append(b)
    res.reverse()
    return res


class ChipDist:
    """Price-binned cost distribution."""

    def __init__(self, lo: float, hi: float, n: int = 160) -> None:
        self.lo = lo
        self.hi = max(hi, lo * 1.0001 + 1e-6)
        self.n = n
        self.step = (self.hi - self.lo) / n
        self.w = [0.0] * n

    def centre(self, k: int) -> float:
        return self.lo + (k + 0.5) * self.step

    def _tri(self, low: float, high: float, mode: float) -> list[tuple[int, float]]:
        k0 = max(0, min(self.n - 1, int((low - self.lo) / self.step)))
        k1 = max(0, min(self.n - 1, int((high - self.lo) / self.step)))
        if k1 <= k0 or high - low <= 1e-9:
            return [(k0, 1.0)]
        mode = min(high, max(low, mode))
        out = []
        tot = 0.0
        for k in range(k0, k1 + 1):
            x = self.centre(k)
            if x <= mode:
                v = (x - low) / max(1e-12, mode - low) if mode > low else 1.0
            else:
                v = (high - x) / max(1e-12, high - mode) if high > mode else 1.0
            v = max(0.02, v)
            out.append((k, v))
            tot += v
        return [(k, v / tot) for k, v in out]

    def add_day(self, low: float, high: float, avg: float, tr: float) -> None:
        tr = max(0.0, min(1.0, tr))
        if tr <= 0:
            return
        keep = 1.0 - tr
        w = self.w
        for k in range(self.n):
            w[k] *= keep
        for k, v in self._tri(low, high, avg):
            w[k] += tr * v

    def total(self) -> float:
        return sum(self.w)

    def quantile(self, q: float) -> float:
        tot = self.total()
        if tot <= 0:
            return self.lo
        acc = 0.0
        for k, v in enumerate(self.w):
            acc += v
            if acc >= q * tot:
                return self.centre(k)
        return self.centre(self.n - 1)

    def summary(self, price: float, out_bins: int = 80) -> dict:
        tot = self.total() or 1.0
        prof = sum(v for k, v in enumerate(self.w) if self.centre(k) <= price) / tot
        avg = sum(v * self.centre(k) for k, v in enumerate(self.w)) / tot
        p05, p95 = self.quantile(0.05), self.quantile(0.95)
        p15, p85 = self.quantile(0.15), self.quantile(0.85)
        g = max(1, self.n // out_bins)
        bins = []
        for k0 in range(0, self.n, g):
            v = sum(self.w[k0:k0 + g]) / tot
            bins.append({"price": round(self.lo + (k0 + g / 2) * self.step, 3), "pct": round(v * 100, 3)})
        return {
            "profit_ratio": round(prof * 100, 2), "avg_cost": round(avg, 3),
            "cost_90": [round(p05, 3), round(p95, 3)],
            "conc_90": round((p95 - p05) / max(1e-9, p95 + p05) * 100, 2),
            "cost_70": [round(p15, 3), round(p85, 3)],
            "conc_70": round((p85 - p15) / max(1e-9, p85 + p15) * 100, 2),
            "bins": bins,
        }


def build(bars: Sequence[dict], float_shares: float, board: str, n_bins: int = 160,
          last_n: Optional[int] = None, dividends: Optional[Sequence[dict]] = None) -> ChipDist:
    """Run the turnover-decay algorithm over daily bars (oldest → newest)."""
    adj = forward_adjust(bars, board, dividends=dividends)
    if last_n:
        adj = adj[-last_n:]
    adj = [b for b in adj if b.get("high") and b.get("low")]
    if not adj:
        return ChipDist(1.0, 2.0, n_bins)
    lo = min(b["low"] for b in adj) * 0.98
    hi = max(b["high"] for b in adj) * 1.02
    d = ChipDist(lo, hi, n_bins)
    # unknown chips from before the window: spread over the first 20 days' range
    head = adj[:20]
    h_lo = min(b["low"] for b in head)
    h_hi = max(b["high"] for b in head)
    for k, v in d._tri(h_lo, h_hi, (h_lo + h_hi) / 2):
        d.w[k] += v
    for b in adj:
        vol = b.get("volume", 0) or 0
        if vol <= 0:
            continue
        avg = (b.get("amount") or 0.0) / vol if b.get("amount") else (b["high"] + b["low"] + b["close"]) / 3
        if not (b["low"] * 0.98 <= avg <= b["high"] * 1.02):
            avg = (b["high"] + b["low"] + b["close"]) / 3
        d.add_day(b["low"], b["high"], avg, vol / max(1.0, float_shares))
    return d


def sample_costs(d: ChipDist, rng, n: int) -> list[float]:
    """Draw n holding costs from a chip distribution (inverse-CDF on bins, jitter inside the bin)."""
    tot = d.total()
    if tot <= 0 or n <= 0:
        return [d.centre(d.n // 2)] * max(0, n)
    cdf = []
    acc = 0.0
    for v in d.w:
        acc += v / tot
        cdf.append(acc)
    out = []
    for _ in range(n):
        k = min(d.n - 1, bisect.bisect_left(cdf, rng.random()))
        out.append(d.centre(k) + (rng.random() - 0.5) * d.step)
    return out

