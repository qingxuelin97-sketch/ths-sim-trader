"""Shared numerical routines for legacy analytics and the browser-compatible engine."""
from __future__ import annotations

import math
from typing import Optional, Protocol


class SignalBar(Protocol):
    open: float
    close: float
    high: float
    low: float
    volume_lots: float


STRATEGY_NAMES = {
    "MA_CROSS": "双均线趋势跟踪 (MA Fast/Slow)",
    "MACD_CROSS": "MACD 动能金叉死叉",
    "KDJ_OVERSOLD": "KDJ 超卖反转波段",
    "BOLL_MEANREV": "布林带均值回归",
    "RSI_MEANREV": "RSI 强弱超买超卖回归",
    "VOLUME_BREAKOUT": "量价齐升突破趋势 (Donchian+放量)",
}

DEFAULT_STRATEGY_PARAMS: dict[str, dict[str, float]] = {
    "MA_CROSS": {"fast": 5.0, "slow": 20.0},
    "MACD_CROSS": {"fast": 12.0, "slow": 26.0, "signal": 9.0},
    "KDJ_OVERSOLD": {"period": 9.0, "buy_j": 42.0, "sell_j": 80.0},
    "BOLL_MEANREV": {"period": 20.0, "std_mult": 2.0},
    "RSI_MEANREV": {"period": 14.0, "oversold": 32.0, "overbought": 68.0},
    "VOLUME_BREAKOUT": {"lookback": 15.0, "vol_mult": 1.4, "exit_lookback": 8.0},
}

def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    p = max(1, int(period))
    k = 2.0 / (p + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _sma(values: list[float], period: int) -> list[Optional[float]]:
    p = max(1, int(period))
    out: list[Optional[float]] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= p:
            running -= values[i - p]
        out.append(running / p if i >= p - 1 else None)
    return out


def _rsi(closes: list[float], period: int) -> list[Optional[float]]:
    p = max(2, int(period))
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n <= p:
        return out
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, p + 1):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_g = sum(gains) / p
    avg_l = sum(losses) / p
    out[p] = 100.0 if avg_l < 1e-12 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    for i in range(p + 1, n):
        diff = closes[i] - closes[i - 1]
        g = max(0.0, diff)
        l = max(0.0, -diff)
        avg_g = (avg_g * (p - 1) + g) / p
        avg_l = (avg_l * (p - 1) + l) / p
        out[i] = 100.0 if avg_l < 1e-12 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    return out


def _resolve_params(strategy: str, custom: Optional[dict[str, float]]) -> dict[str, float]:
    base = dict(DEFAULT_STRATEGY_PARAMS.get(strategy, {}))
    if custom:
        for k, v in custom.items():
            try:
                base[k] = float(v)
            except Exception:
                pass
    return base


