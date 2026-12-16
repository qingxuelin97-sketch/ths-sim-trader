from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.engine.rules import calc_price_limits, intraday_volume_profile_mult, round_price
from backend.models import KlineBar


CAMPAIGN_STAGE_LABELS: dict[str, str] = {
    "BOX_ACCUMULATION": "箱体缩量吸筹",
    "GOLDEN_PIT_SHAKEOUT": "破位挖黄金坑洗盘",
    "BREAKOUT_RETEST": "放量突破与回踩确认",
    "TREND_MARKUP": "沿均线主升画线",
    "HIGH_DISTRIBUTION": "高位放量做头派发",
    "DOWNTREND_REPAIR": "均线反压阴跌出清",
}

SCRIPT_TYPE_LABELS: dict[str, str] = {
    "SHAKING_HAMMER": "金针探底长下影",
    "SHOOTING_STAR_TEST": "仙人指路/试盘长上影",
    "VOLUME_BREAKOUT": "放量突破中大阳",
    "MA_DEFENSE_CLOSE": "回踩均线+尾盘画线护盘",
    "SHRINK_DOJI_CONSOLIDATE": "地量缩量十字星蓄势",
    "HIGH_OPEN_DUMP": "高开诱多+放量派发阴线",
    "STEPPING_BULL": "沿5日线碎步推升阳线",
    "PRESSURE_REBOUND_FAIL": "反抽均线受阻长上影阴线",
}

MULTI_BAR_SETUP_LABELS: dict[str, str] = {
    "NONE": "常规周期推进",
    "ENGULFING_REVERSAL": "放量阳包阴反包",
    "GAP_DEFENSE_RUN": "突破跳空缺口护缺加速",
    "EXHAUSTION_GAP_FILL": "高位竭尽缺口砸穿回补",
    "NECKLINE_FAKEOUT": "假突破前高颈线诱多",
    "NECKLINE_RETEST_BOUNCE": "突破后精准缩量回踩颈线",
    "DOUBLE_BOTTOM_W": "缩量W底/双底不创新低企稳",
    "DRAGON_SECOND_WAVE": "龙回头缩量后二波放量反包",
    "MACD_REFUSE_DEATH_CROSS": "MACD零轴上拒绝死叉·空中加油",
    "BOLL_SQUEEZE_BREAKOUT": "布林带极致收口·放量开口突破",
    "MACD_TOP_DIV_DUMP": "MACD顶背离确认·高位放量出货",
    "MACD_BOTTOM_DIV_REVERSAL": "MACD底背离确认·金针反转启动",
}

STAGE_TO_WHALE_REGIME: dict[str, str] = {
    "BOX_ACCUMULATION": "ACCUMULATE",
    "GOLDEN_PIT_SHAKEOUT": "SHAKEOUT",
    "BREAKOUT_RETEST": "MARKUP",
    "TREND_MARKUP": "MARKUP",
    "HIGH_DISTRIBUTION": "DISTRIBUTE",
    "DOWNTREND_REPAIR": "DISTRIBUTE",
}


def bar_event_marker(
    script: "DailyKlineScript",
    stage: str,
    board_outcome: str = "NORMAL",
) -> tuple[Optional[str], Optional[str]]:
    """
    Map a daily Main-Force K-line script + multi-bar combo + board outcome into a crisp on-chart candlestick badge
    (`event_tag` 2-3 chars) and hover explanation (`event_detail`). Routine consolidation bars return (None, None)
    so only genuine Main-Force painting milestones wear chart badges.
    """
    setup = str(getattr(script, "setup_type", "NONE") or "NONE")
    setup_map: dict[str, tuple[str, str]] = {
        "MACD_REFUSE_DEATH_CROSS": ("拒死", "MACD零轴上拒绝死叉·空中加油"),
        "BOLL_SQUEEZE_BREAKOUT": ("布突", "布林带极致收口·放量开口突破"),
        "MACD_TOP_DIV_DUMP": ("顶背", "MACD顶背离确认·高位放量出货"),
        "MACD_BOTTOM_DIV_REVERSAL": ("底背", "MACD底背离确认·金针反转启动"),
        "GAP_DEFENSE_RUN": ("护缺", "突破跳空缺口三日护缺加速"),
        "EXHAUSTION_GAP_FILL": ("补竭", "高位竭尽缺口砸穿回补见顶"),
        "NECKLINE_FAKEOUT": ("假突", "假突破前高颈线诱多长上影"),
        "NECKLINE_RETEST_BOUNCE": ("踩颈", "突破后精准缩量回踩颈线不破"),
        "ENGULFING_REVERSAL": ("阳包", "缩量洗盘后放量阳包阴反包"),
        "DRAGON_SECOND_WAVE": ("龙二", "龙回头缩量企稳·二波放量反包"),
        "DOUBLE_BOTTOM_W": ("W底", "缩量回踩前低不破·双底企稳"),
    }
    if setup in setup_map:
        return setup_map[setup]

    if board_outcome == "LIMIT_UP_SEALED":
        return ("涨停", "主力强势封死涨停板")
    if board_outcome == "BROKEN_BOARD":
        return ("炸板", "涨停盘中炸板剧烈分歧换手")
    if board_outcome == "LIMIT_DOWN":
        return ("跌停", "恐慌砸盘封死跌停板")

    st = str(getattr(script, "script_type", "") or "")
    vol_s = float(getattr(script, "vol_scale", 1.0) or 1.0)
    close_t = float(getattr(script, "close_target_pct", 0.0) or 0.0)
    if st == "SHAKING_HAMMER":
        if stage == "GOLDEN_PIT_SHAKEOUT":
            return ("黄金坑", "破位挖黄金坑洗盘·金针探底长下影")
        if vol_s >= 1.15:
            return ("金针", "盘中放量深洗后长下影探底回升")
        if stage == "DOWNTREND_REPAIR" and vol_s >= 0.95:
            return ("探底", "阴跌末期长下影探底·下方买盘承接试盘")
        return (None, None)
    if st == "VOLUME_BREAKOUT":
        if vol_s >= 1.28:
            return ("放突", "主力放量突破关键位中大阳")
        return (None, None)
    if st == "MA_DEFENSE_CLOSE":
        lbl = getattr(script, "closing_defense_label", "") or "均线"
        # Only badge major institutional 20-day lifeline defense or post-breakout retest defense (avoid routine MA5 spam)
        if any(k in lbl for k in ("MA20", "20日")) or stage == "BREAKOUT_RETEST":
            return ("护线", f"回踩{lbl}支撑·尾盘精准画线护盘")
        return (None, None)
    if st == "SHOOTING_STAR_TEST":
        if stage in ("BOX_ACCUMULATION", "BREAKOUT_RETEST") and vol_s >= 1.20:
            return ("试盘", "仙人指路/上方放量试盘长上影测试抛压")
        if stage == "HIGH_DISTRIBUTION" and vol_s >= 1.10:
            return ("避雷", "高位冲高回落长上影避雷针·主力派发警示")
        return (None, None)
    if st == "HIGH_OPEN_DUMP":
        if stage == "HIGH_DISTRIBUTION" or vol_s >= 1.40:
            return ("派发", "高位高开诱多+放量派发阴线")
        return (None, None)
    return (None, None)


@dataclass
class DailyTechnicals:
    last_close: float = 10.0
    ma5: float = 10.0
    ma10: float = 10.0
    ma20: float = 10.0
    ma60: float = 10.0
    vol_ma5: float = 1000.0
    vol_ma20: float = 1000.0
    box_high_20d: float = 10.5
    box_low_20d: float = 9.5
    prev_open: float = 10.0
    prev_high: float = 10.2
    prev_low: float = 9.8
    prev_vol_lots: float = 1000.0
    ma_alignment: str = "MIXED"  # BULL_ALIGNED / BEAR_ALIGNED / CONVERGING / MIXED
    consecutive_up_days: int = 0
    consecutive_down_days: int = 0
    consecutive_bull_candles: int = 0
    consecutive_bear_candles: int = 0
    atr20_pct: float = 0.025
    neckline_price: float = 10.5
    swing_low_price: float = 9.5
    active_up_gap_lo: float = 0.0
    active_up_gap_hi: float = 0.0
    active_gap_age: int = 0
    prev_was_red_washout: bool = False
    macd_dif: float = 0.0
    macd_dea: float = 0.0
    macd_hist: float = 0.0
    macd_signal: str = "NEUTRAL"  # GOLDEN_CROSS / DEATH_CROSS / REFUSE_DEATH_CROSS / TOP_DIVERGENCE / BOTTOM_DIVERGENCE / BULL_ZONE / BEAR_ZONE / NEUTRAL
    boll_upper: float = 10.5
    boll_lower: float = 9.5
    boll_bandwidth_pct: float = 10.0


@dataclass
class DailyKlineScript:
    script_type: str = "SHRINK_DOJI_CONSOLIDATE"
    script_cn: str = "地量缩量十字星蓄势"
    setup_type: str = "NONE"
    setup_cn: str = "常规周期推进"
    open_gap_pct: float = 0.0
    am_target_pct: float = 0.0       # 10:15-10:45 morning washout or probe relative to open
    midday_target_pct: float = 0.0   # 13:15-13:45 midday consolidation relative to open
    close_target_pct: float = 0.0    # 14:45-15:00 closing K-line paint target relative to open
    vol_scale: float = 1.0           # relative to normal daily ADV (0.55x shrink .. 2.4x breakout)
    closing_defense_ma: float = 0.0  # >0 means 14:25-14:57 main force defends close >= this MA price
    closing_defense_label: str = ""
    expected_shadow_bias: str = "BALANCED"  # LOWER_SHADOW / UPPER_SHADOW / SOLID_BULL / SOLID_BEAR / DOJI
    exact_low_floor: float = 0.0     # >0 means defend intraday low near/above this level (gap defense / W-bottom / neckline retest)
    exact_high_probe: float = 0.0    # >0 means push intraday high to probe this exact level (neckline fakeout)
    engulf_close_floor: float = 0.0  # >0 means close >= this price to complete textbook 阳包阴反包!


