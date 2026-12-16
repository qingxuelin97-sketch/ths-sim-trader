from __future__ import annotations

import math
import time
from typing import Optional

from backend.models import (
    ChartPatternHit,
    ChartPatternsResponse,
    IntradayPoint,
    KeyLevelsResponse,
    KeyPriceLevel,
    KlineBar,
    MarketRegimeResponse,
    OrbScannerItem,
    OrderBookSnapshot,
    StockMeta,
)


def _compute_hurst_rs(closes: list[float]) -> float:
    """Estimate Hurst Exponent H via multi-scale Rescaled Range (R/S) log-log regression."""
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0 and closes[i] > 0]
    n = len(rets)
    if n < 20:
        return 0.50

    lags = [k for k in (6, 10, 14, 20, 28, 40) if k * 2 <= n]
    if len(lags) < 2:
        lags = [max(5, n // 4), max(8, n // 2)]

    xs: list[float] = []
    ys: list[float] = []
    for lag in lags:
        chunks = n // lag
        rs_vals: list[float] = []
        for c in range(chunks):
            seg = rets[c * lag : (c + 1) * lag]
            mu = sum(seg) / lag
            dev = [x - mu for x in seg]
            var = sum(d * d for d in dev) / max(1, lag - 1)
            std = math.sqrt(var)
            if std <= 1e-12:
                continue
            cum = 0.0
            c_min = 0.0
            c_max = 0.0
            for d in dev:
                cum += d
                if cum < c_min:
                    c_min = cum
                if cum > c_max:
                    c_max = cum
            r_span = c_max - c_min
            if r_span > 0:
                rs_vals.append(r_span / std)
        if rs_vals:
            xs.append(math.log(float(lag)))
            ys.append(math.log(sum(rs_vals) / len(rs_vals)))

    if len(xs) < 2:
        return 0.50
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 1e-12:
        return 0.50
    h = num / den
    return round(max(0.15, min(0.88, h)), 3)


def _compute_wilder_adx(bars: list[KlineBar], period: int = 14) -> tuple[float, float, float]:
    """Compute Wilder's ADX(14), +DI(14), -DI(14)."""
    n = len(bars)
    if n < period + 2:
        return 15.0, 20.0, 20.0

    trs: list[float] = []
    plus_dm: list[float] = []
    minus_dm: list[float] = []
    for i in range(1, n):
        hi, lo, pc = bars[i].high, bars[i].low, bars[i - 1].close
        tr = max(hi - lo, abs(hi - pc), abs(lo - pc))
        up = hi - bars[i - 1].high
        dn = bars[i - 1].low - lo
        pdm = up if (up > dn and up > 0) else 0.0
        mdm = dn if (dn > up and dn > 0) else 0.0
        trs.append(tr)
        plus_dm.append(pdm)
        minus_dm.append(mdm)

    sm_tr = sum(trs[:period])
    sm_p = sum(plus_dm[:period])
    sm_m = sum(minus_dm[:period])

    dx_list: list[float] = []
    last_pdi = 20.0
    last_mdi = 20.0
    for i in range(period, len(trs)):
        sm_tr = sm_tr - (sm_tr / period) + trs[i]
        sm_p = sm_p - (sm_p / period) + plus_dm[i]
        sm_m = sm_m - (sm_m / period) + minus_dm[i]
        if sm_tr <= 1e-9:
            continue
        pdi = 100.0 * (sm_p / sm_tr)
        mdi = 100.0 * (sm_m / sm_tr)
        last_pdi, last_mdi = pdi, mdi
        denom = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / denom if denom > 1e-9 else 0.0
        dx_list.append(dx)

    if not dx_list:
        return 15.0, round(last_pdi, 2), round(last_mdi, 2)
    adx = sum(dx_list[:period]) / min(period, len(dx_list))
    for dx in dx_list[period:]:
        adx = ((adx * (period - 1)) + dx) / period
    return round(adx, 2), round(last_pdi, 2), round(last_mdi, 2)


def compute_market_regime(meta: StockMeta, bars: list[KlineBar]) -> MarketRegimeResponse:
    """Quantitative Market Regime Classifier (Hurst Exponent + Wilder ADX/+DI/-DI + Kaufman ER + Vol Squeeze/Expansion)."""
    valid = [b for b in bars if b.close > 0]
    closes = [b.close for b in valid]
    n = len(closes)

    hurst = _compute_hurst_rs(closes[-80:])
    adx, pdi, mdi = _compute_wilder_adx(valid[-80:], period=14)

    # Kaufman Efficiency Ratio (20-bar)
    er_win = min(20, max(2, n - 1))
    if n >= er_win + 1:
        net_chg = abs(closes[-1] - closes[-1 - er_win])
        path_len = sum(abs(closes[i] - closes[i - 1]) for i in range(n - er_win, n))
        er = round(min(1.0, net_chg / path_len), 3) if path_len > 1e-9 else 0.0
    else:
        er = 0.25

    # Realized 5D vs 20D Annualized Volatility
    log_rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, n) if closes[i - 1] > 0]

    def _ann_vol(arr: list[float]) -> float:
        if len(arr) < 2:
            return 22.0
        mu = sum(arr) / len(arr)
        var = sum((x - mu) ** 2 for x in arr) / max(1, len(arr) - 1)
        return round(math.sqrt(var) * math.sqrt(242.0) * 100.0, 2)

    vol5 = _ann_vol(log_rets[-5:])
    vol20 = _ann_vol(log_rets[-20:])
    vratio = round(vol5 / max(1.0, vol20), 2)

    if vratio < 0.68:
        vreg = "VOL_SQUEEZE"
    elif vratio > 1.42:
        vreg = "VOL_EXPANSION"
    else:
        vreg = "NORMAL_VOL"

    # Classify Regime
    if adx >= 25.0 and er >= 0.34 and pdi > mdi:
        reg = "STRONG_UPTREND"
        reg_cn = "强多头单边趋势"
        rec = "趋势跟踪 / 突破追击 (VOLUME_BREAKOUT / MA_CROSS / 游资接力)"
    elif adx >= 25.0 and er >= 0.34 and mdi > pdi:
        reg = "STRONG_DOWNTREND"
        reg_cn = "强空头单边下行"
        rec = "空仓防守 / 融券对冲，严禁盲目抄底接飞刀"
    elif vreg == "VOL_SQUEEZE" and adx < 24.0:
        reg = "VOL_SQUEEZE_BREAKOUT_WATCH"
        reg_cn = "极度缩波蓄势 (变盘临界)"
        rec = "静待放量方向选择，预设突破条件单或 OCO 双向埋伏"
    elif hurst < 0.46 or (adx < 18.0 and er < 0.25):
        reg = "MEAN_REVERTING_RANGE"
        reg_cn = "箱体均值回归震荡"
        rec = "量化网格 / 高抛低吸 (GRID / BOLL_MEANREV / RSI_MEANREV)"
    elif vreg == "VOL_EXPANSION" and adx < 22.0:
        reg = "HIGH_VOL_CHOP"
        reg_cn = "高波宽幅洗盘分歧"
        rec = "缩减单笔仓位并用冰山单/VWAP 分批执行，防范假突破双杀"
    else:
        reg = "MILD_TREND"
        reg_cn = "温和结构性趋势"
        rec = "回踩均线低吸配合移动追踪止盈 (TRAILING_STOP)"

    summary = (
        f"{meta.name}({meta.symbol}) 当前处于【{reg_cn}】：Hurst={hurst:.2f}"
        f"({'趋势持续' if hurst > 0.55 else ('均值回归' if hurst < 0.45 else '随机游走')})，"
        f"ADX={adx:.1f} (+DI={pdi:.1f}/-DI={mdi:.1f})，Kaufman效率比={er:.2f}，"
        f"5日/20日波动率比={vratio:.2f} ({vreg})。建议策略：{rec}。"
    )

    return MarketRegimeResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        bars_used=n,
        hurst_exponent=hurst,
        adx_14=adx,
        plus_di_14=pdi,
        minus_di_14=mdi,
        efficiency_ratio_20=er,
        realized_vol_5d_ann_pct=vol5,
        realized_vol_20d_ann_pct=vol20,
        vol_ratio_5_20=vratio,
        vol_regime=vreg,  # type: ignore[arg-type]
        regime=reg,  # type: ignore[arg-type]
        regime_cn=reg_cn,
        recommended_strategy=rec,
        summary=summary,
    )


