from __future__ import annotations

import time
from typing import Optional

from backend.models import (
    ChipBinItem,
    ChipProfileResponse,
    KlineBar,
    StockMeta,
)


def compute_chip_distribution(
    meta: StockMeta,
    bars: list[KlineBar],
    current_price: float,
    num_bins: int = 40,
) -> ChipProfileResponse:
    """
    Authentic Chinese A-Share Turnover-Decay Chip Distribution (移动筹码分布 / Volume-at-Price):
    - Distributes each trading day's volume across [low, high] using a triangular profile peaked at daily VWAP.
    - Decays historical chip bins by each subsequent day's real turnover fraction so high-turnover
      breakouts realistically flush old trapped overhead supply.
    - Computes Profit Ratio (获利盘%), Avg Cost, Main Peak, 70%/90% Chip Concentration, Support & Resistance Peaks.
    """
    valid = [b for b in bars if b.close > 0 and b.high >= b.low and b.low > 0][-120:]
    lp = current_price if current_price > 0 else (valid[-1].close if valid else meta.prev_close)

    if not valid:
        return ChipProfileResponse(
            symbol=meta.symbol,
            name=meta.name,
            timestamp=time.time(),
            last_price=round(lp, 2),
            bars_used=0,
            profit_ratio_pct=50.0,
            trapped_ratio_pct=50.0,
            avg_cost=round(lp, 2),
            peak_cost=round(lp, 2),
            cost_low_90=round(lp * 0.95, 2),
            cost_high_90=round(lp * 1.05, 2),
            concentration_90_pct=5.0,
            cost_low_70=round(lp * 0.97, 2),
            cost_high_70=round(lp * 1.03, 2),
            concentration_70_pct=3.0,
            support_level=round(lp * 0.97, 2),
            resistance_level=round(lp * 1.03, 2),
            chip_regime="样本不足",
            bins=[],
        )

    min_p = min(min(b.low for b in valid), lp) * 0.995
    max_p = max(max(b.high for b in valid), lp) * 1.005
    if max_p - min_p < 0.02:
        min_p = max(0.01, lp * 0.95)
        max_p = lp * 1.05

    nb = max(20, min(80, int(num_bins)))
    step = (max_p - min_p) / nb
    bin_centers = [min_p + (i + 0.5) * step for i in range(nb)]
    weights = [0.0] * nb

    # Estimate float shares from meta.float_cap_yi for authentic turnover decay
    float_shares_est = 0.0
    if meta.float_cap_yi > 0 and lp > 0:
        float_shares_est = (meta.float_cap_yi * 1e8) / lp
    avg_vol_lots = sum(max(1, b.volume_lots) for b in valid) / len(valid)

    for b in valid:
        vol_sh = max(100.0, float(b.volume_lots) * 100.0)
        if float_shares_est > 0:
            turn_frac = vol_sh / float_shares_est
        else:
            # Fallback relative turnover centered around 2.5%/day scaled by daily volume ratio
            turn_frac = 0.025 * (max(1.0, float(b.volume_lots)) / max(1.0, avg_vol_lots))
        decay = max(0.008, min(0.32, turn_frac))

        # Decay existing chips before adding today's traded chips
        keep = 1.0 - decay
        for i in range(nb):
            weights[i] *= keep

        # Triangular distribution across [b.low, b.high] peaked at daily VWAP
        vwap = (b.open + b.high + b.low + 2.0 * b.close) / 5.0
        lo, hi = b.low, b.high
        day_w = [0.0] * nb
        if hi - lo < step * 0.6:
            idx = max(0, min(nb - 1, int((vwap - min_p) / step)))
            day_w[idx] = 1.0
        else:
            for i, c in enumerate(bin_centers):
                if c < lo or c > hi:
                    continue
                if c <= vwap:
                    tri = (c - lo) / max(1e-6, vwap - lo)
                else:
                    tri = (hi - c) / max(1e-6, hi - vwap)
                day_w[i] = max(0.05, tri)
        s_day = sum(day_w)
        if s_day <= 0:
            idx = max(0, min(nb - 1, int((b.close - min_p) / step)))
            weights[idx] += decay
        else:
            scale = decay / s_day
            for i in range(nb):
                if day_w[i] > 0:
                    weights[i] += day_w[i] * scale

    tot_w = sum(weights)
    if tot_w <= 1e-12:
        tot_w = 1.0
    norm_pcts = [(w / tot_w) * 100.0 for w in weights]

    profit_pct = round(sum(pct for c, pct in zip(bin_centers, norm_pcts) if c <= lp + 1e-6), 2)
    profit_pct = max(0.0, min(100.0, profit_pct))
    trapped_pct = round(100.0 - profit_pct, 2)
    avg_cost = round(sum(c * pct for c, pct in zip(bin_centers, norm_pcts)) / 100.0, 2)

    peak_idx = max(range(nb), key=lambda i: norm_pcts[i])
    peak_cost = round(bin_centers[peak_idx], 2)

    def _quantile_price(q_pct: float) -> float:
        acc = 0.0
        for c, pct in zip(bin_centers, norm_pcts):
            acc += pct
            if acc >= q_pct:
                return round(c, 2)
        return round(bin_centers[-1], 2)

    low_90 = _quantile_price(5.0)
    high_90 = _quantile_price(95.0)
    conc_90 = round(((high_90 - low_90) / max(0.01, high_90 + low_90)) * 100.0, 2)

    low_70 = _quantile_price(15.0)
    high_70 = _quantile_price(85.0)
    conc_70 = round(((high_70 - low_70) / max(0.01, high_70 + low_70)) * 100.0, 2)

    # Strongest dense chip peak below price (Support) & above price (Resistance)
    below = [(norm_pcts[i], bin_centers[i]) for i in range(nb) if bin_centers[i] < lp - step * 0.25 and norm_pcts[i] > 0.5]
    above = [(norm_pcts[i], bin_centers[i]) for i in range(nb) if bin_centers[i] > lp + step * 0.25 and norm_pcts[i] > 0.5]
    support_lvl = round(max(below, key=lambda x: x[0])[1], 2) if below else round(low_70, 2)
    resist_lvl = round(max(above, key=lambda x: x[0])[1], 2) if above else round(high_90, 2)

    if conc_90 <= 10.0 and profit_pct >= 70.0:
        regime = "单峰密集获利突破（筹码高度锁定）"
    elif conc_90 <= 12.0:
        regime = "筹码单峰密集蓄势（变盘窗口）"
    elif profit_pct >= 85.0:
        regime = "高位普遍获利（谨防获利盘兑现）"
    elif trapped_pct >= 75.0:
        regime = "上方套牢盘沉重（反弹遇压区）"
    else:
        regime = "筹码多峰分散换手（震荡消化）"

    bins = [
        ChipBinItem(
            price=round(bin_centers[i], 2),
            pct=round(norm_pcts[i], 2),
            is_profit=(bin_centers[i] <= lp + 1e-6),
        )
        for i in range(nb)
        if norm_pcts[i] >= 0.05
    ]

    return ChipProfileResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        last_price=round(lp, 2),
        bars_used=len(valid),
        profit_ratio_pct=profit_pct,
        trapped_ratio_pct=trapped_pct,
        avg_cost=avg_cost,
        peak_cost=peak_cost,
        cost_low_90=low_90,
        cost_high_90=high_90,
        concentration_90_pct=conc_90,
        cost_low_70=low_70,
        cost_high_70=high_70,
        concentration_70_pct=conc_70,
        support_level=support_lvl,
        resistance_level=resist_lvl,
        chip_regime=regime,
        bins=bins,
    )
