"""Daily-range and intraday-shape metrics shared by real_targets.py and calib_range.py.

A *day record* is a dict with prev close ``pc``, ``o h l c v`` and optionally ``slots``:
48 five-minute bars ``[o, h, l, c, v]`` (09:35 … 11:30, 13:05 … 15:00; the opening
auction volume belongs to the first slot, the closing auction to the last).
"""
from __future__ import annotations

import math
import statistics as st
from typing import Iterable, Optional

N_SLOTS = 48


def _q(xs: list[float], q: float) -> float:
    if not xs:
        return float("nan")
    ys = sorted(xs)
    k = min(len(ys) - 1, max(0, int(round(q * (len(ys) - 1)))))
    return ys[k]


def _corr(a: list[float], b: list[float]) -> float:
    if len(a) < 3:
        return float("nan")
    ma, mb = st.mean(a), st.mean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    if sa <= 0 or sb <= 0:
        return float("nan")
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def daily_metrics(days: list[dict], limit: float = 0.10) -> dict:
    """Metrics that only need daily OHLCV + previous close."""
    rng, gap, body, rets, vols = [], [], [], [], []
    lu = ld = 0
    for d in days:
        pc = d["pc"]
        if not pc or d["h"] <= 0:
            continue
        rng.append((d["h"] - d["l"]) / pc)
        gap.append(abs(d["o"] / pc - 1.0))
        if d["h"] > d["l"]:
            body.append(abs(d["c"] - d["o"]) / (d["h"] - d["l"]))
        rets.append(math.log(d["c"] / pc))
        vols.append(d.get("v", 0.0))
        if d["c"] >= round(pc * (1 + limit) - 0.005, 2):
            lu += 1
        if d["c"] <= round(pc * (1 - limit) + 0.005, 2):
            ld += 1
    n = len(rng)
    if n == 0:
        return {"n": 0}
    sd = st.pstdev(rets) if n > 1 else float("nan")
    return {
        "n": n,
        "sigma": sd,
        "range_mean": st.mean(rng), "range_median": st.median(rng), "range_p90": _q(rng, 0.9),
        "range_over_sigma": st.mean(rng) / sd if sd and sd > 0 else float("nan"),
        "gap_abs_mean": st.mean(gap), "body_over_range": st.mean(body) if body else float("nan"),
        "range_acf1": _corr(rng[:-1], rng[1:]),
        "range_volume_corr": _corr(rng, vols),
        "limit_up_close_pct": lu / n * 100, "limit_dn_close_pct": ld / n * 100,
    }


def intraday_metrics(days: Iterable[dict]) -> dict:
    """Pooled intraday-shape metrics from days that carry 48 five-minute slots."""
    vs = [[] for _ in range(N_SLOTS)]
    rs = [[] for _ in range(N_SLOTS)]
    f30, hi30, lo30, hiL, loL = [], [], [], [], []
    n = 0
    for d in days:
        s = d.get("slots")
        if not s or len(s) != N_SLOTS:
            continue
        H = max(x[1] for x in s)
        L = min(x[2] for x in s)
        V = sum(x[4] for x in s)
        O = s[0][0]
        if V <= 0 or H <= L or O <= 0:
            continue
        n += 1
        rng = (H - L) / O
        prev = O
        for k, x in enumerate(s):
            vs[k].append(x[4] / V)
            rs[k].append(abs(math.log(x[3] / prev)) / rng if prev > 0 else 0.0)
            prev = x[3]
        hi_k = max(range(N_SLOTS), key=lambda k: s[k][1])
        lo_k = min(range(N_SLOTS), key=lambda k: s[k][2])
        hi30.append(hi_k < 6)
        lo30.append(lo_k < 6)
        hiL.append(hi_k >= 42)
        loL.append(lo_k >= 42)
        f30.append((max(x[1] for x in s[:6]) - min(x[2] for x in s[:6])) / (H - L))
    if n == 0:
        return {"n_days": 0}
    return {
        "n_days": n,
        "vol_share": [round(st.mean(v) * 100, 3) for v in vs],
        "absr_over_range": [round(st.mean(r), 4) for r in rs],
        "first5_vol_pct": round(st.mean(vs[0]) * 100, 2),
        "last10_vol_pct": round((st.mean(vs[46]) + st.mean(vs[47])) * 100, 2),
        "first30_range_share": round(st.mean(f30), 3),
        "high_in_first30_pct": round(sum(hi30) / n * 100, 1),
        "low_in_first30_pct": round(sum(lo30) / n * 100, 1),
        "high_in_last30_pct": round(sum(hiL) / n * 100, 1),
        "low_in_last30_pct": round(sum(loL) / n * 100, 1),
    }


def slots_from_minutes(bars: list[Optional[dict]]) -> Optional[list[list[float]]]:
    """Sim minute bars (241 points: 0 = 09:30 auction print, 1..120 morning, 121..240 afternoon) → 48 slots."""
    out = []
    for half in (0, 1):
        for k in range(24):
            lo_i = 1 + 120 * half + 5 * k
            idx = list(range(lo_i, lo_i + 5))
            if half == 0 and k == 0:
                idx = [0] + idx
            seg = [bars[i] for i in idx if bars[i] is not None]
            if not seg:
                if not out:
                    return None
                c = out[-1][3]
                out.append([c, c, c, c, 0.0])
                continue
            o = seg[0]["o"]
            out.append([o, max(b["h"] for b in seg), min(b["l"] for b in seg), seg[-1]["c"], float(sum(b["v"] for b in seg))])
    return out