def detect_chart_patterns(meta: StockMeta, bars: list[KlineBar]) -> ChartPatternsResponse:
    """Detect classic A-share candlestick, volume-price divergence & structural chart patterns."""
    valid = [b for b in bars if b.close > 0]
    n = len(valid)
    hits: list[ChartPatternHit] = []
    if n < 5:
        return ChartPatternsResponse(
            symbol=meta.symbol,
            name=meta.name,
            timestamp=time.time(),
            bars_scanned=n,
            bullish_count=0,
            bearish_count=0,
            net_bias="NEUTRAL",
            patterns=[],
            summary="K 线样本不足，暂无法识别技术形态。",
        )

    vols = [max(1, b.volume_lots) for b in valid]
    avg_vol20 = sum(vols[-21:-1]) / max(1, len(vols[-21:-1])) if n >= 2 else float(vols[-1])

    # Scan last 5 bars for candlestick & volume patterns (most recent first)
    scan_start = max(2, n - 5)
    for i in range(n - 1, scan_start - 1, -1):
        b = valid[i]
        p1 = valid[i - 1]
        p2 = valid[i - 2]
        body = abs(b.close - b.open)
        span = max(0.01, b.high - b.low)
        upper_sh = b.high - max(b.open, b.close)
        lower_sh = min(b.open, b.close) - b.low
        vol_ratio = b.volume_lots / max(1.0, avg_vol20)

        # 1. Bullish Engulfing (阳包阴看涨吞没)
        if p1.close < p1.open and b.close > b.open and b.open <= p1.close * 1.003 and b.close >= p1.open * 0.998 and body > abs(p1.close - p1.open) * 1.05:
            hits.append(
                ChartPatternHit(
                    pattern_code="BULLISH_ENGULFING",
                    pattern_cn="阳包阴反包吞没",
                    date=b.time,
                    direction="BULLISH",
                    confidence=round(min(95.0, 68.0 + min(20.0, vol_ratio * 10.0)), 1),
                    price_level=b.close,
                    rationale=f"实体阳线完全反包前一日阴线，量比 {vol_ratio:.2f}x，多头反攻意愿强。",
                )
            )

        # 2. Bearish Engulfing (阴包阳看跌吞没)
        if p1.close > p1.open and b.close < b.open and b.open >= p1.close * 0.997 and b.close <= p1.open * 1.002 and body > abs(p1.close - p1.open) * 1.05:
            hits.append(
                ChartPatternHit(
                    pattern_code="BEARISH_ENGULFING",
                    pattern_cn="阴包阳断头吞没",
                    date=b.time,
                    direction="BEARISH",
                    confidence=round(min(95.0, 68.0 + min(20.0, vol_ratio * 10.0)), 1),
                    price_level=b.close,
                    rationale=f"大阴线完全吞没前一日阳线，量比 {vol_ratio:.2f}x，短线空头反噬明显。",
                )
            )

        # 3. Hammer / Golden Pin Bottom (长下影金针探底)
        if lower_sh >= max(body * 2.1, span * 0.58) and upper_sh <= span * 0.20:
            hits.append(
                ChartPatternHit(
                    pattern_code="HAMMER_BOTTOM",
                    pattern_cn="金针探底 (长下影承接)",
                    date=b.time,
                    direction="BULLISH",
                    confidence=round(min(90.0, 62.0 + (lower_sh / span) * 28.0), 1),
                    price_level=b.low,
                    rationale=f"下影线占全天振幅 {(lower_sh / span) * 100:.0f}%，低位 ¥{b.low:.2f} 承接资金强劲。",
                )
            )

        # 4. Shooting Star / Lightning Rod Top (高位长上影避雷针)
        if upper_sh >= max(body * 2.1, span * 0.58) and lower_sh <= span * 0.20:
            hits.append(
                ChartPatternHit(
                    pattern_code="SHOOTING_STAR",
                    pattern_cn="避雷针冲高回落 (长上影)",
                    date=b.time,
                    direction="BEARISH",
                    confidence=round(min(92.0, 64.0 + (upper_sh / span) * 28.0), 1),
                    price_level=b.high,
                    rationale=f"上影线占振幅 {(upper_sh / span) * 100:.0f}%，¥{b.high:.2f} 附近套牢与获利抛压沉重。",
                )
            )

        # 5. Morning Star / Evening Star (3-bar reversal)
        p2_body = abs(p2.close - p2.open)
        p1_body = abs(p1.close - p1.open)
        if (
            p2.close < p2.open
            and p2_body / max(0.01, p2.open) >= 0.02
            and p1_body <= p2_body * 0.45
            and b.close > b.open
            and b.close >= (p2.open + p2.close) / 2.0
        ):
            hits.append(
                ChartPatternHit(
                    pattern_code="MORNING_STAR",
                    pattern_cn="启明星三连反转",
                    date=b.time,
                    direction="BULLISH",
                    confidence=82.0,
                    price_level=b.close,
                    rationale="大阴探底 → 十字星缩量止跌 → 放量阳线收复失地，经典底部反转组合。",
                )
            )
        elif (
            p2.close > p2.open
            and p2_body / max(0.01, p2.open) >= 0.02
            and p1_body <= p2_body * 0.45
            and b.close < b.open
            and b.close <= (p2.open + p2.close) / 2.0
        ):
            hits.append(
                ChartPatternHit(
                    pattern_code="EVENING_STAR",
                    pattern_cn="黄昏星见顶组合",
                    date=b.time,
                    direction="BEARISH",
                    confidence=82.0,
                    price_level=b.close,
                    rationale="长阳加速 → 高位星线滞涨 → 阴线反杀跌破阳线中位，谨防阶段见顶。",
                )
            )

        # 6. Volume Climax Stall (天量滞涨)
        if vol_ratio >= 2.2 and (body / max(0.01, b.open)) <= 0.014 and (b.close / max(0.01, p1.close) - 1.0) < 0.025:
            hits.append(
                ChartPatternHit(
                    pattern_code="VOLUME_CLIMAX_STALL",
                    pattern_cn="天量滞涨警示",
                    date=b.time,
                    direction="BEARISH",
                    confidence=round(min(92.0, 65.0 + min(25.0, (vol_ratio - 2.0) * 12.0)), 1),
                    price_level=b.high,
                    rationale=f"成交量暴增至 20日均量的 {vol_ratio:.2f}x 但实体涨幅极窄，疑似主力高位对倒派发。",
                )
            )

    # 7. Structural 20-day Breakout / Breakdown / Shrink Pullback on latest bar
    last = valid[-1]
    if n >= 21:
        hi20 = max(b.high for b in valid[-21:-1])
        lo20 = min(b.low for b in valid[-21:-1])
        vr_last = last.volume_lots / max(1.0, avg_vol20)
        if last.close > hi20 and vr_last >= 1.25:
            hits.append(
                ChartPatternHit(
                    pattern_code="BREAKOUT_20D_HIGH",
                    pattern_cn="放量突破 20 日箱体新高",
                    date=last.time,
                    direction="BULLISH",
                    confidence=round(min(95.0, 72.0 + min(20.0, (vr_last - 1.0) * 14.0)), 1),
                    price_level=hi20,
                    rationale=f"收盘 ¥{last.close:.2f} 放量 ({vr_last:.2f}x) 站上近 20 日高点 ¥{hi20:.2f}，打开上行空间。",
                )
            )
        elif last.close < lo20 and vr_last >= 1.15:
            hits.append(
                ChartPatternHit(
                    pattern_code="BREAKDOWN_20D_LOW",
                    pattern_cn="放量跌破 20 日支撑新低",
                    date=last.time,
                    direction="BEARISH",
                    confidence=round(min(94.0, 72.0 + min(20.0, (vr_last - 1.0) * 14.0)), 1),
                    price_level=lo20,
                    rationale=f"收盘 ¥{last.close:.2f} 放量 ({vr_last:.2f}x) 击穿近 20 日低点 ¥{lo20:.2f}，破位止损风险大。",
                )
            )
        elif n >= 12 and valid[-1].close > valid[-11].close * 1.03 and last.close < valid[-2].close and vr_last <= 0.72:
            hits.append(
                ChartPatternHit(
                    pattern_code="SHRINK_PULLBACK_SUPPORT",
                    pattern_cn="上升趋势缩量回踩",
                    date=last.time,
                    direction="BULLISH",
                    confidence=74.0,
                    price_level=last.close,
                    rationale=f"10日多头趋势中温和回踩且量能萎缩至 {vr_last:.2f}x，筹码锁定良好。",
                )
            )

    # 8. Structural Double Bottom (W底) / Double Top (M头) over last 40 bars
    if n >= 25:
        win = valid[-40:]
        m = len(win)
        troughs = [
            idx for idx in range(2, m - 2)
            if win[idx].low <= min(win[idx - 2].low, win[idx - 1].low, win[idx + 1].low, win[idx + 2].low)
        ]
        peaks = [
            idx for idx in range(2, m - 2)
            if win[idx].high >= max(win[idx - 2].high, win[idx - 1].high, win[idx + 1].high, win[idx + 2].high)
        ]
        if len(troughs) >= 2:
            t1, t2 = troughs[-2], troughs[-1]
            if t2 - t1 >= 4:
                l1, l2 = win[t1].low, win[t2].low
                mid_hi = max(b.high for b in win[t1 : t2 + 1])
                if abs(l1 - l2) / max(0.01, l1) <= 0.032 and (mid_hi / max(0.01, min(l1, l2)) - 1.0) >= 0.045 and win[-1].close > min(l1, l2) * 1.03:
                    hits.append(
                        ChartPatternHit(
                            pattern_code="DOUBLE_BOTTOM",
                            pattern_cn="W型双底结构",
                            date=win[t2].time,
                            direction="BULLISH",
                            confidence=79.0,
                            price_level=mid_hi,
                            rationale=f"双底低点 ¥{l1:.2f} / ¥{l2:.2f} 对称筑底，颈线位 ¥{mid_hi:.2f}。",
                        )
                    )
        if len(peaks) >= 2:
            k1, k2 = peaks[-2], peaks[-1]
            if k2 - k1 >= 4:
                h1, h2 = win[k1].high, win[k2].high
                mid_lo = min(b.low for b in win[k1 : k2 + 1])
                if abs(h1 - h2) / max(0.01, h1) <= 0.032 and (max(h1, h2) / max(0.01, mid_lo) - 1.0) >= 0.045 and win[-1].close < max(h1, h2) * 0.97:
                    hits.append(
                        ChartPatternHit(
                            pattern_code="DOUBLE_TOP",
                            pattern_cn="M型双头压力",
                            date=win[k2].time,
                            direction="BEARISH",
                            confidence=79.0,
                            price_level=mid_lo,
                            rationale=f"双顶高点 ¥{h1:.2f} / ¥{h2:.2f} 遇阻回落，颈线支撑 ¥{mid_lo:.2f}。",
                        )
                    )

    # Deduplicate by pattern_code keeping highest-confidence/latest hit
    dedup: dict[str, ChartPatternHit] = {}
    for h in hits:
        if h.pattern_code not in dedup:
            dedup[h.pattern_code] = h
    final_hits = list(dedup.values())

    bull_n = sum(1 for h in final_hits if h.direction == "BULLISH")
    bear_n = sum(1 for h in final_hits if h.direction == "BEARISH")
    bias = "BULLISH" if bull_n > bear_n else ("BEARISH" if bear_n > bull_n else "NEUTRAL")
    if final_hits:
        top_names = "、".join(h.pattern_cn for h in final_hits[:4])
        summary = f"近段共识别 {len(final_hits)} 项经典形态（看涨 {bull_n} / 看跌 {bear_n}）：{top_names}。"
    else:
        summary = f"{meta.name} 近段 K 线走势平稳，未触发显著反转或破位形态。"

    return ChartPatternsResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        bars_scanned=n,
        bullish_count=bull_n,
        bearish_count=bear_n,
        net_bias=bias,  # type: ignore[arg-type]
        patterns=final_hits,
        summary=summary,
    )


