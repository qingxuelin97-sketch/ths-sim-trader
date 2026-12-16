from __future__ import annotations

import math
import time
from typing import Optional

from backend.engine.backtest import _ema
from backend.models import (
    AlphaRankItem,
    AlphaRankRequest,
    AlphaRankResponse,
    KlineBar,
    MicrostructureAnalyticsResponse,
    QuantFactorsResponse,
    RrgPoint,
    RrgRequest,
    RrgResponse,
    RrgSymbolItem,
    StockMeta,
)

ALPHA_PRESET_WEIGHTS: dict[str, dict[str, float]] = {
    "BALANCED_ALPHA": {
        "momentum": 0.22,
        "trend": 0.18,
        "meanrev": 0.12,
        "low_vol": 0.18,
        "microflow": 0.20,
        "liquidity": 0.10,
    },
    "MOMENTUM_LEADER": {
        "momentum": 0.40,
        "trend": 0.25,
        "meanrev": 0.00,
        "low_vol": 0.05,
        "microflow": 0.20,
        "liquidity": 0.10,
    },
    "LOW_VOL_DEFENSIVE": {
        "momentum": 0.10,
        "trend": 0.15,
        "meanrev": 0.15,
        "low_vol": 0.40,
        "microflow": 0.05,
        "liquidity": 0.15,
    },
    "MICROSTRUCTURE_FLOW": {
        "momentum": 0.15,
        "trend": 0.10,
        "meanrev": 0.10,
        "low_vol": 0.10,
        "microflow": 0.45,
        "liquidity": 0.10,
    },
}


def _rolling_z(vals: list[float], window: int) -> list[float]:
    n = len(vals)
    w = max(5, int(window))
    out: list[float] = []
    for i in range(n):
        seg = vals[max(0, i - w + 1) : i + 1]
        m = sum(seg) / len(seg)
        var = sum((x - m) ** 2 for x in seg) / max(1, len(seg))
        sd = math.sqrt(var)
        z = (vals[i] - m) / sd if sd > 1e-9 else 0.0
        out.append(max(-3.5, min(3.5, z)))
    return out


def _quadrant(rs_ratio: float, rs_mom: float) -> tuple[str, str]:
    if rs_ratio >= 100.0 and rs_mom >= 100.0:
        return "LEADING", "领涨象限 (强趋势+强动能)"
    if rs_ratio >= 100.0 and rs_mom < 100.0:
        return "WEAKENING", "转弱象限 (强势减速防回调)"
    if rs_ratio < 100.0 and rs_mom >= 100.0:
        return "IMPROVING", "改善潜伏象限 (动能拐头回升)"
    return "LAGGING", "滞后象限 (弱势探底)"