def _compute_signals(
    bars: list[SignalBar],
    strategy: str,
    params: Optional[dict[str, float]] = None,
) -> tuple[list[tuple[Optional[str], str]], dict[str, float]]:
    """Compute per-bar ('BUY' | 'SELL' | None, reason) signals strictly without look-ahead bias."""
    n = len(bars)
    closes = [b.close for b in bars]
    signals: list[tuple[Optional[str], str]] = [(None, "")] * n
    p = _resolve_params(strategy, params)

    if strategy == "MA_CROSS":
        fast_p = max(2, int(p.get("fast", 5)))
        slow_p = max(fast_p + 1, int(p.get("slow", 20)))
        p["fast"], p["slow"] = float(fast_p), float(slow_p)
        ma_f = _sma(closes, fast_p)
        ma_s = _sma(closes, slow_p)
        for i in range(1, n):
            if ma_f[i] is None or ma_s[i] is None or ma_f[i - 1] is None or ma_s[i - 1] is None:
                continue
            if ma_f[i - 1] <= ma_s[i - 1] and ma_f[i] > ma_s[i]:  # type: ignore[operator]
                signals[i] = ("BUY", f"MA{fast_p}({ma_f[i]:.2f}) 上穿 MA{slow_p}({ma_s[i]:.2f}) 金叉")
            elif ma_f[i - 1] >= ma_s[i - 1] and ma_f[i] < ma_s[i]:  # type: ignore[operator]
                signals[i] = ("SELL", f"MA{fast_p}({ma_f[i]:.2f}) 下穿 MA{slow_p}({ma_s[i]:.2f}) 死叉")

    elif strategy == "MACD_CROSS":
        fast_p = max(3, int(p.get("fast", 12)))
        slow_p = max(fast_p + 2, int(p.get("slow", 26)))
        sig_p = max(2, int(p.get("signal", 9)))
        p["fast"], p["slow"], p["signal"] = float(fast_p), float(slow_p), float(sig_p)
        ema_f = _ema(closes, fast_p)
        ema_s = _ema(closes, slow_p)
        dif = [a - b for a, b in zip(ema_f, ema_s)]
        dea = _ema(dif, sig_p)
        for i in range(slow_p, n):
            if dif[i - 1] <= dea[i - 1] and dif[i] > dea[i]:
                signals[i] = ("BUY", f"MACD 金叉 (DIF {dif[i]:.2f} > DEA {dea[i]:.2f})")
            elif dif[i - 1] >= dea[i - 1] and dif[i] < dea[i]:
                signals[i] = ("SELL", f"MACD 死叉 (DIF {dif[i]:.2f} < DEA {dea[i]:.2f})")

    elif strategy == "KDJ_OVERSOLD":
        per = max(3, int(p.get("period", 9)))
        buy_j = float(p.get("buy_j", 42.0))
        sell_j = float(p.get("sell_j", 80.0))
        p["period"], p["buy_j"], p["sell_j"] = float(per), buy_j, sell_j
        k_val, d_val = 50.0, 50.0
        prev_k, prev_d = 50.0, 50.0
        for i in range(n):
            lo = min(b.low for b in bars[max(0, i - per + 1) : i + 1])
            hi = max(b.high for b in bars[max(0, i - per + 1) : i + 1])
            rsv = 50.0 if hi - lo < 1e-9 else ((closes[i] - lo) / (hi - lo)) * 100.0
            k_val = (2.0 / 3.0) * prev_k + (1.0 / 3.0) * rsv
            d_val = (2.0 / 3.0) * prev_d + (1.0 / 3.0) * k_val
            j_val = 3.0 * k_val - 2.0 * d_val
            if i >= per:
                if prev_k <= prev_d and k_val > d_val and j_val < buy_j:
                    signals[i] = ("BUY", f"KDJ 低位金叉 (K:{k_val:.1f} D:{d_val:.1f} J:{j_val:.1f})")
                elif (prev_k >= prev_d and k_val < d_val and j_val > max(55.0, sell_j - 15.0)) or j_val > sell_j + 15.0:
                    signals[i] = ("SELL", f"KDJ 高位钝化/死叉 (J:{j_val:.1f})")
            prev_k, prev_d = k_val, d_val

    elif strategy == "BOLL_MEANREV":
        per = max(5, int(p.get("period", 20)))
        mult = max(0.5, float(p.get("std_mult", 2.0)))
        p["period"], p["std_mult"] = float(per), mult
        mid = _sma(closes, per)
        for i in range(per, n):
            m = mid[i]
            if m is None:
                continue
            win = closes[i - per + 1 : i + 1]
            std = math.sqrt(sum((x - m) ** 2 for x in win) / per)
            upper = m + mult * std
            lower = m - mult * std
            if bars[i - 1].close <= lower and bars[i].close > lower:
                signals[i] = ("BUY", f"跌破布林下轨(¥{lower:.2f})后企稳回升")
            elif bars[i].close >= upper:
                signals[i] = ("SELL", f"触及布林上轨(¥{upper:.2f})均值回归止盈")

    elif strategy == "RSI_MEANREV":
        per = max(4, int(p.get("period", 14)))
        oversold = float(p.get("oversold", 32.0))
        overbought = float(p.get("overbought", 68.0))
        p["period"], p["oversold"], p["overbought"] = float(per), oversold, overbought
        r_vals = _rsi(closes, per)
        for i in range(per + 1, n):
            r_prev, r_now = r_vals[i - 1], r_vals[i]
            if r_prev is None or r_now is None:
                continue
            if r_prev <= oversold and r_now > oversold:
                signals[i] = ("BUY", f"RSI({per})={r_now:.1f} 从超卖区({oversold:.0f})拐头向上")
            elif r_now >= overbought:
                signals[i] = ("SELL", f"RSI({per})={r_now:.1f} 进入超买区({overbought:.0f})兑现")

    elif strategy == "VOLUME_BREAKOUT":
        lb = max(5, int(p.get("lookback", 15)))
        vm = max(1.0, float(p.get("vol_mult", 1.4)))
        elb = max(3, int(p.get("exit_lookback", 8)))
        p["lookback"], p["vol_mult"], p["exit_lookback"] = float(lb), vm, float(elb)
        vols = [float(b.volume_lots) for b in bars]
        avg_vol = _sma(vols, lb)
        for i in range(lb, n):
            av = avg_vol[i - 1]
            prev_hi = max(b.high for b in bars[i - lb : i])
            prev_lo = min(b.low for b in bars[max(0, i - elb) : i])
            if bars[i].close > prev_hi and (av is None or av <= 0 or vols[i] >= av * vm):
                vr = (vols[i] / av) if (av and av > 0) else 1.0
                signals[i] = ("BUY", f"放量({vr:.1f}x)突破近{lb}期高点(¥{prev_hi:.2f})")
            elif bars[i].close < prev_lo:
                signals[i] = ("SELL", f"跌破近{elb}期支撑低点(¥{prev_lo:.2f})趋势止损")

    return signals, p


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