def compute_daily_technicals(bars: list[KlineBar], fallback_price: float = 10.0) -> DailyTechnicals:
    """Compute exact real-world A-share daily technical context (MA5/10/20/60, 20D box, VOL_MA, ATR, streak)."""
    if not bars:
        p = max(0.05, float(fallback_price))
        return DailyTechnicals(
            last_close=p, ma5=p, ma10=p, ma20=p, ma60=p,
            box_high_20d=round_price(p * 1.05), box_low_20d=round_price(p * 0.95),
            prev_open=p, prev_high=round_price(p * 1.02), prev_low=round_price(p * 0.98),
        )

    # Exclude trailing unstarted 0-volume flat placeholder bar (appended by advance_trading_day for tomorrow)
    # so consecutive red/green streak counts, prev_vol_lots, and prev_was_red_washout never reset to 0!
    while len(bars) > 1 and int(bars[-1].volume_lots) == 0 and abs(float(bars[-1].high) - float(bars[-1].low)) < 1e-6:
        bars = bars[:-1]

    closes = [max(0.01, float(b.close)) for b in bars]
    highs = [max(0.01, float(b.high)) for b in bars]
    lows = [max(0.01, float(b.low)) for b in bars]
    vols = [max(0.0, float(b.volume_lots)) for b in bars]
    last_b = bars[-1]
    lc = closes[-1]

    def _ma(arr: list[float], n: int) -> float:
        sub = arr[-n:] if len(arr) >= n else arr
        return sum(sub) / max(1, len(sub))

    ma5 = _ma(closes, 5)
    ma10 = _ma(closes, 10)
    ma20 = _ma(closes, 20)
    ma60 = _ma(closes, 60)

    nz_v5 = [v for v in vols[-5:] if v > 0]
    nz_v20 = [v for v in vols[-20:] if v > 0]
    vol_ma5 = (sum(nz_v5) / len(nz_v5)) if nz_v5 else max(100.0, float(last_b.volume_lots or 1000.0))
    vol_ma20 = (sum(nz_v20) / len(nz_v20)) if nz_v20 else vol_ma5

    win20_h = highs[-20:] if len(highs) >= 20 else highs
    win20_l = lows[-20:] if len(lows) >= 20 else lows
    box_h = max(win20_h)
    box_l = min(win20_l)

    spread_ma = (max(ma5, ma10, ma20) - min(ma5, ma10, ma20)) / max(0.01, lc)
    if spread_ma <= 0.018:
        align = "CONVERGING"
    elif ma5 > ma10 > ma20:
        align = "BULL_ALIGNED"
    elif ma5 < ma10 < ma20:
        align = "BEAR_ALIGNED"
    else:
        align = "MIXED"

    up_s = 0
    dn_s = 0
    for i in range(len(bars) - 1, 0, -1):
        if closes[i] > closes[i - 1]:
            if dn_s > 0:
                break
            up_s += 1
        elif closes[i] < closes[i - 1]:
            if up_s > 0:
                break
            dn_s += 1
        else:
            break

    bull_c = 0
    bear_c = 0
    for i in range(len(bars) - 1, -1, -1):
        op_i = float(bars[i].open)
        cl_i = float(bars[i].close)
        if cl_i > op_i:
            if bear_c > 0:
                break
            bull_c += 1
        elif cl_i < op_i:
            if bull_c > 0:
                break
            bear_c += 1
        else:
            break

    trs: list[float] = []
    for i in range(max(1, len(bars) - 20), len(bars)):
        pc = closes[i - 1]
        tr = max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc))
        trs.append(tr / max(0.01, pc))
    atr20 = (sum(trs) / len(trs)) if trs else 0.024
    atr20 = max(0.009, min(0.085, atr20))

    # Prior swing neckline (max high of bars[-30:-3]) & iron bottom (min low of bars[-35:-3])
    prior_h = highs[-30:-3] if len(highs) >= 8 else highs
    prior_l = lows[-35:-3] if len(lows) >= 8 else lows
    neckline = max(prior_h) if prior_h else box_h
    swing_lo = min(prior_l) if prior_l else box_l

    # Scan last 6 bars for an active unfilled upward breakaway gap (bar.low > prev_bar.high)
    up_gap_lo, up_gap_hi, gap_age = 0.0, 0.0, 0
    scan_n = min(6, len(bars) - 1)
    for age in range(1, scan_n + 1):
        idx = len(bars) - age
        if idx >= 1 and lows[idx] > highs[idx - 1] * 1.0015:
            # Verify subsequent bars did not completely fill the gap
            sub_min_l = min(lows[idx:])
            if sub_min_l > highs[idx - 1] * 1.0005:
                up_gap_lo = highs[idx - 1]
                up_gap_hi = lows[idx]
                gap_age = age
                break

    prev_wash = (
        float(last_b.close) < float(last_b.open)
        and (float(last_b.volume_lots) <= vol_ma20 * 1.25 or float(last_b.volume_lots) == 0.0)
    )

    # Exact MACD (12, 26, 9) & Bollinger Bands (20, 2) computation so main force crafts indicator charts authentically!
    ema12 = closes[0]
    ema26 = closes[0]
    dif_series: list[float] = []
    dea = 0.0
    hist_series: list[float] = []
    k12 = 2.0 / 13.0
    k26 = 2.0 / 27.0
    k9 = 2.0 / 10.0
    for c_v in closes:
        ema12 = c_v * k12 + ema12 * (1.0 - k12)
        ema26 = c_v * k26 + ema26 * (1.0 - k26)
        d_v = ema12 - ema26
        dif_series.append(d_v)
        dea = d_v * k9 + dea * (1.0 - k9)
        hist_series.append(2.0 * (d_v - dea))

    cur_dif = dif_series[-1]
    cur_dea = dea
    cur_hist = hist_series[-1]
    prev_hist = hist_series[-2] if len(hist_series) >= 2 else cur_hist

    # Bollinger Bands (20, 2)
    b20 = closes[-20:] if len(closes) >= 20 else closes
    b_mid = sum(b20) / max(1, len(b20))
    b_var = sum((x - b_mid) ** 2 for x in b20) / max(1, len(b20))
    b_sd = math.sqrt(max(0.0, b_var))
    b_up = b_mid + 2.0 * b_sd
    b_lo = max(0.01, b_mid - 2.0 * b_sd)
    b_bw_pct = ((b_up - b_lo) / max(0.01, b_mid)) * 100.0

    # Classify live MACD technical signal (including authentic Top/Bottom Divergence & Above-Zero Refuse-Death-Cross!)
    macd_sig = "NEUTRAL"
    if len(closes) >= 18:
        recent_c = closes[-6:]
        prior_c = closes[-22:-6] if len(closes) >= 22 else closes[:-6]
        recent_d = dif_series[-6:]
        prior_d = dif_series[-22:-6] if len(dif_series) >= 22 else dif_series[:-6]
        if prior_c and prior_d:
            if (
                max(recent_c) > max(prior_c) * 1.005
                and closes[-1] >= max(recent_c) * 0.982
                and cur_dif > 0
                and max(prior_d) > 0
                and max(recent_d) < max(prior_d) * 0.88
            ):
                macd_sig = "TOP_DIVERGENCE"
            elif (
                min(recent_c) < min(prior_c) * 0.995
                and closes[-1] <= min(recent_c) * 1.018
                and cur_dif < 0
                and min(prior_d) < 0
                and min(recent_d) > min(prior_d) * 0.88
            ):
                macd_sig = "BOTTOM_DIVERGENCE"
    if macd_sig == "NEUTRAL":
        if prev_hist <= 0.0 < cur_hist:
            macd_sig = "GOLDEN_CROSS"
        elif prev_hist >= 0.0 > cur_hist:
            macd_sig = "DEATH_CROSS"
        elif cur_dif > 0.0 and 0.0 < cur_hist < max(0.005, lc * 0.0045) and cur_hist < prev_hist:
            macd_sig = "REFUSE_DEATH_CROSS"
        elif cur_dif > cur_dea and cur_dif > 0.0:
            macd_sig = "BULL_ZONE"
        elif cur_dif < cur_dea and cur_dif < 0.0:
            macd_sig = "BEAR_ZONE"

    return DailyTechnicals(
        last_close=lc,
        ma5=round(ma5, 4),
        ma10=round(ma10, 4),
        ma20=round(ma20, 4),
        ma60=round(ma60, 4),
        vol_ma5=round(vol_ma5, 2),
        vol_ma20=round(vol_ma20, 2),
        box_high_20d=round(box_h, 4),
        box_low_20d=round(box_l, 4),
        prev_open=float(last_b.open),
        prev_high=float(last_b.high),
        prev_low=float(last_b.low),
        prev_vol_lots=float(last_b.volume_lots),
        ma_alignment=align,
        consecutive_up_days=up_s,
        consecutive_down_days=dn_s,
        consecutive_bull_candles=bull_c,
        consecutive_bear_candles=bear_c,
        atr20_pct=round(atr20, 5),
        neckline_price=round(neckline, 4),
        swing_low_price=round(swing_lo, 4),
        active_up_gap_lo=round(up_gap_lo, 4),
        active_up_gap_hi=round(up_gap_hi, 4),
        active_gap_age=gap_age,
        prev_was_red_washout=prev_wash,
        macd_dif=round(cur_dif, 4),
        macd_dea=round(cur_dea, 4),
        macd_hist=round(cur_hist, 4),
        macd_signal=macd_sig,
        boll_upper=round(b_up, 4),
        boll_lower=round(b_lo, 4),
        boll_bandwidth_pct=round(b_bw_pct, 2),
    )


def detect_kline_patterns(bars: list[KlineBar]) -> tuple[list[str], float, dict[str, float]]:
    """
    Detect authentic Chinese A-share multi-day K-line formations & compute quantitative K-Line Craftsmanship Score (0..100).
    Checks:
      1) Volume-price discipline (up/breakout bars expand vol vs pullback/doji bars contract vol)
      2) Moving-average technical structure (MA5/10/20 respect, golden alignment, defense tails)
      3) Candlestick morphological richness (hammers, shooting stars, dojis, solid breakouts, engulfing bars)
      4) Multi-day wave coherence (not flat dead dots, not pure memoryless white noise)
    """
    if len(bars) < 5:
        return [], 65.0, {"vol_price_corr": 0.0, "shadow_diversity": 0.0, "ma_respect_pct": 0.0}

    tech = compute_daily_technicals(bars)
    recent = bars[-15:]
    patterns: list[str] = []

    if tech.ma_alignment == "BULL_ALIGNED":
        patterns.append("均线多头排列(MA5>MA10>MA20)")
    elif tech.ma_alignment == "CONVERGING":
        patterns.append("均线粘合蓄势")
    elif tech.ma_alignment == "BEAR_ALIGNED":
        patterns.append("均线空头压制(MA5<MA10<MA20)")

    hammers = 0
    shooting_stars = 0
    dojis = 0
    breakout_bulls = 0
    shrink_pullbacks = 0
    engulfing_bulls = 0
    high_vol_dumps = 0
    ma_defenses = 0
    non_flat_bars = 0

    up_vols: list[float] = []
    dn_vols: list[float] = []
    body_ratios: list[float] = []

    for i, b in enumerate(recent):
        o, h, l, c, v = float(b.open), float(b.high), float(b.low), float(b.close), float(b.volume_lots)
        rng = max(0.0, h - l)
        if rng > 0.001 * max(1.0, o):
            non_flat_bars += 1
        body = abs(c - o)
        upper_sh = max(0.0, h - max(o, c))
        lower_sh = max(0.0, min(o, c) - l)
        prev_c = float(recent[i - 1].close) if i > 0 else o
        ret = (c - prev_c) / max(0.01, prev_c)
        v_rel = v / max(1.0, tech.vol_ma20)

        if rng > 1e-6:
            body_ratios.append(body / rng)
            if lower_sh >= max(body * 1.35, rng * 0.42) and upper_sh <= rng * 0.30:
                hammers += 1
            if upper_sh >= max(body * 1.35, rng * 0.42) and lower_sh <= rng * 0.30:
                shooting_stars += 1
            if body <= rng * 0.24:
                dojis += 1
        if ret >= 0.018 and v_rel >= 1.25 and c > o:
            breakout_bulls += 1
        if -0.025 <= ret <= 0.004 and 0.0 < v_rel <= 0.85:
            shrink_pullbacks += 1
        if ret <= -0.015 and c < o and v_rel >= 1.25:
            high_vol_dumps += 1
        if i > 0:
            po, pc_prev = float(recent[i - 1].open), float(recent[i - 1].close)
            if pc_prev < po and c > o and c >= po and o <= pc_prev:
                engulfing_bulls += 1
        # Check MA5 close defense on bars where intraday low pierced below rolling MA5 but close reclaimed MA5
        abs_idx = len(bars) - len(recent) + i
        if abs_idx >= 5:
            ma5_i = sum(float(x.close) for x in bars[abs_idx - 4 : abs_idx + 1]) / 5.0
            if l < ma5_i * 0.998 and c >= ma5_i * 0.999:
                ma_defenses += 1

        if v > 0:
            if ret >= 0.006:
                up_vols.append(v)
            elif ret <= -0.006:
                dn_vols.append(v)

    if hammers >= 1:
        patterns.append(f"金针探底/下影承接({hammers}次)")
    if shooting_stars >= 1:
        patterns.append(f"仙人指路/试盘长上影({shooting_stars}次)")
    if dojis >= 1:
        patterns.append(f"缩量十字星蓄势({dojis}次)")
    if breakout_bulls >= 1:
        patterns.append(f"放量突破阳线({breakout_bulls}次)")
    if shrink_pullbacks >= 1:
        patterns.append(f"缩量回踩确认({shrink_pullbacks}次)")
    if engulfing_bulls >= 1:
        patterns.append(f"阳包阴反包({engulfing_bulls}次)")
    if ma_defenses >= 1:
        patterns.append(f"精准踩MA5尾盘护盘({ma_defenses}次)")
    if high_vol_dumps >= 1:
        patterns.append(f"高位放量派发阴线({high_vol_dumps}次)")
    if tech.active_up_gap_lo > 0 and tech.active_gap_age <= 5:
        patterns.append(f"向上跳空护缺口(¥{tech.active_up_gap_lo:.2f}未补)")
    if tech.macd_signal == "GOLDEN_CROSS":
        patterns.append("MACD金叉启动")
    elif tech.macd_signal == "REFUSE_DEATH_CROSS":
        patterns.append("MACD零轴上拒绝死叉")
    elif tech.macd_signal == "TOP_DIVERGENCE":
        patterns.append("MACD高位顶背离")
    elif tech.macd_signal == "BOTTOM_DIVERGENCE":
        patterns.append("MACD低位底背离")
    if 0.0 < tech.boll_bandwidth_pct <= 9.5:
        patterns.append(f"布林带极致收口({tech.boll_bandwidth_pct:.1f}%)")
    # Detect Double Bottom / W-Bottom structural defense (two distinct lows within 1.8% separated by >=3 bars)
    if len(recent) >= 7:
        lows_r = [float(b.low) for b in recent]
        min_l = min(lows_r)
        near_idxs = [idx for idx, lv in enumerate(lows_r) if lv <= min_l * 1.018]
        if len(near_idxs) >= 2 and (near_idxs[-1] - near_idxs[0]) >= 3 and float(recent[-1].close) > min_l * 1.01:
            patterns.append("缩量W底/双底企稳")
    if tech.consecutive_up_days >= 3:
        patterns.append(f"连阳推升({tech.consecutive_up_days}连阳)")

    # Craftsmanship score (0..100)
    # 1. Non-flat healthy bars (25%)
    active_sc = min(100.0, (non_flat_bars / max(1, len(recent))) * 100.0)
    # 2. Candlestick morphological richness (30%): mix of shadows, dojis, solid bars
    morph_hits = (
        (1 if hammers >= 1 else 0)
        + (1 if shooting_stars >= 1 else 0)
        + (1 if dojis >= 1 else 0)
        + (1 if (breakout_bulls >= 1 or high_vol_dumps >= 1) else 0)
        + (1 if (shrink_pullbacks >= 1 or ma_defenses >= 1) else 0)
    )
    morph_sc = min(100.0, 30.0 + morph_hits * 15.0)
    # 3. Volume-price coordination (25%): up/breakout vol vs pullback vol contrast & non-flat volume dispersion
    vol_list = [float(b.volume_lots) for b in recent if float(b.volume_lots) > 0]
    if len(vol_list) >= 4:
        v_ratio_hi_lo = max(vol_list) / max(1.0, min(vol_list))
        vol_disp_sc = min(100.0, 35.0 + min(65.0, math.log(max(1.0, v_ratio_hi_lo)) * 42.0))
    else:
        vol_disp_sc = 50.0
    if up_vols and dn_vols:
        up_avg = sum(up_vols) / len(up_vols)
        dn_avg = sum(dn_vols) / len(dn_vols)
        vp_ratio = up_avg / max(1.0, dn_avg)
    else:
        vp_ratio = 1.0
    # 4. Technical structure coherence (20%)
    struct_sc = min(100.0, 45.0 + (25.0 if tech.ma_alignment != "MIXED" else 10.0) + min(30.0, ma_defenses * 12.0 + shrink_pullbacks * 8.0))

    total_sc = round(0.25 * active_sc + 0.30 * morph_sc + 0.25 * vol_disp_sc + 0.20 * struct_sc, 1)
    metrics = {
        "non_flat_pct": round((non_flat_bars / max(1, len(recent))) * 100.0, 1),
        "hammers": float(hammers),
        "shooting_stars": float(shooting_stars),
        "dojis": float(dojis),
        "breakout_bulls": float(breakout_bulls),
        "shrink_pullbacks": float(shrink_pullbacks),
        "ma_defenses": float(ma_defenses),
        "up_to_down_vol_ratio": round(vp_ratio, 2),
    }
    return patterns, total_sc, metrics