def compute_rrg_rotation(
    metas: dict[str, StockMeta],
    bars_by_symbol: dict[str, list[KlineBar]],
    bench_bars: list[KlineBar],
    req: RrgRequest,
) -> RrgResponse:
    """
    Julius de Kempenaer Relative Rotation Graph (RRG) Engine:
    Computes JdK RS-Ratio & JdK RS-Momentum trajectories vs benchmark (default CSI 300 sh000300)
    to track clockwise sector/stock rotation across LEADING -> WEAKENING -> LAGGING -> IMPROVING.
    """
    bench_map = {b.time[:10]: b.close for b in bench_bars if b.close > 0}
    if len(bench_map) < 20:
        raise ValueError(f"基准指数 {req.benchmark} 历史 K 线样本不足（当前 {len(bench_map)} 日）")

    items: list[RrgSymbolItem] = []
    q_counts = {"LEADING": 0, "WEAKENING": 0, "LAGGING": 0, "IMPROVING": 0}
    max_aligned = 0

    for sym, bars in bars_by_symbol.items():
        s_map = {b.time[:10]: b.close for b in bars if b.close > 0}
        common_dates = sorted(set(s_map.keys()) & set(bench_map.keys()))[-req.lookback_days :]
        if len(common_dates) < 20:
            continue
        max_aligned = max(max_aligned, len(common_dates))

        rs_raw = [100.0 * (s_map[d] / bench_map[d]) for d in common_dates]
        rs_smooth = _ema(rs_raw, 8)
        win = min(20, max(8, len(rs_smooth) // 2))
        z_rs = _rolling_z(rs_smooth, win)
        rs_ratio_series = [round(100.0 + 2.0 * z, 3) for z in z_rs]

        # Rate of change of RS-Ratio -> smoothed -> standardized as JdK RS-Momentum
        roc_lag = min(6, max(2, len(rs_ratio_series) // 6))
        roc: list[float] = []
        for i in range(len(rs_ratio_series)):
            prev = rs_ratio_series[max(0, i - roc_lag)]
            roc.append(((rs_ratio_series[i] - prev) / max(1e-6, prev)) * 100.0)
        roc_smooth = _ema(roc, 5)
        z_mom = _rolling_z(roc_smooth, win)
        rs_mom_series = [round(100.0 + 2.0 * z, 3) for z in z_mom]

        tail_n = min(req.tail_length, len(common_dates))
        tail = [
            RrgPoint(
                date=common_dates[k],
                rs_ratio=round(rs_ratio_series[k], 2),
                rs_momentum=round(rs_mom_series[k], 2),
            )
            for k in range(len(common_dates) - tail_n, len(common_dates))
        ]

        cur_r = tail[-1].rs_ratio
        cur_m = tail[-1].rs_momentum
        q_code, q_cn = _quadrant(cur_r, cur_m)
        q_counts[q_code] += 1

        dist = round(math.hypot(cur_r - 100.0, cur_m - 100.0), 2)
        if len(tail) >= 2:
            dx = tail[-1].rs_ratio - tail[-2].rs_ratio
            dy = tail[-1].rs_momentum - tail[-2].rs_momentum
            heading = round((math.degrees(math.atan2(dy, dx)) + 360.0) % 360.0, 1)
        else:
            heading = 0.0

        lag20 = max(0, len(rs_raw) - 21)
        rel_ret_20 = round(((rs_raw[-1] / max(1e-6, rs_raw[lag20])) - 1.0) * 100.0, 2)
        meta = metas.get(sym)
        items.append(
            RrgSymbolItem(
                symbol=sym,
                name=meta.name if meta else sym,
                sector=meta.sector if meta else "",
                quadrant=q_code,  # type: ignore[arg-type]
                quadrant_cn=q_cn,
                rs_ratio=cur_r,
                rs_momentum=cur_m,
                distance_from_center=dist,
                heading_deg=heading,
                relative_return_20d_pct=rel_ret_20,
                tail=tail,
            )
        )

    if not items:
        raise ValueError("没有足够重叠交易日的标的可用于 RRG 相对轮动计算")

    # Sort by combined relative strength + momentum descending (strongest LEADING leaders first)
    items.sort(key=lambda x: (x.rs_ratio - 100.0) + (x.rs_momentum - 100.0), reverse=True)
    return RrgResponse(
        timestamp=time.time(),
        benchmark=req.benchmark,
        aligned_days=max_aligned,
        quadrant_counts=q_counts,
        items=items,
    )


def _cs_zscore(vals: dict[str, float]) -> dict[str, float]:
    if not vals:
        return {}
    xs = list(vals.values())
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / max(1, len(xs))
    sd = math.sqrt(var)
    if sd < 1e-9:
        return {k: 0.0 for k in vals}
    return {k: round(max(-3.0, min(3.0, (v - m) / sd)), 3) for k, v in vals.items()}


def compute_alpha_leaderboard(
    metas: dict[str, StockMeta],
    factors_map: dict[str, QuantFactorsResponse],
    ms_map: dict[str, MicrostructureAnalyticsResponse],
    req: AlphaRankRequest,
) -> AlphaRankResponse:
    """
    Cross-Sectional Multi-Factor Alpha Ranking Engine:
    Standardizes 6 institutional factor pillars (Momentum, Trend, Mean-Reversion, Low-Vol,
    Microstructure Flow, Liquidity) via cross-sectional Z-scores across the universe and emits
    ranked Alpha scores, ratings, and Top-K target rebalance weights.
    """
    syms = list(factors_map.keys())
    if len(syms) < 2:
        raise ValueError("多因子横截面排行至少需要 2 个标的")

    raw_w = dict(ALPHA_PRESET_WEIGHTS.get(req.preset, ALPHA_PRESET_WEIGHTS["BALANCED_ALPHA"]))
    for k, v in (req.factor_weights or {}).items():
        if k in raw_w:
            raw_w[k] = max(0.0, float(v))
    tot_w = sum(raw_w.values())
    if tot_w <= 1e-9:
        raw_w = dict(ALPHA_PRESET_WEIGHTS["BALANCED_ALPHA"])
        tot_w = sum(raw_w.values())
    weights = {k: round(v / tot_w, 4) for k, v in raw_w.items()}

    raw_mom: dict[str, float] = {}
    raw_trend: dict[str, float] = {}
    raw_mr: dict[str, float] = {}
    raw_lv: dict[str, float] = {}
    raw_micro: dict[str, float] = {}
    raw_liq: dict[str, float] = {}

    for s in syms:
        f = factors_map[s]
        ms = ms_map.get(s)
        raw_mom[s] = 0.60 * f.ret_20d_pct + 0.40 * f.ret_5d_pct
        align_bonus = 6.0 if f.ma_alignment == "BULLISH" else (-6.0 if f.ma_alignment == "BEARISH" else 0.0)
        raw_trend[s] = f.dist_ma20_pct + align_bonus
        # Reward non-overbought / oversold mean-reversion upside
        raw_mr[s] = (50.0 - f.rsi_14) - 8.0 * f.boll_zscore
        raw_lv[s] = -f.realized_vol_20d_ann_pct
        obi = ms.obi_l5 if ms else f.obi_l5
        skew = ms.microprice_skew_bps if ms else f.microprice_skew_bps
        vpin = ms.vpin_toxicity if ms else f.vpin_toxicity
        raw_micro[s] = obi * 100.0 + skew * 0.6 - vpin * 25.0
        band = ms.band_1pct_rmb if (ms and ms.band_1pct_rmb > 0) else 500_000.0
        raw_liq[s] = math.log1p(band / 100_000.0)

    z_mom = _cs_zscore(raw_mom)
    z_tr = _cs_zscore(raw_trend)
    z_mr = _cs_zscore(raw_mr)
    z_lv = _cs_zscore(raw_lv)
    z_mi = _cs_zscore(raw_micro)
    z_lq = _cs_zscore(raw_liq)

    scored: list[tuple[float, str, dict[str, float]]] = []
    for s in syms:
        pz = {
            "momentum": z_mom[s],
            "trend": z_tr[s],
            "meanrev": z_mr[s],
            "low_vol": z_lv[s],
            "microflow": z_mi[s],
            "liquidity": z_lq[s],
        }
        comp = round(sum(pz[k] * weights[k] for k in weights), 3)
        scored.append((comp, s, pz))

    scored.sort(key=lambda x: x[0], reverse=True)
    n = len(scored)
    rankings: list[AlphaRankItem] = []
    for idx, (comp, s, pz) in enumerate(scored, start=1):
        pct = round(((n - idx) / max(1, n - 1)) * 100.0, 1) if n > 1 else 100.0
        if pct >= 75.0 and comp > 0.25:
            rating = "STRONG_BUY"
        elif pct >= 50.0 and comp >= -0.05:
            rating = "OVERWEIGHT"
        elif pct >= 25.0:
            rating = "NEUTRAL"
        else:
            rating = "UNDERWEIGHT"
        meta = metas.get(s)
        f = factors_map[s]
        rankings.append(
            AlphaRankItem(
                rank=idx,
                symbol=s,
                name=meta.name if meta else s,
                sector=meta.sector if meta else "",
                last_price=f.last_price,
                change_pct=f.ret_1d_pct,
                composite_z=comp,
                percentile=pct,
                rating=rating,  # type: ignore[arg-type]
                pillar_zscores=pz,
            )
        )

    k_sel = min(req.top_k, len(rankings))
    top_k_w: dict[str, float] = {}
    if k_sel > 0:
        eq_w = round(1.0 / k_sel, 4)
        for i_k, r in enumerate(rankings[:k_sel]):
            top_k_w[r.symbol] = round(1.0 - eq_w * (k_sel - 1), 4) if i_k == k_sel - 1 else eq_w
    top_mean_z = sum(r.composite_z for r in rankings[:k_sel]) / max(1, k_sel) if k_sel > 0 else 0.0
    bot_mean_z = sum(r.composite_z for r in rankings[-k_sel:]) / max(1, k_sel) if k_sel > 0 else 0.0
    ls_spread = round(top_mean_z - bot_mean_z, 3)

    return AlphaRankResponse(
        timestamp=time.time(),
        preset=req.preset,
        weights_used=weights,
        universe_size=n,
        long_short_spread_z=ls_spread,
        rankings=rankings,
        top_k_rebalance_weights=top_k_w,
    )