def relative_rotation(rs_raw: list[float]) -> tuple[list[float], list[float]]:
    """Compute relative strength and momentum from an aligned price ratio series."""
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

    return rs_ratio_series, rs_mom_series


def _score_window_pattern(bars: list[SignalBar], end_idx: int, focus: str) -> float:
    """Score how closely visible bars[0..end_idx] match the requested main-force chart setup (zero future lookahead!)."""
    if focus == "ANY" or end_idx < 22 or end_idx >= len(bars):
        return 1.0
    sub = bars[max(0, end_idx - 25) : end_idx + 1]
    if len(sub) < 21:
        return 0.0
    closes = [b.close for b in sub]
    highs = [b.high for b in sub]
    lows = [b.low for b in sub]
    vols = [max(1.0, float(b.volume_lots)) for b in sub]
    c0 = max(0.01, closes[-1])
    o0 = max(0.01, sub[-1].open)
    h0 = highs[-1]
    l0 = lows[-1]
    ma5 = sum(closes[-5:]) / 5.0
    ma10 = sum(closes[-10:]) / 10.0
    ma20 = sum(closes[-20:]) / 20.0
    hi20 = max(highs[-20:])
    lo20 = min(lows[-20:])
    lo5 = min(lows[-5:])
    hi5 = max(highs[-5:])
    ret5 = (c0 - closes[-6]) / max(0.01, closes[-6])
    ret20 = (c0 - closes[-21]) / max(0.01, closes[-21])
    avg_v10 = sum(vols[-11:-1]) / 10.0
    vr = vols[-1] / max(1.0, avg_v10)
    rng_pct = (hi20 - lo20) / max(0.01, ma20)

    score = 0.0
    if focus == "GOLDEN_PIT":
        # Deep shakeout below MA20 with initial stabilization / bottom hammer
        if lo5 < ma20 * 0.975:
            score += 2.5
        if ret20 < -0.04:
            score += min(2.5, abs(ret20) * 18.0)
        if c0 >= o0 or c0 > lo5 * 1.012:
            score += 1.6
        if c0 <= ma20 * 1.01:
            score += 1.0
    elif focus == "BREAKOUT_RETEST":
        # Compact box & price testing / breaking right above MA20
        ratio = c0 / max(0.01, ma20)
        if 0.985 <= ratio <= 1.06:
            score += 3.0
        if ma5 >= ma20 * 0.985:
            score += 1.5
        if rng_pct <= 0.24:
            score += 1.5
        if c0 >= hi20 * 0.92:
            score += 1.5
    elif focus == "TREND_MARKUP":
        # Classic bullish moving-average alignment & accelerating momentum
        if c0 > ma5 > ma10 > ma20:
            score += 4.0
        elif c0 > ma5 > ma20:
            score += 2.0
        if ret5 > 0.015:
            score += min(2.0, ret5 * 22.0)
        if ret20 > 0.05:
            score += min(2.0, ret20 * 10.0)
    elif focus == "HIGH_DISTRIBUTION":
        # Extended rally far above MA20 with heavy-volume churning or upper shadow / stalling
        if c0 > ma20 * 1.06:
            score += 2.5
        if ret20 > 0.10:
            score += min(2.5, ret20 * 12.0)
        if vr >= 1.25:
            score += min(1.8, (vr - 1.0) * 1.5)
        upper_shadow = h0 - max(o0, c0)
        body = max(0.01, abs(c0 - o0))
        if upper_shadow > body * 0.9 or c0 < hi5 * 0.985:
            score += 1.5
    return score