def compute_key_levels(
    meta: StockMeta,
    bars_1d: list[KlineBar],
    intraday: list[IntradayPoint],
    snap: OrderBookSnapshot,
    chip_peak: float = 0.0,
    chip_high_90: float = 0.0,
    chip_low_90: float = 0.0,
) -> KeyLevelsResponse:
    """
    Synthesize unified A-share Intraday VWAP ±1σ/±2σ Bands + Chip Peaks + Classic Floor Pivots +
    20D Swing High/Low + Orderbook Walls + Round Numbers into a ranked Resistance/Support ladder.
    """
    lp = max(0.01, snap.last_price)
    vwap = snap.avg_price if snap.avg_price > 0 else lp

    # Compute volume-weighted intraday price dispersion around VWAP
    pts = [p for p in intraday if p.price > 0]
    if len(pts) >= 5:
        tot_w = sum(max(1.0, float(p.volume_lots)) for p in pts)
        w_var = sum(max(1.0, float(p.volume_lots)) * ((p.price - vwap) ** 2) for p in pts) / max(1.0, tot_w)
        sigma = max(lp * 0.0025, math.sqrt(w_var))
    else:
        sigma = max(0.02, lp * 0.0065)

    u1, l1 = round(vwap + sigma, 2), round(max(0.01, vwap - sigma), 2)
    u2, l2 = round(vwap + 2.0 * sigma, 2), round(max(0.01, vwap - 2.0 * sigma), 2)
    z_vwap = round((lp - vwap) / max(1e-6, sigma), 2)

    raw_levels: list[tuple[float, str, str, int]] = []  # (price, source, label, strength)

    # 1. VWAP & bands
    raw_levels.append((round(vwap, 2), "VWAP_BAND", "分时均价线 (VWAP)", 4))
    raw_levels.append((u1, "VWAP_BAND", "VWAP +1σ 偏离上轨", 2))
    raw_levels.append((l1, "VWAP_BAND", "VWAP -1σ 偏离下轨", 2))
    raw_levels.append((u2, "VWAP_BAND", "VWAP +2σ 超买压力", 3))
    raw_levels.append((l2, "VWAP_BAND", "VWAP -2σ 超卖支撑", 3))

    # 2. Historical Chip Distribution peaks/bounds
    if chip_peak > 0:
        raw_levels.append((round(chip_peak, 2), "CHIP_PROFILE", "历史主筹码峰 (CYQ核心成本)", 5))
    if chip_high_90 > 0:
        raw_levels.append((round(chip_high_90, 2), "CHIP_PROFILE", "90%筹码上沿 (解套压力位)", 4))
    if chip_low_90 > 0:
        raw_levels.append((round(chip_low_90, 2), "CHIP_PROFILE", "90%筹码下沿 (强支撑区)", 4))

    # 3. Classic Floor Pivot + 20-Day High/Low from daily K-lines
    valid_d = [b for b in bars_1d if b.close > 0]
    if len(valid_d) >= 2:
        prev_b = valid_d[-2] if len(valid_d) >= 2 else valid_d[-1]
        pp = (prev_b.high + prev_b.low + prev_b.close) / 3.0
        r1 = 2.0 * pp - prev_b.low
        s1 = 2.0 * pp - prev_b.high
        r2 = pp + (prev_b.high - prev_b.low)
        s2 = pp - (prev_b.high - prev_b.low)
        raw_levels.append((round(pp, 2), "FLOOR_PIVOT", "日内枢轴点 (Pivot)", 3))
        raw_levels.append((round(r1, 2), "FLOOR_PIVOT", "第一阻力位 (R1)", 3))
        raw_levels.append((round(s1, 2), "FLOOR_PIVOT", "第一支撑位 (S1)", 3))
        raw_levels.append((round(r2, 2), "FLOOR_PIVOT", "强阻力位 (R2)", 4))
        raw_levels.append((round(s2, 2), "FLOOR_PIVOT", "强支撑位 (S2)", 4))
    if len(valid_d) >= 5:
        hi20 = max(b.high for b in valid_d[-20:])
        lo20 = min(b.low for b in valid_d[-20:])
        raw_levels.append((round(hi20, 2), "SWING_20D", "近20日阶段前高", 5))
        raw_levels.append((round(lo20, 2), "SWING_20D", "近20日阶段前低", 5))

    # 4. Largest visible Orderbook Ask & Bid walls (strictly side-consistent vs last_price)
    if snap.asks:
        valid_asks = [x for x in snap.asks[:10] if x.price > lp]
        if valid_asks:
            big_a = max(valid_asks, key=lambda x: x.volume)
            raw_levels.append((big_a.price, "ORDERBOOK_WALL", f"盘口最大卖单墙 ({big_a.lots}手)", 4))
    if snap.bids:
        valid_bids = [x for x in snap.bids[:10] if x.price < lp]
        if valid_bids:
            big_b = max(valid_bids, key=lambda x: x.volume)
            raw_levels.append((big_b.price, "ORDERBOOK_WALL", f"盘口最大买单墙 ({big_b.lots}手)", 4))

    # 5. Limit-Up / Limit-Down & Psychological Round Number
    if snap.limit_up > 0:
        raw_levels.append((snap.limit_up, "LIMIT_BAND", "今日涨停板价", 5))
    if snap.limit_down > 0:
        raw_levels.append((snap.limit_down, "LIMIT_BAND", "今日跌停板价", 5))
    step_round = 10.0 if lp >= 100 else (1.0 if lp >= 10 else 0.5)
    rnd_up = round(math.ceil(lp / step_round + 1e-6) * step_round, 2)
    rnd_dn = round(max(0.01, math.floor(lp / step_round - 1e-6) * step_round), 2)
    if rnd_up > lp:
        raw_levels.append((rnd_up, "ROUND_NUMBER", f"整数心理关口 ¥{rnd_up:.2f}", 3))
    if rnd_dn < lp:
        raw_levels.append((rnd_dn, "ROUND_NUMBER", f"整数心理关口 ¥{rnd_dn:.2f}", 3))

    # Deduplicate levels within 0.15% price proximity (keeping highest strength)
    raw_levels.sort(key=lambda x: x[3], reverse=True)
    kept: list[tuple[float, str, str, int]] = []
    for px, src, lbl, strg in raw_levels:
        if px <= 0:
            continue
        if any(abs(px - kpx) / max(0.01, lp) < 0.0018 for kpx, _, _, _ in kept):
            continue
        kept.append((px, src, lbl, strg))

    resistances: list[KeyPriceLevel] = []
    supports: list[KeyPriceLevel] = []
    for px, src, lbl, strg in kept:
        dist = round(((px - lp) / lp) * 100.0, 2)
        if px > lp * 1.0005:
            resistances.append(KeyPriceLevel(price=px, distance_pct=dist, kind="RESISTANCE", source=src, label=lbl, strength=strg))
        elif px < lp * 0.9995:
            supports.append(KeyPriceLevel(price=px, distance_pct=dist, kind="SUPPORT", source=src, label=lbl, strength=strg))

    resistances.sort(key=lambda x: x.price)
    supports.sort(key=lambda x: x.price, reverse=True)
    resistances = resistances[:8]
    supports = supports[:8]

    near_r = resistances[0] if resistances else None
    near_s = supports[0] if supports else None
    rr: Optional[float] = None
    if near_r and near_s and (lp - near_s.price) > 1e-4:
        rr = round((near_r.price - lp) / (lp - near_s.price), 2)

    r_str = f"最近压力 ¥{near_r.price:.2f}({near_r.distance_pct:+.2f}%·{near_r.label})" if near_r else "上方无明显阻力"
    s_str = f"最近支撑 ¥{near_s.price:.2f}({near_s.distance_pct:+.2f}%·{near_s.label})" if near_s else "下方无明显支撑"
    rr_str = f"，短线盈亏比 {rr:.2f}" if rr is not None else ""
    summary = f"🎯 {meta.name} 现价 ¥{lp:.2f}（VWAP ¥{vwap:.2f}，偏离 {z_vwap:+.2f}σ）：{r_str}；{s_str}{rr_str}。"

    return KeyLevelsResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        last_price=lp,
        vwap=round(vwap, 2),
        vwap_upper_1s=u1,
        vwap_lower_1s=l1,
        vwap_upper_2s=u2,
        vwap_lower_2s=l2,
        vwap_zscore=z_vwap,
        nearest_resistance=near_r,
        nearest_support=near_s,
        reward_risk_ratio=rr,
        resistances=resistances,
        supports=supports,
        summary=summary,
    )


