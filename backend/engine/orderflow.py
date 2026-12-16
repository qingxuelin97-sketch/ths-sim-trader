from __future__ import annotations

import time
from typing import Optional

from backend.engine.backtest import _ema
from backend.engine.risk_factors import _sma_last, _wilder_rsi_last
from backend.models import (
    CvdPoint,
    FootprintLevel,
    ImpactCurvePoint,
    ImpactCurveResponse,
    IntradayPoint,
    KlineBar,
    LiveOrderbookRadarItem,
    MtfConfluenceResponse,
    OrderBookSnapshot,
    OrderType,
    OrderflowFootprintResponse,
    Side,
    StockMeta,
    TickTrade,
    TimeframeSignalItem,
)


def compute_orderflow_footprint(
    meta: StockMeta,
    ticks: list[TickTrade],
    intraday: list[IntradayPoint],
    last_price: float,
) -> OrderflowFootprintResponse:
    """
    Institutional Intraday Orderflow Footprint & Auction Market Profile:
    - Aggregates tick prints by price into Bid-Hit vs Ask-Lift Delta footprint bars.
    - Computes Point of Control (POC), 70% Value Area High/Low (VAH/VAL), Imbalance Clusters,
      and Cumulative Volume Delta (CVD) price-vs-orderflow divergence detection.
    """
    lp = last_price if last_price > 0 else meta.prev_close
    # `ticks` is newest-first in SimStockEngine/LiveStockEngine; reverse to chronological order
    chrono_ticks = list(reversed(ticks))

    # price -> [buy_lots, sell_lots, neutral_lots, big_lots]
    buckets: dict[float, list[int]] = {}
    cvd = 0
    cvd_series: list[CvdPoint] = []
    tot_buy = 0
    tot_sell = 0

    for t in chrono_ticks:
        if t.price <= 0 or t.lots <= 0:
            continue
        p = round(t.price, 2)
        b = buckets.setdefault(p, [0, 0, 0, 0])
        if t.side == "B":
            b[0] += t.lots
            tot_buy += t.lots
            cvd += t.lots
        elif t.side == "S":
            b[1] += t.lots
            tot_sell += t.lots
            cvd -= t.lots
        else:
            b[2] += t.lots
        if t.is_big:
            b[3] += t.lots
        cvd_series.append(CvdPoint(time_str=t.time_str, price=p, cvd_lots=cvd))

    # Fallback enrichment from intraday volume bars when tick tape has < 3 price levels
    if len(buckets) < 3 and intraday:
        for i, pt in enumerate(intraday[-120:]):
            if pt.price <= 0 or pt.volume_lots <= 0:
                continue
            p = round(pt.price, 2)
            prev_p = intraday[max(0, i - 1)].price if i > 0 else meta.prev_close
            b = buckets.setdefault(p, [0, 0, 0, 0])
            if pt.price >= prev_p:
                b[0] += pt.volume_lots
                tot_buy += pt.volume_lots
                cvd += pt.volume_lots
            else:
                b[1] += pt.volume_lots
                tot_sell += pt.volume_lots
                cvd -= pt.volume_lots
            if len(cvd_series) < 60:
                cvd_series.append(CvdPoint(time_str=pt.time_str, price=p, cvd_lots=cvd))

    if not buckets:
        return OrderflowFootprintResponse(
            symbol=meta.symbol,
            name=meta.name,
            timestamp=time.time(),
            last_price=round(lp, 2),
            ticks_analyzed=0,
            total_buy_lots=0,
            total_sell_lots=0,
            cumulative_delta_lots=0,
            delta_ratio_pct=0.0,
            poc_price=round(lp, 2),
            vah_price=round(lp, 2),
            val_price=round(lp, 2),
            value_area_vol_pct=100.0,
            price_location="INSIDE_VA",
            buy_imbalance_levels=0,
            sell_imbalance_levels=0,
            cvd_divergence="ALIGNED",
            orderflow_summary="暂无逐笔成交数据",
            levels=[],
            cvd_series=[],
        )

    sorted_prices = sorted(buckets.keys())
    levels: list[FootprintLevel] = []
    buy_imb_cnt = 0
    sell_imb_cnt = 0
    for p in sorted_prices:
        bl, sl, nl, bigl = buckets[p]
        tot = bl + sl + nl
        delta = bl - sl
        d_pct = round((delta / tot) * 100.0, 2) if tot > 0 else 0.0
        flag = "BALANCED"
        if bl >= 10 and (sl == 0 or bl >= sl * 2.5):
            flag = "BUY_IMBALANCE"
            buy_imb_cnt += 1
        elif sl >= 10 and (bl == 0 or sl >= bl * 2.5):
            flag = "SELL_IMBALANCE"
            sell_imb_cnt += 1
        levels.append(
            FootprintLevel(
                price=p,
                buy_lots=bl,
                sell_lots=sl,
                neutral_lots=nl,
                total_lots=tot,
                delta_lots=delta,
                delta_pct=d_pct,
                big_order_lots=bigl,
                imbalance_flag=flag,  # type: ignore[arg-type]
            )
        )

    # Compute POC (Point of Control) & authentic 70% Value Area expanding from POC
    poc_idx = max(range(len(levels)), key=lambda i: levels[i].total_lots)
    poc_price = levels[poc_idx].price
    grand_vol = sum(l.total_lots for l in levels)
    target_va = grand_vol * 0.70

    lo_i = poc_idx
    hi_i = poc_idx
    va_vol = levels[poc_idx].total_lots
    while va_vol < target_va and (lo_i > 0 or hi_i < len(levels) - 1):
        left_v = levels[lo_i - 1].total_lots if lo_i > 0 else -1
        right_v = levels[hi_i + 1].total_lots if hi_i < len(levels) - 1 else -1
        if right_v >= left_v and hi_i < len(levels) - 1:
            hi_i += 1
            va_vol += levels[hi_i].total_lots
        elif lo_i > 0:
            lo_i -= 1
            va_vol += levels[lo_i].total_lots
        else:
            break

    val_price = levels[lo_i].price
    vah_price = levels[hi_i].price
    va_pct = round((va_vol / max(1, grand_vol)) * 100.0, 2)

    if lp > vah_price + 1e-6:
        loc = "ABOVE_VAH"
    elif lp < val_price - 1e-6:
        loc = "BELOW_VAL"
    else:
        loc = "INSIDE_VA"

    # Detect CVD vs Price Divergence across the recorded tick window
    div = "ALIGNED"
    if len(cvd_series) >= 6:
        p_start, p_end = cvd_series[0].price, cvd_series[-1].price
        c_start, c_end = cvd_series[0].cvd_lots, cvd_series[-1].cvd_lots
        p_chg = (p_end - p_start) / max(0.01, p_start)
        c_chg = c_end - c_start
        if p_chg <= -0.0015 and c_chg > max(5, int(grand_vol * 0.05)):
            div = "BULLISH_ABSORPTION"
        elif p_chg >= 0.0015 and c_chg < -max(5, int(grand_vol * 0.05)):
            div = "BEARISH_EXHAUSTION"

    tot_bs = tot_buy + tot_sell
    delta_ratio = round(((tot_buy - tot_sell) / max(1, tot_bs)) * 100.0, 2)

    loc_cn = {"ABOVE_VAH": "突破价值区上沿(VAH)", "INSIDE_VA": "价值区(VA)内部震荡", "BELOW_VAL": "跌破价值区下沿(VAL)"}[loc]
    div_cn = {
        "BULLISH_ABSORPTION": "价跌量正·疑似主力被动吸筹背离",
        "BEARISH_EXHAUSTION": "价涨量负·疑似拉高派发顶背离",
        "ALIGNED": "量价订单流方向一致",
    }[div]
    summary = (
        f"主控成交峰 POC ¥{poc_price:.2f}（70%价值区 ¥{val_price:.2f}~¥{vah_price:.2f}），"
        f"现价处于{loc_cn}；累计主动净买 CVD {cvd:+d}手（净差比 {delta_ratio:+.1f}%），{div_cn}。"
    )

    # Downsample cvd_series to <= 60 points for lean wire payload
    if len(cvd_series) > 60:
        stride = max(1, len(cvd_series) // 60)
        cvd_out = cvd_series[::stride]
        if cvd_out[-1] != cvd_series[-1]:
            cvd_out.append(cvd_series[-1])
    else:
        cvd_out = cvd_series

    return OrderflowFootprintResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        last_price=round(lp, 2),
        ticks_analyzed=len(chrono_ticks),
        total_buy_lots=tot_buy,
        total_sell_lots=tot_sell,
        cumulative_delta_lots=cvd,
        delta_ratio_pct=delta_ratio,
        poc_price=poc_price,
        vah_price=vah_price,
        val_price=val_price,
        value_area_vol_pct=va_pct,
        price_location=loc,  # type: ignore[arg-type]
        buy_imbalance_levels=buy_imb_cnt,
        sell_imbalance_levels=sell_imb_cnt,
        cvd_divergence=div,  # type: ignore[arg-type]
        orderflow_summary=summary,
        levels=list(reversed(levels))[:40],  # high-to-low price ladder order like Footprint charts!
        cvd_series=cvd_out,
    )