class MainForceKlineCampaign:
    """
    Universal All-Stock Multi-Day Main-Force K-Line Crafting Engine (全股票多日主力画线/坐庄周期引擎):
    Operates on EVERY stock (MICRO / SMALL / MID / MEGA across MAIN / ST / CHINEXT / STAR / BSE),
    maintaining persistent multi-day campaign phases, cost basis, moving-average awareness (MA5/10/20/60),
    and daily K-line painting scripts (opening gap, morning shakeout/probe, volume contraction/expansion,
    and 14:25-14:57 closing-bell MA defense).
    """

    def __init__(
        self,
        symbol: str,
        cap_tier: str,
        limit_pct: float,
        initial_price: float,
        rng: random.Random,
    ) -> None:
        self.symbol = symbol
        self.cap_tier = cap_tier
        self.limit_pct = max(0.05, float(limit_pct))
        self.rng = rng

        # Tier-specific realistic daily move scale & main-force campaign targets
        self.stage: str = "BOX_ACCUMULATION"
        self.day_in_stage: int = 1
        self.stage_duration: int = 4
        self.total_campaign_days: int = 1
        self.main_force_cost: float = max(0.05, float(initial_price))
        self.box_low: float = round_price(self.main_force_cost * 0.96)
        self.box_high: float = round_price(self.main_force_cost * 1.04)
        self.technicals: DailyTechnicals = DailyTechnicals(last_close=self.main_force_cost)
        self.today_script: DailyKlineScript = DailyKlineScript()
        self.closing_defense_triggered: bool = False
        self.user_position_adv_pct: float = 0.0
        self.counterplay_mode: str = "NONE"
        self.counterplay_note: str = ""
        self.campaign_notes: list[str] = []

        self._init_stage_from_technicals(self.technicals, is_bootstrap=True)
        self.plan_today_script(prev_day_board_outcome="NORMAL")

    def _tier_amp_scale(self) -> tuple[float, float, float]:
        """Return (typical_day_move, max_normal_day_move, profit_target_pct) calibrated per cap tier & board."""
        board_boost = 1.28 if self.limit_pct >= 0.18 else (0.85 if self.limit_pct <= 0.06 else 1.0)
        if self.cap_tier == "MEGA":
            return (0.011 * board_boost, min(self.limit_pct * 0.55, 0.036 * board_boost), 0.10 * board_boost)
        if self.cap_tier == "MID":
            return (0.018 * board_boost, min(self.limit_pct * 0.72, 0.055 * board_boost), 0.16 * board_boost)
        if self.cap_tier == "SMALL":
            return (0.026 * board_boost, min(self.limit_pct * 0.92, 0.082 * board_boost), 0.24 * board_boost)
        # MICRO / active small-cap dragon
        return (0.032 * board_boost, min(self.limit_pct * 0.98, 0.098 * board_boost), 0.30 * board_boost)

    def sync_from_history(self, bars: list[KlineBar], cap_tier: Optional[str] = None, prev_day_board_outcome: str = "NORMAL") -> None:
        """Align campaign phase, cost basis, and technical box directly to the stock's real historical daily K-lines."""
        if cap_tier:
            self.cap_tier = cap_tier
        if not bars:
            return
        self.technicals = compute_daily_technicals(bars, fallback_price=self.main_force_cost)
        self._init_stage_from_technicals(self.technicals, is_bootstrap=False)
        self.plan_today_script(prev_day_board_outcome=prev_day_board_outcome)

    def force_stage(self, stage: str, prev_day_board_outcome: str = "NORMAL") -> None:
        """Director sandbox hook: transition this stock's Main-Force campaign straight into any of the 6 A-share stages."""
        st = str(stage or "").strip().upper()
        if st not in CAMPAIGN_STAGE_LABELS:
            raise ValueError(f"不支持的主力周期阶段：{stage}（可选：{', '.join(CAMPAIGN_STAGE_LABELS.keys())}）")
        self.stage = st
        self.day_in_stage = 1
        self.stage_duration = {
            "BOX_ACCUMULATION": 6,
            "GOLDEN_PIT_SHAKEOUT": 4,
            "BREAKOUT_RETEST": 4,
            "TREND_MARKUP": 7,
            "HIGH_DISTRIBUTION": 5,
            "DOWNTREND_REPAIR": 6,
        }.get(st, 5)
        self.closing_defense_triggered = False
        self.plan_today_script(prev_day_board_outcome=prev_day_board_outcome)
        self.campaign_notes.insert(0, f"🎬 主力导演台切换阶段 → {CAMPAIGN_STAGE_LABELS[st]}（今日剧本：{self.today_script.script_cn}）")
        self.campaign_notes = self.campaign_notes[:12]

    def _init_stage_from_technicals(self, tech: DailyTechnicals, is_bootstrap: bool = False) -> None:
        lc = max(0.05, tech.last_close)
        self.box_high = max(tech.box_high_20d, round_price(lc * 1.025))
        self.box_low = min(tech.box_low_20d, round_price(lc * 0.975))
        pos_in_box = (lc - self.box_low) / max(0.01, self.box_high - self.box_low)
        _, _, prof_tgt = self._tier_amp_scale()

        if is_bootstrap:
            # Deterministic yet diverse initial stage per stock so the market isn't lockstep-identical!
            h = sum(ord(c) * (idx + 3) for idx, c in enumerate(self.symbol)) % 100
            if h < 30:
                self.stage = "BOX_ACCUMULATION"
                self.stage_duration = 3 + (h % 3)
            elif h < 50:
                self.stage = "BREAKOUT_RETEST"
                self.stage_duration = 3
            elif h < 76:
                self.stage = "TREND_MARKUP"
                self.stage_duration = 4 + (h % 3)
            elif h < 90:
                self.stage = "GOLDEN_PIT_SHAKEOUT"
                self.stage_duration = 2
            else:
                self.stage = "HIGH_DISTRIBUTION"
                self.stage_duration = 3
            self.main_force_cost = round_price(lc * (0.94 if self.stage in ("TREND_MARKUP", "HIGH_DISTRIBUTION") else 0.99))
            self.day_in_stage = 1
            return

        # Infer authentic live campaign stage across ALL 6 A-share Main-Force phases from real historical MA, MACD & 20-day box!
        h_stag = sum(ord(c) * (idx + 7) for idx, c in enumerate(self.symbol))
        if tech.ma_alignment == "BULL_ALIGNED":
            if (pos_in_box >= 0.85 and (lc - tech.ma20) / max(0.01, tech.ma20) >= prof_tgt * 0.65) or tech.macd_signal == "TOP_DIVERGENCE":
                self.stage = "HIGH_DISTRIBUTION"
                self.stage_duration = self.rng.randint(3, 5)
            elif pos_in_box >= 0.60:
                self.stage = "TREND_MARKUP"
                self.stage_duration = self.rng.randint(4, 7)
            else:
                self.stage = "BREAKOUT_RETEST"
                self.stage_duration = self.rng.randint(2, 4)
            self.main_force_cost = round_price(min(tech.ma20, lc * 0.94))
        elif tech.ma_alignment == "CONVERGING":
            if pos_in_box <= 0.32 and lc < tech.ma20:
                self.stage = "GOLDEN_PIT_SHAKEOUT"
                self.stage_duration = self.rng.randint(2, 3)
            elif pos_in_box >= 0.68 and lc >= tech.ma5:
                self.stage = "BREAKOUT_RETEST"
                self.stage_duration = self.rng.randint(2, 4)
            else:
                self.stage = "BOX_ACCUMULATION"
                self.stage_duration = self.rng.randint(3, 5)
            self.main_force_cost = round_price(tech.ma20)
        elif tech.ma_alignment == "BEAR_ALIGNED":
            if pos_in_box <= 0.24 and (tech.macd_signal == "BOTTOM_DIVERGENCE" or lc >= tech.prev_open or tech.consecutive_down_days >= 2):
                self.stage = "GOLDEN_PIT_SHAKEOUT"
                self.stage_duration = self.rng.randint(2, 3)
                self.main_force_cost = round_price(lc * 1.02)
            elif pos_in_box <= 0.30:
                self.stage = "BOX_ACCUMULATION"
                self.stage_duration = self.rng.randint(3, 5)
                self.main_force_cost = round_price(lc)
            else:
                self.stage = "DOWNTREND_REPAIR"
                self.stage_duration = self.rng.randint(3, 5)
                self.main_force_cost = round_price(tech.ma20)
        else:
            if (pos_in_box >= 0.78 and lc < tech.ma5 and tech.prev_vol_lots >= tech.vol_ma20 * 1.2) or tech.macd_signal == "TOP_DIVERGENCE":
                self.stage = "HIGH_DISTRIBUTION"
                self.stage_duration = self.rng.randint(3, 5)
            elif pos_in_box >= 0.64 and lc > tech.ma10:
                self.stage = "TREND_MARKUP"
                self.stage_duration = self.rng.randint(4, 6)
            elif pos_in_box >= 0.48:
                self.stage = "BREAKOUT_RETEST"
                self.stage_duration = self.rng.randint(2, 4)
            elif pos_in_box <= 0.28 and lc < tech.ma20:
                self.stage = "GOLDEN_PIT_SHAKEOUT"
                self.stage_duration = self.rng.randint(2, 3)
            elif lc < tech.ma20 * 0.985 and tech.ma5 < tech.ma20:
                self.stage = "DOWNTREND_REPAIR"
                self.stage_duration = self.rng.randint(3, 5)
            else:
                self.stage = "BOX_ACCUMULATION"
                self.stage_duration = self.rng.randint(3, 5)
            self.main_force_cost = round_price(tech.ma20 if tech.ma20 > 0 else lc)
        # Organically stagger day_in_stage across stocks so multi-day stage transitions don't fire in artificial lockstep!
        self.day_in_stage = 1 + (h_stag % max(1, self.stage_duration - 1))

    def on_day_closed(
        self,
        closed_bar: KlineBar,
        all_daily_bars: list[KlineBar],
        cap_tier: Optional[str] = None,
        prev_day_board_outcome: str = "NORMAL",
    ) -> None:
        """Advance the multi-day main-force campaign by 1 trading day after freezing today's OHLCV bar."""
        if cap_tier:
            self.cap_tier = cap_tier
        self.technicals = compute_daily_technicals(all_daily_bars, fallback_price=closed_bar.close)
        self.total_campaign_days += 1
        self.day_in_stage += 1
        self.closing_defense_triggered = False

        lc = max(0.05, float(closed_bar.close))
        _, _, prof_tgt = self._tier_amp_scale()
        pnl = (lc - self.main_force_cost) / max(0.05, self.main_force_cost)

        # Keep cost anchor gently updated during accumulation/bottoming
        if self.stage == "BOX_ACCUMULATION":
            self.main_force_cost = round_price(0.75 * self.main_force_cost + 0.25 * lc)
            self.box_high = max(self.technicals.box_high_20d, round_price(self.main_force_cost * 1.04))
            self.box_low = min(self.technicals.box_low_20d, round_price(self.main_force_cost * 0.96))

        # Organic stage transitions driven by real A-share campaign logic & profit/technical milestones
        old_stage = self.stage
        force_dist = (self.stage == "TREND_MARKUP" and pnl >= prof_tgt * 1.15)
        if self.day_in_stage > self.stage_duration or force_dist:
            self.day_in_stage = 1
            if self.stage == "BOX_ACCUMULATION":
                if self.rng.random() < 0.55:
                    self.stage = "GOLDEN_PIT_SHAKEOUT"
                    self.stage_duration = self.rng.randint(2, 3)
                else:
                    self.stage = "BREAKOUT_RETEST"
                    self.stage_duration = self.rng.randint(2, 4)
            elif self.stage == "GOLDEN_PIT_SHAKEOUT":
                self.stage = "BREAKOUT_RETEST"
                self.stage_duration = self.rng.randint(2, 4)
            elif self.stage == "BREAKOUT_RETEST":
                r_brk = self.rng.random()
                if r_brk < 0.68:
                    self.stage = "TREND_MARKUP"
                    self.stage_duration = self.rng.randint(4, 5) if self.cap_tier == "MEGA" else self.rng.randint(4, 7)
                elif r_brk < 0.82:
                    self.stage = "BOX_ACCUMULATION"
                    self.stage_duration = self.rng.randint(3, 5)
                else:
                    # Authentic A-share failed breakout -> pullback/repair phase
                    self.stage = "DOWNTREND_REPAIR"
                    self.stage_duration = self.rng.randint(4, 6)
            elif self.stage == "TREND_MARKUP":
                self.stage = "HIGH_DISTRIBUTION"
                self.stage_duration = self.rng.randint(4, 5)
            elif self.stage == "HIGH_DISTRIBUTION":
                self.stage = "DOWNTREND_REPAIR"
                self.stage_duration = self.rng.randint(5, 7)
            else:  # DOWNTREND_REPAIR -> fresh accumulation cycle!
                self.stage = "BOX_ACCUMULATION"
                self.stage_duration = self.rng.randint(4, 7)
                self.main_force_cost = round_price(lc)
                self.box_low = round_price(lc * 0.96)
                self.box_high = round_price(lc * 1.04)

        if self.stage != old_stage:
            self.campaign_notes.insert(
                0,
                f"D{self.total_campaign_days} 阶段切换：{CAMPAIGN_STAGE_LABELS[old_stage]} → {CAMPAIGN_STAGE_LABELS[self.stage]} (成本¥{self.main_force_cost:.2f}, 浮盈{pnl * 100:+.1f}%)",
            )
            self.campaign_notes = self.campaign_notes[:12]

        self.plan_today_script(prev_day_board_outcome=prev_day_board_outcome)

    def plan_today_script(self, prev_day_board_outcome: str = "NORMAL") -> DailyKlineScript:
        """Design today's authentic intraday K-line blueprint directly from campaign stage + MA5/10/20 + yesterday's close."""
        typ, max_m, _ = self._tier_amp_scale()
        tech = self.technicals
        lc = max(0.05, tech.last_close)
        ma5 = tech.ma5 if tech.ma5 > 0 else lc
        ma10 = tech.ma10 if tech.ma10 > 0 else lc
        ma20 = tech.ma20 if tech.ma20 > 0 else lc
        # Blend historical ATR with tier typical move so each stock keeps its authentic volatility DNA
        amp = max(typ * 0.72, min(max_m * 0.85, 0.55 * typ + 0.45 * tech.atr20_pct))

        def _cap(x: float) -> float:
            return round(max(-max_m, min(max_m, x)), 5)

        sc_type = "SHRINK_DOJI_CONSOLIDATE"
        setup_type = "NONE"
        open_gap = 0.0
        am_t = 0.0
        mid_t = 0.0
        cl_t = 0.0
        vol_s = 1.0
        def_ma = 0.0
        def_lbl = ""
        sh_bias = "BALANCED"
        exact_lo_floor = 0.0
        exact_hi_probe = 0.0
        engulf_floor = 0.0
        neck = tech.neckline_price if tech.neckline_price > 0 else self.box_high
        sw_lo = tech.swing_low_price if tech.swing_low_price > 0 else self.box_low

        if prev_day_board_outcome == "LIMIT_UP_SEALED" and self.stage in ("BREAKOUT_RETEST", "TREND_MARKUP"):
            # Authentic post-limit-up continuation: high open + intraday divergence wash + strong close or second board!
            sc_type = "STEPPING_BULL"
            open_gap = _cap(amp * self.rng.uniform(0.65, 1.25))
            am_t = _cap(-amp * self.rng.uniform(0.35, 0.75))
            mid_t = _cap(amp * self.rng.uniform(0.15, 0.65))
            cl_t = _cap(amp * self.rng.uniform(0.55, 1.35))
            vol_s = round(self.rng.uniform(1.45, 2.25), 2)
            def_ma = ma5
            def_lbl = "MA5"
            sh_bias = "LOWER_SHADOW"

        elif self.stage == "BOX_ACCUMULATION":
            # Craft tight box consolidation: shrink dojis, lower-shadow hammers near box_low, upper-shadow tests near box_high
            r = self.rng.random()
            dist_to_lo = (lc - self.box_low) / lc
            dist_to_hi = (self.box_high - lc) / lc
            if dist_to_lo < 0.015 or r < 0.35:
                sc_type = "SHAKING_HAMMER"
                open_gap = _cap(self.rng.uniform(-0.004, 0.002))
                am_t = _cap(-amp * self.rng.uniform(0.65, 1.10))
                mid_t = _cap(-amp * self.rng.uniform(0.10, 0.30))
                cl_t = _cap(amp * self.rng.uniform(0.15, 0.55))
                vol_s = round(self.rng.uniform(0.72, 0.98), 2)
                def_ma = min(ma20, lc)
                def_lbl = "箱体下沿/MA20"
                sh_bias = "LOWER_SHADOW"
            elif dist_to_hi < 0.015 or r < 0.68:
                sc_type = "SHOOTING_STAR_TEST"
                open_gap = _cap(self.rng.uniform(-0.002, 0.005))
                am_t = _cap(amp * self.rng.uniform(0.60, 1.15))
                mid_t = _cap(amp * self.rng.uniform(-0.10, 0.15))
                cl_t = _cap(-amp * self.rng.uniform(0.15, 0.52))
                vol_s = round(self.rng.uniform(0.85, 1.18), 2)
                sh_bias = "UPPER_SHADOW"
            else:
                sc_type = "SHRINK_DOJI_CONSOLIDATE"
                open_gap = _cap(self.rng.uniform(-0.003, 0.003))
                am_t = _cap(amp * self.rng.uniform(-0.45, 0.45))
                mid_t = _cap(-am_t * 0.45)
                cl_t = _cap(amp * self.rng.uniform(-0.22, 0.20))
                vol_s = round(self.rng.uniform(0.52, 0.74), 2)
                sh_bias = "DOJI"

        elif self.stage == "GOLDEN_PIT_SHAKEOUT":
            if self.day_in_stage == 1:
                # Day 1: Deliberately crack MA10/MA20 to trigger technical stop-losses on moderate volume!
                sc_type = "PRESSURE_REBOUND_FAIL"
                open_gap = _cap(-amp * self.rng.uniform(0.10, 0.35))
                am_t = _cap(amp * self.rng.uniform(0.10, 0.35))
                mid_t = _cap(-amp * self.rng.uniform(0.45, 0.85))
                cl_t = _cap(-amp * self.rng.uniform(0.85, 1.35))
                vol_s = round(self.rng.uniform(0.88, 1.22), 2)
                sh_bias = "SOLID_BEAR"
            else:
                # Final day of pit: Textbook 金针探底长下影反转回拉收复均线!
                sc_type = "SHAKING_HAMMER"
                open_gap = _cap(-amp * self.rng.uniform(0.20, 0.55))
                am_t = _cap(-amp * self.rng.uniform(0.85, 1.45))
                mid_t = _cap(-amp * self.rng.uniform(0.05, 0.25))
                cl_t = _cap(amp * self.rng.uniform(0.55, 1.15))
                vol_s = round(self.rng.uniform(1.15, 1.65), 2)
                def_ma = ma20
                def_lbl = "MA20收复位"
                sh_bias = "LOWER_SHADOW"

        elif self.stage == "BREAKOUT_RETEST":
            if self.day_in_stage == 1:
                # Day 1: Textbook 放量突破箱体大阳线!
                sc_type = "VOLUME_BREAKOUT"
                open_gap = _cap(amp * self.rng.uniform(0.10, 0.45))
                am_t = _cap(amp * self.rng.uniform(0.45, 0.90))
                mid_t = _cap(amp * self.rng.uniform(0.75, 1.25))
                cl_t = _cap(amp * self.rng.uniform(1.25, 1.95))
                vol_s = round(self.rng.uniform(1.65, 2.55), 2)
                def_ma = ma5
                def_lbl = "突破箱体上沿"
                sh_bias = "SOLID_BULL"
            elif self.day_in_stage == 2:
                # Day 2: Textbook 缩量回踩不破 MA5 / 箱体上沿 (authentic slight negative washout candle after breakout!)
                sc_type = "MA_DEFENSE_CLOSE"
                open_gap = _cap(amp * self.rng.uniform(-0.12, 0.22))
                am_t = _cap(-amp * self.rng.uniform(0.60, 1.00))
                mid_t = _cap(-amp * self.rng.uniform(0.30, 0.60))
                if tech.consecutive_up_days >= 2:
                    cl_t = _cap(-max(amp * self.rng.uniform(0.22, 0.55), open_gap + amp * 0.20))
                else:
                    cl_t = _cap(amp * self.rng.uniform(-0.35, 0.15))
                vol_s = round(self.rng.uniform(0.55, 0.78), 2)
                def_ma = ma5
                def_lbl = "MA5回踩支撑"
                sh_bias = "LOWER_SHADOW"
            else:
                # Day 3: 仙人指路试盘 or 缩量十字星蓄势 ready to launch markup!
                if self.rng.random() < 0.55:
                    sc_type = "SHOOTING_STAR_TEST"
                    open_gap = _cap(amp * self.rng.uniform(0.0, 0.25))
                    am_t = _cap(amp * self.rng.uniform(0.85, 1.40))
                    mid_t = _cap(amp * self.rng.uniform(0.20, 0.45))
                    cl_t = _cap(amp * self.rng.uniform(0.15, 0.50))
                    vol_s = round(self.rng.uniform(0.90, 1.28), 2)
                    def_ma = ma5
                    def_lbl = "MA5"
                    sh_bias = "UPPER_SHADOW"
                else:
                    sc_type = "SHRINK_DOJI_CONSOLIDATE"
                    open_gap = _cap(self.rng.uniform(-0.002, 0.003))
                    am_t = _cap(-amp * self.rng.uniform(0.35, 0.65))
                    mid_t = _cap(amp * self.rng.uniform(0.10, 0.35))
                    cl_t = _cap(amp * self.rng.uniform(0.05, 0.30))
                    vol_s = round(self.rng.uniform(0.56, 0.76), 2)
                    def_ma = ma5
                    def_lbl = "MA5"
                    sh_bias = "DOJI"

        elif self.stage == "TREND_MARKUP":
            # Classic A-share 沿5日线主升画线: 进二退一/进三退一, 缩量洗盘阴线回踩MA5空中加油, 尾盘精准守MA5!
            if tech.consecutive_up_days >= 3 or (self.day_in_stage % 3 == 0):
                # Healthy 1-day 缩量回踩 MA5 空中加油洗盘小阴线 + 尾盘护盘收长下影 (sets up next-day 阳包阴反包!)
                sc_type = "MA_DEFENSE_CLOSE"
                open_gap = _cap(amp * self.rng.uniform(-0.10, 0.25))
                am_t = _cap(-amp * self.rng.uniform(0.65, 1.15))
                mid_t = _cap(-amp * self.rng.uniform(0.30, 0.65))
                # Pull close genuinely slightly red vs prev_close (-0.22*amp..-0.65*amp) while defending above MA5/MA10!
                target_net_dn = -amp * self.rng.uniform(0.25, 0.68)
                cl_t = _cap(min(-0.002, target_net_dn - open_gap))
                vol_s = round(self.rng.uniform(0.58, 0.80), 2)
                def_ma = ma5
                def_lbl = "MA5生命线"
                sh_bias = "LOWER_SHADOW"
            elif self.day_in_stage == 1 or self.rng.random() < 0.38:
                # Strong 放量阳线加速 (or 阳包阴反包!)
                sc_type = "VOLUME_BREAKOUT"
                open_gap = _cap(amp * self.rng.uniform(0.05, 0.40))
                am_t = _cap(amp * self.rng.uniform(0.30, 0.75))
                mid_t = _cap(amp * self.rng.uniform(0.65, 1.15))
                cl_t = _cap(amp * self.rng.uniform(1.05, 1.75))
                vol_s = round(self.rng.uniform(1.38, 2.20), 2)
                def_ma = ma5
                def_lbl = "MA5"
                sh_bias = "SOLID_BULL"
            else:
                # Disciplined 沿5日线碎步小阳推升
                sc_type = "STEPPING_BULL"
                open_gap = _cap(amp * self.rng.uniform(-0.12, 0.18))
                am_t = _cap(-amp * self.rng.uniform(0.15, 0.45))
                mid_t = _cap(amp * self.rng.uniform(0.20, 0.55))
                cl_t = _cap(amp * (self.rng.uniform(0.42, 0.85) if self.cap_tier == "MEGA" else self.rng.uniform(0.50, 1.05)))
                vol_s = round(self.rng.uniform(1.02, 1.38), 2)
                def_ma = ma5
                def_lbl = "MA5"
                sh_bias = "SOLID_BULL"

        elif self.stage == "HIGH_DISTRIBUTION":
            # Classic A-share 高位诱多做头派发: 高开冲高放量避雷针 / 高开低走阴包阳 / 放量破位中阴线!
            if self.day_in_stage == 1:
                sc_type = "SHOOTING_STAR_TEST"
                open_gap = _cap(amp * self.rng.uniform(0.15, 0.50))
                am_t = _cap(amp * self.rng.uniform(0.75, 1.30))
                mid_t = _cap(amp * self.rng.uniform(-0.15, 0.15))
                cl_t = _cap(-amp * self.rng.uniform(0.25, 0.72))
                vol_s = round(self.rng.uniform(1.45, 2.30), 2)
                sh_bias = "UPPER_SHADOW"
            elif self.day_in_stage == 2:
                sc_type = "HIGH_OPEN_DUMP"
                open_gap = _cap(amp * self.rng.uniform(0.08, 0.40))
                am_t = _cap(amp * self.rng.uniform(0.20, 0.55))
                mid_t = _cap(-amp * self.rng.uniform(0.45, 0.90))
                cl_t = _cap(-amp * self.rng.uniform(0.95, 1.65))
                vol_s = round(self.rng.uniform(1.45, 2.25), 2)
                sh_bias = "SOLID_BEAR"
            else:
                # Breakdown day after double-top / high-volume stall (平开/低开放量中阴破位!)
                sc_type = "PRESSURE_REBOUND_FAIL"
                open_gap = _cap(amp * self.rng.uniform(-0.35, 0.12))
                am_t = _cap(amp * self.rng.uniform(0.15, 0.45))
                mid_t = _cap(-amp * self.rng.uniform(0.45, 0.90))
                cl_t = _cap(-amp * self.rng.uniform(0.88, 1.50))
                vol_s = round(self.rng.uniform(1.20, 1.85), 2)
                sh_bias = "SOLID_BEAR"

        else:  # DOWNTREND_REPAIR
            if self.day_in_stage >= self.stage_duration:
                # Final day of repair: 地量企稳十字星 / 下影止跌阳线信号
                sc_type = "SHAKING_HAMMER"
                open_gap = _cap(-amp * self.rng.uniform(0.15, 0.40))
                am_t = _cap(-amp * self.rng.uniform(0.55, 0.95))
                mid_t = _cap(-amp * self.rng.uniform(0.05, 0.20))
                cl_t = _cap(amp * self.rng.uniform(0.35, 0.78))
                vol_s = round(self.rng.uniform(0.55, 0.78), 2)
                sh_bias = "LOWER_SHADOW"
            elif self.day_in_stage % 3 == 0:
                # Authentic A-share "跌三弹一" shrink-volume weak rebound candle (recovers modestly under MA10)
                sc_type = "SHAKING_HAMMER"
                open_gap = _cap(-amp * self.rng.uniform(0.15, 0.42))
                am_t = _cap(-amp * self.rng.uniform(0.25, 0.60))
                mid_t = _cap(amp * self.rng.uniform(0.20, 0.48))
                cl_t = _cap(amp * self.rng.uniform(0.42, 0.88))
                vol_s = round(self.rng.uniform(0.62, 0.88), 2)
                sh_bias = "LOWER_SHADOW"
            elif self.day_in_stage % 2 == 0:
                # Rebound into MA5/MA10 resistance and get rejected (反抽均线受阻长上影中阴线!)
                sc_type = "PRESSURE_REBOUND_FAIL"
                open_gap = _cap(amp * self.rng.uniform(-0.18, 0.15))
                ma_cap_rel = max(0.005, min(amp * 1.05, (max(ma5, ma10) - lc) / lc))
                am_t = _cap(ma_cap_rel)
                mid_t = _cap(-amp * self.rng.uniform(0.35, 0.75))
                cl_t = _cap(-amp * self.rng.uniform(0.80, 1.38))
                vol_s = round(self.rng.uniform(0.75, 1.12), 2)
                sh_bias = "UPPER_SHADOW"
            else:
                sc_type = "SHRINK_DOJI_CONSOLIDATE"
                open_gap = _cap(-amp * self.rng.uniform(0.10, 0.30))
                am_t = _cap(-amp * self.rng.uniform(0.45, 0.80))
                mid_t = _cap(-amp * self.rng.uniform(0.25, 0.55))
                cl_t = _cap(-amp * self.rng.uniform(0.58, 1.08))
                vol_s = round(self.rng.uniform(0.60, 0.85), 2)
                sh_bias = "SOLID_BEAR"

        self.today_script = DailyKlineScript(
            script_type=sc_type,
            script_cn=SCRIPT_TYPE_LABELS[sc_type],
            setup_type=setup_type,
            setup_cn=MULTI_BAR_SETUP_LABELS.get(setup_type, "常规周期推进"),
            open_gap_pct=open_gap,
            am_target_pct=am_t,
            midday_target_pct=mid_t,
            close_target_pct=cl_t,
            vol_scale=vol_s,
            closing_defense_ma=round(def_ma, 4),
            closing_defense_label=def_lbl,
            expected_shadow_bias=sh_bias,
            exact_low_floor=round(exact_lo_floor, 4),
            exact_high_probe=round(exact_hi_probe, 4),
            engulf_close_floor=round(engulf_floor, 4),
        )
        # Overlay Grandmaster Multi-Bar Structural Setups (阳包阴反包 / 护缺口 / 回踩颈线 / 假突破诱多 / W底企稳 / 龙回头二波)!
        self._apply_grandmaster_setup_overlay(tech=tech, amp=amp, max_m=max_m, neck=neck, sw_lo=sw_lo)

        # Authentic A-Share "进三退一 / 跌久弱反抽" Streak Exhaustion Regulator (guards BOTH close-to-close AND visual
        # red/green candle body streaks so multi-day runs never print robotic 6-10 day staircases, while keeping multi-board limit-ups free!):
        sc = self.today_script
        if prev_day_board_outcome != "LIMIT_UP_SEALED":
            if (tech.consecutive_up_days >= 4 or tech.consecutive_bull_candles >= 4) and (
                sc.close_target_pct >= -0.008 or (sc.close_target_pct - sc.open_gap_pct) >= -0.008
            ):
                og = _cap(amp * self.rng.uniform(0.08, 0.30))
                min_dn = max(0.015, amp * self.rng.uniform(0.68, 1.10))
                sc.script_type = "MA_DEFENSE_CLOSE"
                sc.script_cn = SCRIPT_TYPE_LABELS["MA_DEFENSE_CLOSE"]
                sc.open_gap_pct = og
                sc.am_target_pct = _cap(-max(0.014, amp * self.rng.uniform(0.75, 1.25)))
                sc.midday_target_pct = _cap(-max(0.009, amp * self.rng.uniform(0.40, 0.78)))
                sc.close_target_pct = _cap(-(min_dn + max(0.0, og)))
                sc.vol_scale = round(self.rng.uniform(0.58, 0.80), 2)
                # Only defend MA5/MA10 if it sits cleanly below today's open so defense never flips washout back into a red candle!
                est_open = lc * (1.0 + og)
                cand_ma = ma5 if (ma5 > 0 and ma5 < est_open * 0.993) else (ma10 if (ma10 > 0 and ma10 < est_open * 0.993) else 0.0)
                sc.closing_defense_ma = round(cand_ma, 4)
                sc.closing_defense_label = "MA5/10洗盘守线" if cand_ma > 0 else "连阳获利回吐洗盘"
                sc.expected_shadow_bias = "LOWER_SHADOW"
                sc.engulf_close_floor = 0.0
            elif (tech.consecutive_down_days >= 4 or tech.consecutive_bear_candles >= 4) and (
                sc.close_target_pct <= 0.008 or (sc.close_target_pct - sc.open_gap_pct) <= 0.008
            ):
                og = _cap(-amp * self.rng.uniform(0.08, 0.30))
                min_up = max(0.015, amp * self.rng.uniform(0.68, 1.10))
                sc.script_type = "SHAKING_HAMMER"
                sc.script_cn = SCRIPT_TYPE_LABELS["SHAKING_HAMMER"]
                sc.open_gap_pct = og
                sc.am_target_pct = _cap(-max(0.008, amp * self.rng.uniform(0.45, 0.90)))
                sc.midday_target_pct = _cap(max(0.006, amp * self.rng.uniform(0.22, 0.50)))
                sc.close_target_pct = _cap(min_up + max(0.0, -og))
                sc.vol_scale = round(self.rng.uniform(0.62, 0.88), 2)
                sc.closing_defense_ma = 0.0
                sc.expected_shadow_bias = "LOWER_SHADOW"

        return self.today_script

    def _apply_grandmaster_setup_overlay(
        self,
        tech: DailyTechnicals,
        amp: float,
        max_m: float,
        neck: float,
        sw_lo: float,
    ) -> None:
        """Apply authentic A-share multi-bar technical setups on top of today's campaign script."""
        sc = self.today_script
        lc = max(0.05, tech.last_close)

        # 1. Active Breakaway Up-Gap Defense (突破跳空缺口三日不补加速!)
        if (
            tech.active_up_gap_lo > 0
            and tech.active_gap_age <= 3
            and self.stage in ("BREAKOUT_RETEST", "TREND_MARKUP")
        ):
            sc.setup_type = "GAP_DEFENSE_RUN"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["GAP_DEFENSE_RUN"]
            sc.exact_low_floor = round(tech.active_up_gap_lo * 1.001, 4)
            sc.closing_defense_ma = max(sc.closing_defense_ma, tech.active_up_gap_hi)
            sc.closing_defense_label = f"跳空缺口上沿¥{tech.active_up_gap_hi:.2f}"
            return

        # 2. High-Distribution Exhaustion Gap Fill (高位竭尽缺口砸穿回补见顶!)
        if tech.active_up_gap_lo > 0 and tech.active_gap_age <= 3 and self.stage == "HIGH_DISTRIBUTION":
            sc.setup_type = "EXHAUSTION_GAP_FILL"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["EXHAUSTION_GAP_FILL"]
            fill_rel = max(-max_m, min(-0.008, (tech.active_up_gap_lo * 0.996 - lc) / lc))
            sc.close_target_pct = min(sc.close_target_pct, fill_rel)
            sc.vol_scale = max(sc.vol_scale, 1.75)
            return

        # 3. Neckline Fakeout Trap (高位假突破前高颈线诱多!)
        if (
            self.stage == "HIGH_DISTRIBUTION"
            and neck > lc * 0.992
            and (neck - lc) / lc <= max(0.04, amp * 1.8)
            and sc.script_type == "SHOOTING_STAR_TEST"
        ):
            sc.setup_type = "NECKLINE_FAKEOUT"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["NECKLINE_FAKEOUT"]
            sc.exact_high_probe = round(neck * self.rng.uniform(1.006, 1.018), 4)
            sc.close_target_pct = min(sc.close_target_pct, max(-max_m, (neck * 0.992 - lc) / lc))
            return

        # 4. Exact Neckline Retest Bounce (放量突破后缩量精准回踩颈线不破!)
        if (
            self.stage == "BREAKOUT_RETEST"
            and self.day_in_stage == 2
            and lc >= neck * 0.995
            and (lc - neck) / lc <= max(0.045, amp * 2.0)
        ):
            sc.setup_type = "NECKLINE_RETEST_BOUNCE"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["NECKLINE_RETEST_BOUNCE"]
            sc.exact_low_floor = round(neck * 0.998, 4)
            sc.closing_defense_ma = max(sc.closing_defense_ma, neck)
            sc.closing_defense_label = f"颈线支撑位¥{neck:.2f}"
            sc.vol_scale = min(sc.vol_scale, 0.72)
            return

        # 5. Bullish Engulfing / Dragon Second Wave Reversal (缩量阴洗盘后放量阳包阴反包 / 龙回头二波!)
        if (
            tech.prev_was_red_washout
            and self.stage in ("TREND_MARKUP", "BREAKOUT_RETEST", "GOLDEN_PIT_SHAKEOUT")
            and sc.script_type in ("VOLUME_BREAKOUT", "STEPPING_BULL", "SHAKING_HAMMER")
            and tech.prev_open > lc
            and (tech.prev_open - lc) / lc <= max_m * 0.85
            and self.rng.random() < 0.68
        ):
            is_dragon = self.cap_tier in ("MICRO", "SMALL") and self.stage == "TREND_MARKUP"
            sc.setup_type = "DRAGON_SECOND_WAVE" if is_dragon else "ENGULFING_REVERSAL"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS[sc.setup_type]
            sc.open_gap_pct = min(sc.open_gap_pct, self.rng.uniform(-0.004, 0.001))
            sc.engulf_close_floor = round(tech.prev_open * self.rng.uniform(1.003, 1.012), 4)
            sc.close_target_pct = max(sc.close_target_pct, min(max_m, (sc.engulf_close_floor - lc) / lc))
            sc.vol_scale = max(sc.vol_scale, round(self.rng.uniform(1.55, 2.35), 2))
            sc.expected_shadow_bias = "SOLID_BULL"
            return

        # 6. MACD Above-Zero Refuse-Death-Cross (将死未死·空中加油拉起保金叉!)
        if tech.macd_signal == "REFUSE_DEATH_CROSS" and self.stage in ("TREND_MARKUP", "BREAKOUT_RETEST"):
            sc.setup_type = "MACD_REFUSE_DEATH_CROSS"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["MACD_REFUSE_DEATH_CROSS"]
            sc.script_type = "VOLUME_BREAKOUT"
            sc.script_cn = SCRIPT_TYPE_LABELS["VOLUME_BREAKOUT"]
            sc.close_target_pct = max(sc.close_target_pct, min(max_m, amp * self.rng.uniform(0.85, 1.45)))
            sc.vol_scale = max(sc.vol_scale, round(self.rng.uniform(1.45, 2.10), 2))
            sc.expected_shadow_bias = "SOLID_BULL"
            return

        # 7. Bollinger Band Squeeze Explosive Breakout (布林带极致收口后放量突破上轨开口加速!)
        if (
            0.0 < tech.boll_bandwidth_pct <= 9.5
            and self.stage in ("BOX_ACCUMULATION", "BREAKOUT_RETEST")
            and self.day_in_stage >= max(2, self.stage_duration - 1)
            and tech.boll_upper > lc
        ):
            sc.setup_type = "BOLL_SQUEEZE_BREAKOUT"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["BOLL_SQUEEZE_BREAKOUT"]
            sc.script_type = "VOLUME_BREAKOUT"
            sc.script_cn = SCRIPT_TYPE_LABELS["VOLUME_BREAKOUT"]
            up_break = (tech.boll_upper * 1.006 - lc) / lc
            sc.close_target_pct = max(sc.close_target_pct, min(max_m, max(amp * 0.9, up_break)))
            sc.vol_scale = max(sc.vol_scale, round(self.rng.uniform(1.75, 2.65), 2))
            sc.expected_shadow_bias = "SOLID_BULL"
            return

        # 8. MACD Top Divergence Dump / Bottom Divergence Reversal
        if tech.macd_signal == "TOP_DIVERGENCE" and self.stage == "HIGH_DISTRIBUTION":
            sc.setup_type = "MACD_TOP_DIV_DUMP"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["MACD_TOP_DIV_DUMP"]
            sc.script_type = "HIGH_OPEN_DUMP"
            sc.script_cn = SCRIPT_TYPE_LABELS["HIGH_OPEN_DUMP"]
            sc.close_target_pct = min(sc.close_target_pct, -min(max_m, amp * self.rng.uniform(0.95, 1.55)))
            sc.vol_scale = max(sc.vol_scale, round(self.rng.uniform(1.65, 2.35), 2))
            sc.expected_shadow_bias = "SOLID_BEAR"
            return

        if tech.macd_signal == "BOTTOM_DIVERGENCE" and self.stage in ("DOWNTREND_REPAIR", "BOX_ACCUMULATION"):
            sc.setup_type = "MACD_BOTTOM_DIV_REVERSAL"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["MACD_BOTTOM_DIV_REVERSAL"]
            sc.script_type = "SHAKING_HAMMER"
            sc.script_cn = SCRIPT_TYPE_LABELS["SHAKING_HAMMER"]
            sc.am_target_pct = min(sc.am_target_pct, -min(max_m, amp * 0.85))
            sc.close_target_pct = max(sc.close_target_pct, min(max_m, amp * self.rng.uniform(0.45, 0.95)))
            sc.vol_scale = max(sc.vol_scale, round(self.rng.uniform(1.20, 1.65), 2))
            sc.expected_shadow_bias = "LOWER_SHADOW"
            return

        # 9. Double Bottom / W-Bottom Defense (回调至前低附近缩量双底不创新低企稳!)
        if (
            self.stage in ("DOWNTREND_REPAIR", "BOX_ACCUMULATION")
            and (self.stage == "BOX_ACCUMULATION" or self.day_in_stage >= max(3, self.stage_duration - 1))
            and sw_lo > 0
            and abs(lc - sw_lo) / lc <= max(0.03, amp * 1.5)
            and self.rng.random() < 0.38
        ):
            sc.setup_type = "DOUBLE_BOTTOM_W"
            sc.setup_cn = MULTI_BAR_SETUP_LABELS["DOUBLE_BOTTOM_W"]
            sc.exact_low_floor = round(sw_lo * 0.998, 4)
            sc.closing_defense_ma = max(sc.closing_defense_ma, sw_lo * 1.003)
            sc.closing_defense_label = f"W底前低铁底¥{sw_lo:.2f}"
            sc.close_target_pct = max(sc.close_target_pct, self.rng.uniform(0.002, amp * 0.55))
            sc.vol_scale = min(sc.vol_scale, 0.78)
            sc.expected_shadow_bias = "LOWER_SHADOW"

    def intraday_guidance(
        self,
        hour: int,
        minute: int,
        cur_price: float,
        open_price: float,
    ) -> tuple[float, float, bool]:
        """
        Real-time intraday main-force K-line painting guidance:
        Returns (target_price_rel_gap, vol_scale, closing_defense_active).
        - Gently guides fair_value along today's intraday blueprint waypoints:
            09:30 -> 10:15 (am_target) -> 13:30 (midday_target) -> 14:55 (close_target)
        - Activates authentic 14:25-14:57 closing-bell MA5/MA10/MA20 defense when price tests below target MA!
        """
        op = max(0.05, float(open_price))
        cp = max(0.05, float(cur_price))
        sc = self.today_script

        # Map Chinese A-share 240 trading minutes [0..240]
        if hour < 12:
            m_elapsed = max(0, min(120, (hour - 9) * 60 + (minute - 30)))
        else:
            m_elapsed = 120 + max(0, min(120, (hour - 13) * 60 + minute))

        # Piecewise-linear intraday waypoint target relative to open_price
        if m_elapsed <= 45:
            frac = m_elapsed / 45.0
            wp_pct = sc.am_target_pct * frac
        elif m_elapsed <= 150:
            frac = (m_elapsed - 45) / 105.0
            wp_pct = sc.am_target_pct + (sc.midday_target_pct - sc.am_target_pct) * frac
        else:
            frac = min(1.0, (m_elapsed - 150) / 85.0)
            wp_pct = sc.midday_target_pct + (sc.close_target_pct - sc.midday_target_pct) * frac

        target_px = op * (1.0 + wp_pct)
        closing_def = False
        if m_elapsed >= 205 and sc.closing_defense_ma > 0.0:
            # 14:25-14:57 尾盘精准画线护盘: defend daily close at or slightly above target MA!
            if cp < sc.closing_defense_ma * 1.001:
                target_px = max(target_px, sc.closing_defense_ma * 1.002)
                closing_def = True

        rel_gap = max(-0.04, min(0.04, (target_px - cp) / cp))
        return rel_gap, sc.vol_scale, closing_def

    def synthesize_session_ohlcv(
        self,
        prev_close: float,
        existing_open: Optional[float],
        existing_high: Optional[float],
        existing_low: Optional[float],
        existing_close: Optional[float],
        existing_vol_lots: int,
        base_daily_vol_lots: int,
        preserve_existing: bool = False,
    ) -> dict[str, Any]:
        """
        Realize today's full K-line bar (OHLCV + board outcome) adhering strictly to SSE/SZSE/BSE price limits
        and today's Main-Force K-Line Blueprint (while preserving any intraday H/L/O already seen if preserve_existing=True).
        """
        pc = max(0.05, float(prev_close))
        ld, lu = calc_price_limits(pc, self.limit_pct)
        sc = self.today_script

        def _clamp(p: float) -> float:
            return max(ld, min(lu, round_price(p)))

        if preserve_existing and existing_open is not None and existing_open > 0:
            op = _clamp(existing_open)
        else:
            op = _clamp(pc * (1.0 + sc.open_gap_pct + self.rng.gauss(0.0, 0.0022)))

        # Compute realistic intraday path waypoints with natural stochastic variation
        typ, _, _ = self._tier_amp_scale()
        j_am = self.rng.gauss(0.0, typ * 0.28)
        j_mid = self.rng.gauss(0.0, typ * 0.22)
        j_cl = self.rng.gauss(0.0, typ * 0.25)

        p_am = _clamp(op * (1.0 + sc.am_target_pct + j_am))
        p_mid = _clamp(op * (1.0 + sc.midday_target_pct + j_mid))
        p_cl = _clamp(op * (1.0 + sc.close_target_pct + j_cl))

        # Apply closing-bell MA defense & Grandmaster Multi-Bar Setup exact price targets!
        if sc.engulf_close_floor > 0.0 and sc.engulf_close_floor <= lu:
            p_cl = _clamp(max(p_cl, sc.engulf_close_floor))
        if sc.closing_defense_ma > 0.0 and p_cl < sc.closing_defense_ma and sc.closing_defense_ma <= lu:
            if (sc.closing_defense_ma - p_cl) / pc <= typ * 1.6:
                defended = _clamp(sc.closing_defense_ma * self.rng.uniform(1.0005, 1.0045))
                # Do not flip a deliberate washout/pullback bar (close_target <= -0.8%) into a visual red candle above open
                if sc.close_target_pct <= -0.008 and defended >= op:
                    defended = _clamp(min(defended, op - 0.01))
                p_cl = defended
                self.closing_defense_triggered = True

        # Authentic A-share profit-taking / oversold-bounce guard: prevent robotic >=6 consecutive
        # visual same-color candles (unless genuinely sealed at limit-up / limit-down!).
        if self.technicals.consecutive_bull_candles >= 5 and p_cl >= op and p_cl < lu - 0.005:
            pull = max(0.01, round_price(op * max(0.004, typ * 0.28)))
            p_cl = _clamp(op - pull)
        elif self.technicals.consecutive_bear_candles >= 5 and p_cl <= op and p_cl > ld + 0.005:
            bounce = max(0.01, round_price(op * max(0.004, typ * 0.28)))
            p_cl = _clamp(op + bounce)

        # Authentic wick extensions matching expected candlestick morphology (natural proportion, no robotic oversized needles)
        wick_hi_ext = op * typ * self.rng.uniform(0.12, 0.38)
        wick_lo_ext = op * typ * self.rng.uniform(0.12, 0.38)
        if sc.expected_shadow_bias == "LOWER_SHADOW":
            wick_lo_ext *= 1.45
            wick_hi_ext *= 0.55
        elif sc.expected_shadow_bias == "UPPER_SHADOW":
            wick_hi_ext *= 1.45
            wick_lo_ext *= 0.55
        elif sc.expected_shadow_bias == "SOLID_BULL":
            wick_hi_ext *= 0.30
        elif sc.expected_shadow_bias == "SOLID_BEAR":
            wick_lo_ext *= 0.30

        hi = _clamp(max(op, p_am, p_mid, p_cl) + wick_hi_ext)
        lo = _clamp(min(op, p_am, p_mid, p_cl) - wick_lo_ext)

        # Enforce exact structural probe / defense floors for Neckline Fakeout, Gap Defense, W-Bottom & Neckline Retest!
        if sc.exact_high_probe > 0.0 and sc.exact_high_probe <= lu:
            hi = _clamp(max(hi, sc.exact_high_probe))
        if sc.exact_low_floor > 0.0 and sc.exact_low_floor >= ld:
            lo = _clamp(max(lo, min(op, p_cl, sc.exact_low_floor)))

        if preserve_existing:
            if existing_high is not None and existing_high > 0:
                hi = _clamp(max(hi, existing_high))
            if existing_low is not None and existing_low > 0:
                lo = _clamp(min(lo, existing_low))

        hi = max(hi, op, p_cl)
        lo = min(lo, op, p_cl)

        # Authentic volume-price scaling: breakouts & high-open dumps surge 1.6-2.5x, dojis & retests shrink 0.55-0.78x!
        base_v = max(100, int(base_daily_vol_lots))
        move_amp_boost = 1.0 + min(0.85, abs(p_cl - pc) / pc / max(0.01, typ) * 0.22)
        synth_v = max(50, int(round(base_v * sc.vol_scale * move_amp_boost * self.rng.uniform(0.84, 1.18))))
        vol_lots = max(existing_vol_lots, synth_v) if preserve_existing else synth_v
        vwap_est = (op + hi + lo + p_cl * 2.0) / 5.0
        turnover = round(vol_lots * 100.0 * vwap_est, 2)

        board_out = "NORMAL"
        if p_cl >= lu - 0.001:
            board_out = "LIMIT_UP_SEALED"
        elif hi >= lu - 0.001 and p_cl < lu - 0.005:
            board_out = "BROKEN_BOARD"
        elif p_cl <= ld + 0.001:
            board_out = "LIMIT_DOWN"

        return {
            "open": op,
            "high": hi,
            "low": lo,
            "close": p_cl,
            "volume_lots": vol_lots,
            "turnover": turnover,
            "board_outcome": board_out,
        }

    def apply_user_position_counterplay(
        self,
        user_pos_rmb: float,
        daily_adv_rmb: float,
        user_pnl_pct: float = 0.0,
    ) -> str:
        """
        User-Aware Adversarial Main-Force Multi-Day Counter-Play (主力识别重仓潜伏大户 -> 跨日刻意洗盘逼仓反博弈):
        - Small retail size (<2.5% of daily ADV) is realistically ignored on big/liquid names.
        - Heavy user stake (>=2.5% of daily ADV) in BOX_ACCUMULATION / BREAKOUT_RETEST triggers deliberate
          1-2 day washout shakeout (HEAVY_RIDER_SHAKEOUT) to flush out the heavy rider before launching markup!
        - Heavy profitable user stake (>=2.5% ADV & >=+8% PnL) in TREND_MARKUP triggers shooting-star shakeout (PROFIT_LOCK_SQUEEZE)!
        """
        adv = max(1_000_000.0, float(daily_adv_rmb))
        adv_pct = round((max(0.0, float(user_pos_rmb)) / adv) * 100.0, 2)
        self.user_position_adv_pct = adv_pct
        self.counterplay_mode = "NONE"
        self.counterplay_note = ""
        if adv_pct < 2.5:
            return "NONE"

        typ, max_m, _ = self._tier_amp_scale()
        sc = self.today_script
        if self.stage in ("BOX_ACCUMULATION", "BREAKOUT_RETEST"):
            self.counterplay_mode = "HEAVY_RIDER_SHAKEOUT"
            self.counterplay_note = (
                f"主力监控发现外部重仓潜伏（占日均成交 {adv_pct:.1f}%），刻意推迟拉升并发动挖坑洗盘逼仓！"
            )
            sc.script_type = "SHAKING_HAMMER" if self.rng.random() < 0.55 else "PRESSURE_REBOUND_FAIL"
            sc.script_cn = SCRIPT_TYPE_LABELS[sc.script_type]
            sc.am_target_pct = max(-max_m, -typ * self.rng.uniform(1.05, 1.65))
            sc.midday_target_pct = max(-max_m, -typ * self.rng.uniform(0.55, 1.05))
            sc.close_target_pct = max(-max_m, -typ * self.rng.uniform(0.35, 0.95))
            sc.vol_scale = round(self.rng.uniform(1.05, 1.45), 2)
            sc.expected_shadow_bias = "LOWER_SHADOW" if sc.script_type == "SHAKING_HAMMER" else "SOLID_BEAR"
            self.campaign_notes.insert(0, f"D{self.total_campaign_days} 反博弈：{self.counterplay_note}")
            self.campaign_notes = self.campaign_notes[:12]
        elif self.stage == "TREND_MARKUP" and user_pnl_pct >= 8.0:
            self.counterplay_mode = "PROFIT_LOCK_SQUEEZE"
            self.counterplay_note = (
                f"主力发现重仓获利大户（占日均成交 {adv_pct:.1f}%，浮盈 {user_pnl_pct:+.1f}%）未离场，刻意冲高回落洗盘震仓！"
            )
            sc.script_type = "SHOOTING_STAR_TEST"
            sc.script_cn = SCRIPT_TYPE_LABELS["SHOOTING_STAR_TEST"]
            sc.am_target_pct = min(max_m, typ * self.rng.uniform(0.95, 1.55))
            sc.close_target_pct = max(-max_m, -typ * self.rng.uniform(0.20, 0.65))
            sc.vol_scale = round(self.rng.uniform(1.25, 1.65), 2)
            sc.expected_shadow_bias = "UPPER_SHADOW"
            self.campaign_notes.insert(0, f"D{self.total_campaign_days} 反博弈：{self.counterplay_note}")
            self.campaign_notes = self.campaign_notes[:12]
        return self.counterplay_mode

    def snapshot_dict(self, bars: list[KlineBar]) -> dict[str, Any]:
        tech = compute_daily_technicals(bars, fallback_price=self.main_force_cost) if bars else self.technicals
        self.technicals = tech
        patterns, craft_sc, metrics = detect_kline_patterns(bars)
        pnl_pct = round(((tech.last_close - self.main_force_cost) / max(0.05, self.main_force_cost)) * 100.0, 2)
        return {
            "stage": self.stage,
            "stage_cn": CAMPAIGN_STAGE_LABELS.get(self.stage, self.stage),
            "day_in_stage": self.day_in_stage,
            "stage_duration": self.stage_duration,
            "total_campaign_days": self.total_campaign_days,
            "main_force_cost": round(self.main_force_cost, 2),
            "main_force_pnl_pct": pnl_pct,
            "box_low": round(self.box_low, 2),
            "box_high": round(self.box_high, 2),
            "ma5": round(tech.ma5, 2),
            "ma10": round(tech.ma10, 2),
            "ma20": round(tech.ma20, 2),
            "ma60": round(tech.ma60, 2),
            "ma_alignment": tech.ma_alignment,
            "macd_dif": round(tech.macd_dif, 4),
            "macd_dea": round(tech.macd_dea, 4),
            "macd_hist": round(tech.macd_hist, 4),
            "macd_signal": tech.macd_signal,
            "boll_bandwidth_pct": round(tech.boll_bandwidth_pct, 2),
            "today_script": self.today_script.script_type,
            "today_script_cn": self.today_script.script_cn,
            "active_setup": self.today_script.setup_type,
            "active_setup_cn": self.today_script.setup_cn,
            "neckline_price": round(tech.neckline_price, 2),
            "swing_low_price": round(tech.swing_low_price, 2),
            "active_gap_status": (
                f"向上缺口¥{tech.active_up_gap_lo:.2f}-¥{tech.active_up_gap_hi:.2f}(第{tech.active_gap_age}日未补)"
                if tech.active_up_gap_lo > 0 else "无未补跳空缺口"
            ),
            "today_vol_scale": self.today_script.vol_scale,
            "closing_defense_ma": round(self.today_script.closing_defense_ma, 2),
            "closing_defense_label": self.today_script.closing_defense_label,
            "closing_defense_triggered": self.closing_defense_triggered,
            "user_position_adv_pct": self.user_position_adv_pct,
            "main_force_counterplay_mode": self.counterplay_mode,
            "main_force_counterplay_note": self.counterplay_note,
            "detected_patterns": patterns,
            "kline_craftsmanship_score": craft_sc,
            "craft_metrics": metrics,
            "recent_campaign_notes": list(self.campaign_notes[:8]),
        }