def compute_orb_vwap_item(
    meta: StockMeta,
    intraday: list[IntradayPoint],
    cap_tier: str,
    source_mode: str,
    last_price: float = 0.0,
) -> OrbScannerItem:
    """
    Intraday Opening-Range Breakout (15m/30m ORB) & VWAP-Reclaim Strength Scanner:
    - Computes 09:30-09:45 (first 15 bars) and 09:30-10:00 (first 30 bars) opening range High/Low.
    - Measures % of today's minute bars trading strictly above intraday VWAP (`above_vwap_bar_pct`).
    - Detects authentic A-share VWAP reclaim (分时回踩均价线企稳) & ORB breakout momentum!
    """
    valid = [pt for pt in intraday if pt.price > 0]
    lp = round(last_price if last_price > 0 else (valid[-1].price if valid else meta.prev_close), 2)
    pc = max(0.01, meta.prev_close)
    chg_pct = round(((lp - pc) / pc) * 100.0, 2)

    if not valid:
        return OrbScannerItem(
            symbol=meta.symbol,
            name=meta.name,
            cap_tier=cap_tier,
            source_mode=source_mode,
            last_price=lp,
            change_pct=chg_pct,
            bars_count=0,
            orb15_high=lp,
            orb15_low=lp,
            orb30_high=lp,
            orb30_low=lp,
            orb_state="INSIDE_RANGE",
            intraday_vwap=lp,
            dist_to_vwap_pct=0.0,
            above_vwap_bar_pct=50.0,
            vwap_reclaim_signal="等待分时数据",
            intraday_strength_score=0.0,
            summary=f"{meta.name} 暂无日内分时数据。",
        )

    orb15_slice = valid[: min(15, len(valid))]
    orb30_slice = valid[: min(30, len(valid))]
    o15_hi = round(max(pt.price for pt in orb15_slice), 2)
    o15_lo = round(min(pt.price for pt in orb15_slice), 2)
    o30_hi = round(max(pt.price for pt in orb30_slice), 2)
    o30_lo = round(min(pt.price for pt in orb30_slice), 2)

    vwap = round(valid[-1].avg_price if valid[-1].avg_price > 0 else lp, 2)
    dist_vwap = round(((lp - vwap) / max(0.01, vwap)) * 100.0, 2)
    above_cnt = sum(1 for pt in valid if pt.price >= (pt.avg_price if pt.avg_price > 0 else pt.price))
    above_pct = round((above_cnt / len(valid)) * 100.0, 1)

    if len(valid) > 30 and lp > o30_hi + 1e-4:
        orb_state = "BREAKOUT_ABOVE_ORB30"
    elif len(valid) > 15 and lp > o15_hi + 1e-4:
        orb_state = "BREAKOUT_ABOVE_ORB15"
    elif len(valid) > 30 and lp < o30_lo - 1e-4:
        orb_state = "BREAKDOWN_BELOW_ORB30"
    elif len(valid) > 15 and lp < o15_lo - 1e-4:
        orb_state = "BREAKDOWN_BELOW_ORB15"
    else:
        orb_state = "INSIDE_RANGE"

    # Detect VWAP pullback & reclaim over last 6 minute bars
    recent = valid[-min(6, len(valid)) :]
    touched_vwap = any(abs(pt.price - (pt.avg_price or pt.price)) / max(0.01, pt.avg_price or pt.price) <= 0.0035 for pt in recent[:-1])
    if lp > vwap and touched_vwap and above_pct >= 60.0:
        vwap_sig = "分时回踩均价线企稳拉升"
    elif lp > vwap and above_pct >= 75.0:
        vwap_sig = "全天强势站稳均价线上方"
    elif lp > vwap:
        vwap_sig = "站上均价线偏强运行"
    elif lp < vwap and above_pct <= 25.0:
        vwap_sig = "全天受制均价线弱势下行"
    elif lp < vwap and touched_vwap:
        vwap_sig = "跌破均价线反抽遇阻"
    else:
        vwap_sig = "围绕均价线震荡博弈"

    orb_bonus = {
        "BREAKOUT_ABOVE_ORB30": 32.0,
        "BREAKOUT_ABOVE_ORB15": 20.0,
        "INSIDE_RANGE": 0.0,
        "BREAKDOWN_BELOW_ORB15": -20.0,
        "BREAKDOWN_BELOW_ORB30": -32.0,
    }[orb_state]
    score = orb_bonus + (above_pct - 50.0) * 0.70 + max(-25.0, min(25.0, dist_vwap * 8.0)) + max(-15.0, min(15.0, chg_pct * 2.0))
    score = round(max(-100.0, min(100.0, score)), 1)

    summary = (
        f"[{cap_tier}/{source_mode}] {meta.name} ¥{lp:.2f}({chg_pct:+.2f}%) · ORB30[¥{o30_lo:.2f}~¥{o30_hi:.2f}] "
        f"({orb_state}) · 均价线 ¥{vwap:.2f}(偏离{dist_vwap:+.2f}% / 站上占比{above_pct:.0f}%) · {vwap_sig}。"
    )
    return OrbScannerItem(
        symbol=meta.symbol,
        name=meta.name,
        cap_tier=cap_tier,
        source_mode=source_mode,
        last_price=lp,
        change_pct=chg_pct,
        bars_count=len(valid),
        orb15_high=o15_hi,
        orb15_low=o15_lo,
        orb30_high=o30_hi,
        orb30_low=o30_lo,
        orb_state=orb_state,  # type: ignore[arg-type]
        intraday_vwap=vwap,
        dist_to_vwap_pct=dist_vwap,
        above_vwap_bar_pct=above_pct,
        vwap_reclaim_signal=vwap_sig,
        intraday_strength_score=score,
        summary=summary,
    )