def compute_mtf_confluence(
    meta: StockMeta,
    bars_by_period: dict[str, list[KlineBar]],
    last_price: float,
) -> MtfConfluenceResponse:
    """
    Multi-Timeframe Technical Confluence Scanner (5m / 15m / 60m / 1d):
    Evaluates trend alignment (MA5/MA20), MACD histogram polarity, Wilder RSI14, and 5-bar momentum
    across all timeframes to emit an institutional weighted confluence score (-100 .. +100).
    """
    lp = last_price if last_price > 0 else meta.prev_close
    tf_weights = {"5m": 0.15, "15m": 0.20, "60m": 0.30, "1d": 0.35}
    items: list[TimeframeSignalItem] = []

    weighted_sum = 0.0
    weight_tot = 0.0
    bull_cnt = 0
    bear_cnt = 0

    for period in ("5m", "15m", "60m", "1d"):
        bars = bars_by_period.get(period) or []
        closes = [b.close for b in bars if b.close > 0]
        if not closes:
            closes = [meta.prev_close, lp]
        else:
            closes = closes[:-1] + [lp]

        ma5 = _sma_last(closes, 5)
        ma20 = _sma_last(closes, 20)
        rsi = _wilder_rsi_last(closes, 14)

        # MACD histogram (12, 26, 9)
        if len(closes) >= 12:
            e12 = _ema(closes, 12)
            e26 = _ema(closes, 26)
            dif = [a - b for a, b in zip(e12, e26)]
            dea = _ema(dif, 9)
            macd_hist = round((dif[-1] - dea[-1]) * 2.0, 4)
        else:
            macd_hist = 0.0

        base_5 = closes[max(0, len(closes) - 6)]
        mom5 = round(((closes[-1] / base_5) - 1.0) * 100.0, 2) if base_5 > 0 else 0.0

        # Score (-100 .. +100)
        sc = 0.0
        if ma5 > ma20:
            sc += 30.0
        elif ma5 < ma20:
            sc -= 30.0
        if lp > ma5:
            sc += 15.0
        elif lp < ma5:
            sc -= 15.0
        if macd_hist > 0:
            sc += 25.0
        elif macd_hist < 0:
            sc -= 25.0
        # RSI trend contribution (+15 for healthy 55-75 bullish momentum, -15 for 25-45 bearish)
        sc += max(-20.0, min(20.0, (rsi - 50.0) * 0.7))
        sc += max(-10.0, min(10.0, mom5 * 2.5))
        sc = round(max(-100.0, min(100.0, sc)), 1)

        if sc >= 45.0:
            bias = "STRONG_BULL"
            bull_cnt += 1
        elif sc >= 15.0:
            bias = "BULL"
            bull_cnt += 1
        elif sc <= -45.0:
            bias = "STRONG_BEAR"
            bear_cnt += 1
        elif sc <= -15.0:
            bias = "BEAR"
            bear_cnt += 1
        else:
            bias = "NEUTRAL"

        w = tf_weights.get(period, 0.25)
        weighted_sum += sc * w
        weight_tot += w

        items.append(
            TimeframeSignalItem(
                period=period,
                bars_used=len(bars),
                last_close=round(closes[-1], 2),
                ma5=round(ma5, 2),
                ma20=round(ma20, 2),
                rsi_14=rsi,
                macd_hist=macd_hist,
                momentum_5bar_pct=mom5,
                trend_bias=bias,  # type: ignore[arg-type]
                score=sc,
            )
        )

    conf = round(weighted_sum / max(1e-6, weight_tot), 1)
    if bull_cnt == len(items) and conf >= 35.0:
        verdict = "全周期共振多头（强趋势延续）"
    elif conf >= 20.0:
        verdict = "多周期偏多（回踩均线低吸）"
    elif bear_cnt == len(items) and conf <= -35.0:
        verdict = "全周期共振空头（严控仓位避险）"
    elif conf <= -20.0:
        verdict = "多周期偏空（逢反弹减仓）"
    else:
        verdict = "多空周期分歧震荡（高抛低吸）"

    return MtfConfluenceResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        last_price=round(lp, 2),
        confluence_score=conf,
        aligned_bull_count=bull_cnt,
        aligned_bear_count=bear_cnt,
        overall_verdict=verdict,
        timeframes=items,
    )