def decompose_daily_bar_to_5m(
    day_str: str,
    bar: KlineBar,
    script: DailyKlineScript,
    rng: random.Random,
    limit_down: float,
    limit_up: float,
) -> list[KlineBar]:
    """
    Decompose a completed simulated daily OHLCV bar + its MainForceKlineCampaign intraday blueprint into
    48 authentic 5-minute Chinese A-share bars (09:35..11:30, 13:05..15:00) with 100% exact OHLCV conservation:
      - bars[0].open == bar.open
      - max(high) == bar.high  &  min(low) == bar.low
      - bars[-1].close == bar.close
      - sum(volume_lots) == bar.volume_lots  (weighted by real A-share U-shaped intraday volume profile!)
    """
    # Exact 48 Chinese A-share 5-minute bar end-timestamps
    slots: list[tuple[int, int]] = []
    for m_off in range(5, 125, 5):  # 09:35 .. 11:30 (24 bars)
        hh, mm = divmod(9 * 60 + 30 + m_off, 60)
        slots.append((hh, mm))
    for m_off in range(5, 125, 5):  # 13:05 .. 15:00 (24 bars)
        hh, mm = divmod(13 * 60 + m_off, 60)
        slots.append((hh, mm))

    op = float(bar.open)
    hi = max(op, float(bar.high), float(bar.close))
    lo = min(op, float(bar.low), float(bar.close))
    cl = float(bar.close)
    ld = min(lo, float(limit_down)) if limit_down > 0 else lo
    lu = max(hi, float(limit_up)) if limit_up > 0 else hi

    def _clmp(p: float) -> float:
        return max(lo, min(hi, max(ld, min(lu, round_price(p)))))

    # Anchor waypoints reflecting today's main-force intraday script (open -> 10:15 AM -> 13:30 midday -> 15:00 close)
    p_am = _clmp(op * (1.0 + script.am_target_pct))
    p_mid = _clmp(op * (1.0 + script.midday_target_pct))

    # Choose authentic bar indices for exact daily high and daily low based on candlestick script morphology
    if script.script_type in ("SHAKING_HAMMER", "MA_DEFENSE_CLOSE"):
        low_idx = rng.randint(6, 16)    # 10:05-10:55 morning shakeout pit
        high_idx = rng.randint(38, 47) if cl >= op else rng.randint(0, 5)
    elif script.script_type in ("SHOOTING_STAR_TEST", "PRESSURE_REBOUND_FAIL"):
        high_idx = rng.randint(5, 15)   # 10:00-10:50 morning probe/fakeout peak
        low_idx = rng.randint(36, 46)
    elif script.script_type == "HIGH_OPEN_DUMP":
        high_idx = rng.randint(1, 8)    # early morning trap spike
        low_idx = rng.randint(40, 47)   # afternoon distribution low
    elif script.script_type in ("VOLUME_BREAKOUT", "STEPPING_BULL"):
        low_idx = rng.randint(0, 10)
        high_idx = rng.randint(38, 47)
    else:
        low_idx = rng.randint(4, 28)
        high_idx = rng.randint(12, 44)
        if high_idx == low_idx:
            high_idx = (low_idx + 12) % 48

    # Build smooth 49-point price skeleton (48 consecutive 5m bars)
    closes_48: list[float] = []
    rng_span = max(0.01, hi - lo)
    for i in range(48):
        if i <= 9:
            t = (i + 1) / 10.0
            base_p = op + (p_am - op) * t
        elif i <= 29:
            t = (i - 9) / 20.0
            base_p = p_am + (p_mid - p_am) * t
        else:
            t = (i - 29) / 18.0
            base_p = p_mid + (cl - p_mid) * t
        jitter = rng.gauss(0.0, rng_span * 0.08)
        closes_48.append(_clmp(base_p + jitter))
    closes_48[-1] = cl
    closes_48[high_idx] = _clmp(max(closes_48[high_idx], hi - rng_span * rng.uniform(0.0, 0.15)))
    closes_48[low_idx] = _clmp(min(closes_48[low_idx], lo + rng_span * rng.uniform(0.0, 0.15)))
    closes_48[-1] = cl

    # Exact U-shaped intraday volume distribution conserving sum(vol) == bar.volume_lots
    tot_vol = max(0, int(bar.volume_lots))
    raw_w = [
        max(0.25, intraday_volume_profile_mult(hh, mm) * rng.uniform(0.68, 1.42))
        for hh, mm in slots
    ]
    # Extra volume burst around exact high/low turning points & closing defense
    raw_w[high_idx] *= 1.45
    raw_w[low_idx] *= 1.35
    sum_w = sum(raw_w) or 1.0
    vols = [int(math.floor(tot_vol * w / sum_w)) for w in raw_w]
    rem_v = tot_vol - sum(vols)
    if rem_v > 0:
        # Distribute integer rounding remainder to highest-weight slots
        order_w = sorted(range(48), key=lambda k: raw_w[k], reverse=True)
        for k_idx in range(rem_v):
            vols[order_w[k_idx % 48]] += 1

    out: list[KlineBar] = []
    prev_c = op
    tot_turn_exact = float(bar.turnover)
    turn_accum = 0.0
    for i, (hh, mm) in enumerate(slots):
        b_o = prev_c
        b_c = closes_48[i]
        pad = rng_span * rng.uniform(0.02, 0.09)
        b_h = _clmp(max(b_o, b_c) + pad)
        b_l = _clmp(min(b_o, b_c) - pad)
        if i == high_idx:
            b_h = hi
        if i == low_idx:
            b_l = lo
        b_h = max(b_h, b_o, b_c)
        b_l = min(b_l, b_o, b_c)
        v_i = vols[i]
        if i < 47:
            t_i = round(tot_turn_exact * (v_i / tot_vol), 2) if tot_vol > 0 else 0.0
            turn_accum += t_i
        else:
            t_i = round(max(0.0, tot_turn_exact - turn_accum), 2) if tot_vol > 0 else 0.0
        out.append(
            KlineBar(
                time=f"{day_str} {hh:02d}:{mm:02d}",
                open=b_o,
                high=b_h,
                low=b_l,
                close=b_c,
                volume_lots=v_i,
                turnover=t_i,
            )
        )
        prev_c = b_c
    return out


MAINLINE_PHASE_LABELS: dict[str, str] = {
    "IGNITION": "主线点火启动(龙头先行)",
    "CLIMAX_SPREAD": "主线扩散高潮(补涨共振)",
    "DIVERGENCE_ROTATE": "高位分化退潮(高低切换)",
}

GROWTH_SECTORS = {"半导体", "人工智能", "新能源", "计算机", "传媒", "科技", "量子", "软件", "算力", "电子", "通信传媒", "国防军工"}
DEFENSIVE_SECTORS = {"大金融", "白酒消费", "商贸零售", "银行", "消费", "医药", "医药医疗", "零售", "化工", "基建", "周期制造"}

_THEMATIC_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("半导体", ("半导体", "芯片", "集成电路", "光刻", "存储", "量子", "中芯", "寒武纪", "闻泰", "晶圆")),
    ("人工智能", ("人工智能", "AI", "算力", "大模型", "信创", "鲲鹏", "数据安全", "网络安全", "软件", "鸿蒙", "云计算", "讯飞", "网安", "用友", "格尔", "荣联", "华胜", "常山")),
    ("新能源", ("新能源", "锂电", "电池", "光伏", "储能", "比亚迪", "宁德", "赛力斯", "汽车", "充电桩", "风电")),
    ("大金融", ("银行", "券商", "证券", "保险", "金融", "东方财富", "支付", "互金")),
    ("商贸零售", ("零售", "易购", "商贸", "百货", "超市", "家电", "九阳", "厨电", "电商")),
    ("白酒消费", ("白酒", "黄酒", "酒", "食品", "餐饮", "旅游", "消费", "茅台", "五粮液", "会稽山")),
    ("医药医疗", ("医药", "医疗", "创新药", "生物", "中药", "疫苗", "医疗器械")),
    ("国防军工", ("军工", "航天", "航空", "低空", "卫星", "雷达", "船舶")),
    ("通信传媒", ("通信", "5G", "6G", "传媒", "影视", "游戏", "电信", "二六三", "华谊", "文化")),
    ("周期制造", ("化工", "钢铁", "八钢", "煤炭", "有色", "基建", "路桥", "建材", "电力", "机械", "装备", "电气")),
]