def analyze_orderbook_radar_item(
    snap: OrderBookSnapshot,
    cap_tier: str,
    name: str = "",
    volume_ratio: float = 1.0,
) -> LiveOrderbookRadarItem:
    """
    Forensic L5 Orderbook Wall & Imbalance Scanner (主力托单墙 / 压单墙 / 封板强度 / 失衡度雷达):
    Works uniformly on REAL LIVE exchange 5-level books or SIM L2 books.
    """
    bids = snap.bids[:5]
    asks = snap.asks[:5]
    bid_rmbs = [(b.price, b.price * b.volume) for b in bids if b.price > 0 and b.volume > 0]
    ask_rmbs = [(a.price, a.price * a.volume) for a in asks if a.price > 0 and a.volume > 0]
    b5 = round(sum(v for _, v in bid_rmbs), 2)
    a5 = round(sum(v for _, v in ask_rmbs), 2)
    tot5 = b5 + a5
    obi = round((b5 - a5) / tot5, 3) if tot5 > 0 else 0.0

    # Microprice skew vs mid-price in bps
    skew_bps = 0.0
    if bids and asks and bids[0].price > 0 and asks[0].price > bids[0].price:
        mid = (bids[0].price + asks[0].price) / 2.0
        b1v = float(bids[0].volume)
        a1v = float(asks[0].volume)
        if (b1v + a1v) > 0 and mid > 0:
            micro = (bids[0].price * a1v + asks[0].price * b1v) / (b1v + a1v)
            skew_bps = round(((micro - mid) / mid) * 10_000.0, 2)

    # Identify biggest whale bid wall (主力托单) & whale ask wall (主力压单)
    wb_px, wb_rmb = None, 0.0
    if bid_rmbs:
        avg_b = b5 / len(bid_rmbs)
        max_b = max(bid_rmbs, key=lambda kv: kv[1])
        if max_b[1] >= max(avg_b * 1.9, 150_000.0):
            wb_px, wb_rmb = round(max_b[0], 2), round(max_b[1], 2)

    wa_px, wa_rmb = None, 0.0
    if ask_rmbs:
        avg_a = a5 / len(ask_rmbs)
        max_a = max(ask_rmbs, key=lambda kv: kv[1])
        if max_a[1] >= max(avg_a * 1.9, 150_000.0):
            wa_px, wa_rmb = round(max_a[0], 2), round(max_a[1], 2)

    is_lu = bool(snap.is_limit_up or (snap.limit_up > 0 and snap.last_price >= snap.limit_up - 1e-4 and a5 <= 0))
    is_ld = bool(snap.is_limit_down or (snap.limit_down > 0 and snap.last_price <= snap.limit_down + 1e-4 and b5 <= 0))
    seal_rmb = round(b5 if is_lu else (a5 if is_ld else 0.0), 2)

    # Anomaly intensity score (-100 strong bear dump/wall .. +100 strong bull seal/support)
    score = obi * 55.0 + max(-20.0, min(20.0, skew_bps * 1.8)) + max(-25.0, min(25.0, snap.change_pct * 2.5))
    if is_lu:
        score = max(score, 92.0)
    elif is_ld:
        score = min(score, -92.0)
    score = round(max(-100.0, min(100.0, score)), 1)

    if is_lu:
        tag = "涨停巨单封板" if seal_rmb >= 1e8 else "涨停封板"
        detail = f"买盘封单 ¥{seal_rmb / 1e4:,.0f}万，卖五空档。"
    elif is_ld:
        tag = "跌停核按钮封死"
        detail = f"卖盘压单 ¥{seal_rmb / 1e4:,.0f}万，买五空档。"
    elif obi >= 0.45 and wb_px is not None:
        tag = "强托抢筹"
        detail = f"五档买/卖 ¥{b5/1e4:.0f}万/¥{a5/1e4:.0f}万 (OBI {obi:+.2f})，主力在 ¥{wb_px:.2f} 挂托单 ¥{wb_rmb/1e4:.0f}万。"
    elif obi <= -0.45 and wa_px is not None:
        tag = "主力重压"
        detail = f"五档买/卖 ¥{b5/1e4:.0f}万/¥{a5/1e4:.0f}万 (OBI {obi:+.2f})，主力在 ¥{wa_px:.2f} 挂压单 ¥{wa_rmb/1e4:.0f}万。"
    elif obi >= 0.30:
        tag = "买盘占优"
        detail = f"五档买盘深度占优（买五 ¥{b5/1e4:.0f}万 vs 卖五 ¥{a5/1e4:.0f}万，微价偏移 {skew_bps:+.1f}bp）。"
    elif obi <= -0.30:
        tag = "卖压偏重"
        detail = f"五档卖压偏重（卖五 ¥{a5/1e4:.0f}万 vs 买五 ¥{b5/1e4:.0f}万，微价偏移 {skew_bps:+.1f}bp）。"
    else:
        tag = "多空均衡"
        detail = f"五档均衡博弈（买五 ¥{b5/1e4:.0f}万 / 卖五 ¥{a5/1e4:.0f}万，OBI {obi:+.2f}）。"

    return LiveOrderbookRadarItem(
        symbol=snap.symbol,
        name=name or snap.symbol,
        cap_tier=cap_tier,
        last_price=round(snap.last_price, 2),
        change_pct=round(snap.change_pct, 2),
        volume_ratio=round(volume_ratio, 2),
        bid5_rmb=b5,
        ask5_rmb=a5,
        obi_l5=obi,
        microprice_skew_bps=skew_bps,
        whale_bid_wall_price=wb_px,
        whale_bid_wall_rmb=wb_rmb,
        whale_ask_wall_price=wa_px,
        whale_ask_wall_rmb=wa_rmb,
        is_limit_up=is_lu,
        is_limit_down=is_ld,
        seal_amount_rmb=seal_rmb,
        anomaly_score=score,
        signal_tag=tag,
        detail=detail,
    )