def infer_thematic_sector(
    sector: str,
    concept_tags: Optional[list[str]] = None,
    name: str = "",
) -> str:
    """
    Resolve placeholder '综合'/'其他'/'' sectors into genuine A-share thematic mainlines
    using real concept_tags & stock name keywords so dynamically hydrated hot stocks rotate
    coherently with real industry peers instead of lumping unrelated names into '综合'.
    """
    sec = (sector or "").strip()
    if sec and sec not in ("综合", "其他", "未知"):
        return sec
    hay = " ".join([name or ""] + [str(t) for t in (concept_tags or [])])
    for target_sec, kws in _THEMATIC_RULES:
        for kw in kws:
            if kw in hay:
                return target_sec
    return sec or "综合"


class MarketMainlineRotator:
    """
    Multi-Day Chinese A-Share Sector Mainline Rotation & Tech-vs-Defensive Seesaw Engine (多日主线板块轮动与高低切换引擎):
    Coordinates 4-7 day persistent sector themes across ALL stocks:
      - IGNITION (Days 1-2): Mainline Leader breaks out first -> strong volume breakout K-line.
      - CLIMAX_SPREAD (Days 3-5): Same-sector followers get pulled from BOX_ACCUMULATION into BREAKOUT_RETEST/TREND_MARKUP;
        seesaw counter-sector consolidates quietly (真实A股成长/红利跷跷板).
      - DIVERGENCE_ROTATE (Days 6-7): Mainline high-fliers enter HIGH_DISTRIBUTION while capital rotates to next sector!
    """

    def __init__(self, seed: int = 202674) -> None:
        self.rng = random.Random(seed)
        self.active_sector: str = "半导体"
        self.counter_sector: str = "大金融"
        self.leader_symbol: str = ""
        self.day_in_theme: int = 1
        self.theme_duration: int = 5
        self.phase: str = "IGNITION"
        self.rotation_history: list[str] = []

    def randomize_session(self, seed: Optional[int] = None) -> None:
        """Re-seed rotator with fresh entropy and pick a fresh starting mainline sector for live play / account reset."""
        import time as _t

        eff_seed = seed if seed is not None else ((_t.time_ns() ^ 0x5A3C9E1B) & 0xFFFFFFFF)
        self.rng = random.Random(eff_seed)
        themes = ["半导体", "人工智能", "新能源", "大金融", "白酒消费", "医药医疗", "周期制造"]
        self.active_sector = self.rng.choice(themes)
        act_style = self._classify_style(self.active_sector)
        opp = [s for s in themes if s != self.active_sector and self._classify_style(s) != act_style]
        self.counter_sector = self.rng.choice(opp) if opp else "大金融"
        self.leader_symbol = ""
        self.day_in_theme = 1
        self.theme_duration = self.rng.randint(4, 7)
        self.phase = "IGNITION"
        self.rotation_history = []

    def _classify_style(self, sector: str) -> str:
        for kw in GROWTH_SECTORS:
            if kw in sector:
                return "GROWTH"
        for kw in DEFENSIVE_SECTORS:
            if kw in sector:
                return "DEFENSIVE"
        return "OTHER"

    def ensure_initialized(self, sector_to_syms: dict[str, list[str]]) -> None:
        all_secs = [s for s, syms in sector_to_syms.items() if syms]
        named_secs = [s for s in all_secs if s not in ("综合", "其他", "未知")]
        valid_secs = named_secs if named_secs else all_secs
        if not valid_secs:
            return
        if self.active_sector not in valid_secs or not sector_to_syms.get(self.active_sector):
            self.active_sector = valid_secs[0]
        if not self.leader_symbol or self.leader_symbol not in sector_to_syms[self.active_sector]:
            self.leader_symbol = sector_to_syms[self.active_sector][0]
        if self.counter_sector not in valid_secs or self.counter_sector == self.active_sector:
            act_style = self._classify_style(self.active_sector)
            opp = [s for s in valid_secs if s != self.active_sector and self._classify_style(s) != act_style]
            self.counter_sector = opp[0] if opp else (valid_secs[1] if len(valid_secs) > 1 else self.active_sector)

    def advance_day_and_sync_campaigns(
        self,
        sim_engines: dict[str, Any],
        metas: dict[str, Any],
        trading_day: int,
    ) -> dict[str, float]:
        """
        Step the multi-day market mainline by 1 trading day, synchronize leader-follower MainForceKlineCampaign
        transitions across ALL stocks, and return per-symbol daily sector/market wind bias_pct!
        """
        sector_to_syms: dict[str, list[str]] = {}
        for sym, sim in sim_engines.items():
            meta = metas.get(sym)
            sec = infer_thematic_sector(
                meta.sector if meta else "综合",
                meta.concept_tags if meta else [],
                meta.name if meta else "",
            )
            sector_to_syms.setdefault(sec, []).append(sym)
        self.ensure_initialized(sector_to_syms)
        all_secs = [s for s, syms in sector_to_syms.items() if syms]
        named_secs = [s for s in all_secs if s not in ("综合", "其他", "未知")]
        valid_secs = named_secs if named_secs else all_secs
        if not valid_secs:
            return {}

        # Rotate mainline when current theme finishes its 4-7 day life cycle (资金高低切换!)
        if self.day_in_theme > self.theme_duration:
            old_sec = self.active_sector
            old_style = self._classify_style(old_sec)
            candidates = [s for s in valid_secs if s != old_sec]
            if candidates:
                # Prefer alternating style (成长 <-> 防御/顺周期 高低切换!) 70% of the time
                opp_style = [s for s in candidates if self._classify_style(s) != old_style]
                pool = opp_style if (opp_style and self.rng.random() < 0.70) else candidates
                self.active_sector = self.rng.choice(pool)
                self.counter_sector = old_sec
            self.theme_duration = self.rng.randint(4, 7)
            self.day_in_theme = 1
            self.leader_symbol = self.rng.choice(sector_to_syms[self.active_sector])
            self.rotation_history.insert(
                0,
                f"D{trading_day} 主线高低切换：{old_sec} → {self.active_sector}（龙头 {self.leader_symbol}，预计周期 {self.theme_duration} 日）",
            )
            self.rotation_history = self.rotation_history[:12]

        # Determine phase within current mainline theme
        if self.day_in_theme <= 2:
            self.phase = "IGNITION"
        elif self.day_in_theme < self.theme_duration:
            self.phase = "CLIMAX_SPREAD"
        else:
            self.phase = "DIVERGENCE_ROTATE"

        # Shared market-wide macro wind + sector-specific rotation wind
        mkt_wind = self.rng.gauss(0.0, 0.0065)
        sec_noise: dict[str, float] = {sec: self.rng.gauss(0.0, 0.0045) for sec in all_secs}
        bias_map: dict[str, float] = {}

        for sec, syms in sector_to_syms.items():
            for sym in syms:
                sim = sim_engines[sym]
                camp: MainForceKlineCampaign = sim.kline_campaign
                is_main = (sec == self.active_sector)
                is_leader = (sym == self.leader_symbol)
                is_counter = (sec == self.counter_sector and sec != self.active_sector)

                sec_tilt = 0.0
                if is_main:
                    if self.phase == "IGNITION":
                        if is_leader:
                            sec_tilt = self.rng.uniform(0.009, 0.019)
                            if camp.stage in ("BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "DOWNTREND_REPAIR"):
                                camp.stage = "BREAKOUT_RETEST"
                                camp.day_in_stage = 1
                                camp.stage_duration = self.rng.randint(2, 3)
                                camp.plan_today_script(prev_day_board_outcome=sim.prev_day_board_outcome)
                        else:
                            sec_tilt = self.rng.uniform(0.003, 0.010)
                    elif self.phase == "CLIMAX_SPREAD":
                        sec_tilt = self.rng.uniform(0.006, 0.016) if is_leader else self.rng.uniform(0.005, 0.014)
                        # Leader pulls same-sector followers out of accumulation into synchronized breakout/markup!
                        if (not is_leader) and camp.stage in ("BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT") and self.rng.random() < 0.65:
                            camp.stage = "BREAKOUT_RETEST"
                            camp.day_in_stage = 1
                            camp.stage_duration = self.rng.randint(2, 3)
                            camp.plan_today_script(prev_day_board_outcome=sim.prev_day_board_outcome)
                    else:  # DIVERGENCE_ROTATE: mainline peaks and hands off baton
                        sec_tilt = self.rng.uniform(-0.012, -0.003)
                        if camp.stage == "TREND_MARKUP" and camp.day_in_stage >= 2 and self.rng.random() < 0.55:
                            camp.stage = "HIGH_DISTRIBUTION"
                            camp.day_in_stage = 1
                            camp.stage_duration = self.rng.randint(3, 4)
                            camp.plan_today_script(prev_day_board_outcome=sim.prev_day_board_outcome)
                elif is_counter:
                    # Authentic A-share Growth-vs-Defensive Seesaw (主线虹吸效应与高低切换承接)
                    if self.phase in ("IGNITION", "CLIMAX_SPREAD"):
                        sec_tilt = self.rng.uniform(-0.007, -0.002)
                    else:
                        sec_tilt = self.rng.uniform(0.004, 0.011)

                day_bias = max(-0.026, min(0.026, 0.45 * mkt_wind + 0.35 * sec_noise[sec] + sec_tilt))
                bias_map[sym] = round(day_bias, 5)

        self.day_in_theme += 1
        return bias_map

    def snapshot_dict(self, trading_day: int, metas: dict[str, Any]) -> dict[str, Any]:
        leader_name = metas[self.leader_symbol].name if self.leader_symbol in metas else ""
        peers = [
            sym for sym, m in metas.items()
            if infer_thematic_sector(m.sector or "综合", m.concept_tags, m.name) == self.active_sector
        ]
        return {
            "timestamp": 0.0,
            "trading_day": trading_day,
            "active_mainline_sector": self.active_sector,
            "mainline_phase": self.phase,
            "mainline_phase_cn": MAINLINE_PHASE_LABELS.get(self.phase, self.phase),
            "day_in_theme": max(1, self.day_in_theme - 1),
            "theme_duration": self.theme_duration,
            "mainline_leader_symbol": self.leader_symbol,
            "mainline_leader_name": leader_name,
            "mainline_sector_peers": peers[:12],
            "defensive_counter_sector": self.counter_sector,
            "rotation_history": list(self.rotation_history[:10]),
            "summary": (
                f"D{trading_day} 当前 A 股市场主线：「{self.active_sector}」"
                f"（{MAINLINE_PHASE_LABELS.get(self.phase, self.phase)}，第 {max(1, self.day_in_theme - 1)}/{self.theme_duration} 日，"
                f"领涨中军 {leader_name or self.leader_symbol}），跷跷板防御板块：「{self.counter_sector}」。"
            ),
        }


def roll_multiday_corporate_catalyst(
    rng: random.Random,
    symbol: str,
    name: str,
    board: str,
    limit_pct: float,
    stage: str,
    prob: float = 0.032,
) -> Optional[dict[str, Any]]:
    """
    Organic A-share overnight corporate/fundamental event generator for multi-day simulations
    (业绩预增跳空高开 / 重大中标 / 股东减持利空 / 监管问询 / 现金分红除息).
    Calibrated to ~3.2%/stock-day (~2-5 natural events per 26-stock +5d run) with balanced bull/bear symmetry
    so 30-day cross-sectional dispersion remains realistic while producing authentic gap candles and volume surges.
    """
    if rng.random() >= prob:
        return None
    lim = max(0.045, min(0.29, float(limit_pct or 0.10)))
    scale = min(1.35, lim / 0.10)
    # 5 balanced authentic A-share overnight catalysts
    roll = rng.random()
    if roll < 0.25:
        gap = round(rng.uniform(0.026, 0.052) * scale, 4)
        close_t = round(min(lim * 0.94, gap + rng.uniform(0.008, 0.032) * scale), 4)
        return {
            "event_tag": "业绩预增",
            "direction": "BULL",
            "open_gap_pct": gap,
            "close_target_pct": close_t,
            "vol_mult": round(rng.uniform(1.75, 2.35), 2),
            "headline": f"{name}预告单季净利同比高增，早盘跳空高开放量抢筹",
            "nudge_stage": "BREAKOUT_RETEST" if stage == "BOX_ACCUMULATION" else None,
        }
    if roll < 0.46:
        gap = round(rng.uniform(0.018, 0.038) * scale, 4)
        close_t = round(min(lim * 0.90, gap + rng.uniform(0.006, 0.024) * scale), 4)
        return {
            "event_tag": "重大中标",
            "direction": "BULL",
            "open_gap_pct": gap,
            "close_target_pct": close_t,
            "vol_mult": round(rng.uniform(1.55, 2.05), 2),
            "headline": f"{name}公告签署核心大额合同/重大项目中标，资金高开承接",
            "nudge_stage": "BREAKOUT_RETEST" if stage == "BOX_ACCUMULATION" else None,
        }
    if roll < 0.69:
        gap = round(-rng.uniform(0.020, 0.042) * scale, 4)
        close_t = round(max(-lim * 0.92, gap - rng.uniform(0.006, 0.022) * scale), 4)
        return {
            "event_tag": "股东减持",
            "direction": "BEAR",
            "open_gap_pct": gap,
            "close_target_pct": close_t,
            "vol_mult": round(rng.uniform(1.60, 2.15), 2),
            "headline": f"{name}披露大股东/高管竞价减持计划，早盘低开放量承压",
            "nudge_stage": "DOWNTREND_REPAIR" if stage == "HIGH_DISTRIBUTION" else None,
        }
    if roll < 0.88:
        gap = round(-rng.uniform(0.022, 0.046) * scale, 4)
        close_t = round(max(-lim * 0.92, gap - rng.uniform(0.008, 0.026) * scale), 4)
        return {
            "event_tag": "问询利空",
            "direction": "BEAR",
            "open_gap_pct": gap,
            "close_target_pct": close_t,
            "vol_mult": round(rng.uniform(1.65, 2.25), 2),
            "headline": f"{name}收到交易所监管问询/关注函，避险资金低开抛压",
            "nudge_stage": "DOWNTREND_REPAIR" if stage in ("HIGH_DISTRIBUTION", "TREND_MARKUP") else None,
        }
    # Authentic ex-dividend gap & fill-right tug-of-war (分红除息)
    gap = round(-rng.uniform(0.016, 0.030), 4)
    close_t = round(gap + rng.uniform(0.004, 0.022), 4)
    return {
        "event_tag": "分红除息",
        "direction": "NEUTRAL",
        "open_gap_pct": gap,
        "close_target_pct": close_t,
        "vol_mult": round(rng.uniform(1.18, 1.50), 2),
        "headline": f"{name}年度现金分红除权除息日，出现自然除息缺口与填权博弈",
        "nudge_stage": None,
    }