def compute_impact_curve(
    meta: StockMeta,
    book: object,
    snap: OrderBookSnapshot,
    cap_tier: str,
    source_mode: str,
    adv_20d_rmb: float,
    notionals_rmb: Optional[list[float]] = None,
) -> ImpactCurveResponse:
    """
    Non-Destructive Multi-Notional L2 Market-Impact & Kyle's Lambda Curve Profiler:
    Sweeps current LIVE or SIM orderbook across 8 notional sizes (¥5万..¥1000万) on both Buy & Sell sides
    to compute exact slippage elasticity, 50bp liquidity capacity & 5-level breakout threshold!
    """
    ladder = notionals_rmb or [50_000.0, 150_000.0, 300_000.0, 500_000.0, 1_000_000.0, 2_000_000.0, 5_000_000.0, 10_000_000.0]
    lp = max(0.01, snap.last_price or meta.prev_close)
    bid5_rmb = round(sum(l.price * l.volume for l in snap.bids[:5]), 2)
    ask5_rmb = round(sum(l.price * l.volume for l in snap.asks[:5]), 2)
    spr_bps = round(snap.spread_bps, 2)

    points: list[ImpactCurvePoint] = []
    lam_b_samples: list[float] = []
    lam_s_samples: list[float] = []
    cap50_b = 0.0
    cap50_s = 0.0

    for amt in ladder:
        qty = max(100, int(amt // (lp * 100.0)) * 100)
        pv_b = book.preview_match(Side.BUY, OrderType.MARKET_IOC, None, qty)  # type: ignore[attr-defined]
        pv_s = book.preview_match(Side.SELL, OrderType.MARKET_IOC, None, qty)  # type: ignore[attr-defined]

        b_fill = round((pv_b["immediate_fill_qty"] / qty) * 100.0, 1)
        s_fill = round((pv_s["immediate_fill_qty"] / qty) * 100.0, 1)
        b_bench = pv_b["benchmark_price"] or lp
        s_bench = pv_s["benchmark_price"] or lp
        b_avg = round(pv_b["est_avg_price"] or b_bench, 3)
        s_avg = round(pv_s["est_avg_price"] or s_bench, 3)
        b_slip = round(max(0.0, ((b_avg - b_bench) / b_bench) * 10_000.0), 2) if (pv_b["immediate_fill_qty"] > 0 and b_bench > 0) else 0.0
        s_slip = round(max(0.0, ((s_bench - s_avg) / s_bench) * 10_000.0), 2) if (pv_s["immediate_fill_qty"] > 0 and s_bench > 0) else 0.0
        b_exh = bool(pv_b["immediate_fill_qty"] < qty or pv_b["available_opposing_qty"] <= qty)
        s_exh = bool(pv_s["immediate_fill_qty"] < qty or pv_s["available_opposing_qty"] <= qty)

        if b_fill >= 99.0 and b_slip <= 50.0:
            cap50_b = max(cap50_b, float(amt))
        if s_fill >= 99.0 and s_slip <= 50.0:
            cap50_s = max(cap50_s, float(amt))
        if pv_b["immediate_fill_qty"] > 0 and amt >= 150_000.0:
            exec_rmb = pv_b["immediate_fill_qty"] * b_avg
            if exec_rmb > 0:
                lam_b_samples.append(b_slip / (exec_rmb / 1_000_000.0))
        if pv_s["immediate_fill_qty"] > 0 and amt >= 150_000.0:
            exec_rmb = pv_s["immediate_fill_qty"] * s_avg
            if exec_rmb > 0:
                lam_s_samples.append(s_slip / (exec_rmb / 1_000_000.0))

        points.append(
            ImpactCurvePoint(
                order_rmb=float(amt),
                quantity_shares=qty,
                buy_fill_pct=b_fill,
                buy_avg_price=b_avg,
                buy_slippage_bps=b_slip,
                buy_levels_swept=int(pv_b.get("levels_consumed", 0)),
                buy_exhausts_book=b_exh,
                sell_fill_pct=s_fill,
                sell_avg_price=s_avg,
                sell_slippage_bps=s_slip,
                sell_levels_swept=int(pv_s.get("levels_consumed", 0)),
                sell_exhausts_book=s_exh,
            )
        )

    lam_b = round(sum(lam_b_samples) / len(lam_b_samples), 2) if lam_b_samples else 0.0
    lam_s = round(sum(lam_s_samples) / len(lam_s_samples), 2) if lam_s_samples else 0.0
    summary = (
        f"[{cap_tier}/{source_mode}] {meta.name}({meta.symbol}) 五档买/卖 ¥{bid5_rmb/1e4:.1f}万/¥{ask5_rmb/1e4:.1f}万；"
        f"每 ¥100万扫单冲击 买 {lam_b:.1f}bp / 卖 {lam_s:.1f}bp；"
        f"50bp 内可容纳单笔资金 买 ¥{cap50_b/1e4:.0f}万 / 卖 ¥{cap50_s/1e4:.0f}万。"
    )
    return ImpactCurveResponse(
        symbol=meta.symbol,
        name=meta.name,
        cap_tier=cap_tier,
        source_mode=source_mode,
        timestamp=time.time(),
        last_price=round(lp, 2),
        spread_bps=spr_bps,
        bid5_rmb=bid5_rmb,
        ask5_rmb=ask5_rmb,
        adv_20d_rmb=round(adv_20d_rmb, 2),
        kyle_lambda_buy_bps_per_1m=lam_b,
        kyle_lambda_sell_bps_per_1m=lam_s,
        capacity_50bps_buy_rmb=cap50_b,
        capacity_50bps_sell_rmb=cap50_s,
        breakout_ask5_rmb=ask5_rmb,
        breakout_bid5_rmb=bid5_rmb,
        points=points,
        summary=summary,
    )
