from __future__ import annotations

import math
import time
from typing import Optional

from backend.models import (
    AccountSnapshot,
    KlineBar,
    MarginStatusResponse,
    MicrostructureAnalyticsResponse,
    OrderBookSnapshot,
    PairsAnalyzeRequest,
    PairsAnalyzeResponse,
    PairsSpreadPoint,
    PortfolioStressTestResponse,
    PositionRiskItem,
    QuantFactorsResponse,
    StockMeta,
    StressScenarioResult,
)


def _sma_last(vals: list[float], period: int) -> float:
    if not vals:
        return 0.0
    w = vals[-min(len(vals), period) :]
    return round(sum(w) / len(w), 4)


def _wilder_rsi_last(closes: list[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, period + 1)]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, period + 1)]
    avg_g = sum(gains) / period
    avg_l = sum(losses) / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(0.0, diff)) / period
        avg_l = (avg_l * (period - 1) + max(0.0, -diff)) / period
    if avg_l < 1e-12:
        return 100.0
    return round(100.0 - 100.0 / (1.0 + avg_g / avg_l), 2)


def compute_quant_factors(
    meta: StockMeta,
    bars: list[KlineBar],
    snap: OrderBookSnapshot,
    ms: MicrostructureAnalyticsResponse,
) -> QuantFactorsResponse:
    """
    Compute 18+ real-time + historical institutional A-share quantitative factors:
    Momentum, Moving-Average Alignment, Wilder RSI, KDJ, Bollinger Z-Score, ATR, Realized Vol,
    Amihud Illiquidity, Volume Surge, Intraday VWAP Deviation, Microstructure OBI/Microprice/VPIN,
    and a composite alpha score (0..100).
    """
    lp = snap.last_price if snap.last_price > 0 else meta.prev_close
    series = list(bars)
    closes = [b.close for b in series if b.close > 0]
    if not closes:
        closes = [meta.prev_close, lp]
    else:
        closes = closes[:-1] + [lp]

    def _ret(n: int) -> float:
        if len(closes) < 2:
            return 0.0
        base = closes[max(0, len(closes) - 1 - n)]
        return round(((closes[-1] / base) - 1.0) * 100.0, 2) if base > 0 else 0.0

    ret_1d = round(snap.change_pct, 2) if snap.prev_close > 0 else _ret(1)
    ret_5d = _ret(5)
    ret_20d = _ret(20)
    ret_60d = _ret(60)

    ma5 = _sma_last(closes, 5)
    ma10 = _sma_last(closes, 10)
    ma20 = _sma_last(closes, 20)
    ma60 = _sma_last(closes, 60)

    if ma5 > ma10 > ma20 > ma60:
        ma_align = "BULLISH"
    elif ma5 < ma10 < ma20 < ma60:
        ma_align = "BEARISH"
    else:
        ma_align = "MIXED"

    dist_ma20 = round(((lp - ma20) / ma20) * 100.0, 2) if ma20 > 0 else 0.0
    rsi_14 = _wilder_rsi_last(closes, 14)

    # KDJ (9, 3, 3)
    k_val, d_val = 50.0, 50.0
    for i in range(len(series)):
        win = series[max(0, i - 8) : i + 1]
        lo = min(b.low for b in win)
        hi = max(b.high for b in win)
        c = lp if i == len(series) - 1 else series[i].close
        rsv = 50.0 if (hi - lo) < 1e-9 else ((c - lo) / (hi - lo)) * 100.0
        k_val = (2.0 / 3.0) * k_val + (1.0 / 3.0) * rsv
        d_val = (2.0 / 3.0) * d_val + (1.0 / 3.0) * k_val
    j_val = round(3.0 * k_val - 2.0 * d_val, 2)

    # Bollinger Z-Score (20)
    w20 = closes[-min(len(closes), 20) :]
    m20 = sum(w20) / len(w20)
    std20 = math.sqrt(sum((x - m20) ** 2 for x in w20) / max(1, len(w20)))
    boll_z = round((lp - m20) / std20, 2) if std20 > 1e-6 else 0.0

    # ATR (14)
    trs: list[float] = []
    for i in range(1, len(series)):
        b = series[i]
        pc = series[i - 1].close
        tr = max(b.high - b.low, abs(b.high - pc), abs(b.low - pc))
        trs.append(tr)
    atr_14 = round(sum(trs[-14:]) / len(trs[-14:]), 3) if trs else round(lp * 0.02, 3)
    atr_pct = round((atr_14 / lp) * 100.0, 2) if lp > 0 else 0.0

    # 20-day annualized realized volatility & Amihud illiquidity (|ret%| / turnover_yi)
    daily_rets = [
        (closes[i] - closes[i - 1]) / closes[i - 1]
        for i in range(max(1, len(closes) - 20), len(closes))
        if closes[i - 1] > 0
    ]
    if len(daily_rets) >= 3:
        mr = sum(daily_rets) / len(daily_rets)
        vr = sum((r - mr) ** 2 for r in daily_rets) / max(1, len(daily_rets) - 1)
        rvol_ann = round(math.sqrt(vr) * math.sqrt(242.0) * 100.0, 2)
    else:
        rvol_ann = 0.0

    amihud_samples: list[float] = []
    for i in range(max(1, len(series) - 20), len(series)):
        pc = series[i - 1].close
        b = series[i]
        if pc <= 0:
            continue
        abs_r_pct = abs((b.close - pc) / pc) * 100.0
        turn_yi = (b.turnover / 1e8) if b.turnover > 0 else ((b.volume_lots * 100.0 * b.close) / 1e8)
        if turn_yi > 1e-4:
            amihud_samples.append(abs_r_pct / turn_yi)
    amihud = round(sum(amihud_samples) / len(amihud_samples), 4) if amihud_samples else 0.0

    # 5-day volume surge ratio
    vols = [float(b.volume_lots) for b in series[-6:] if b.volume_lots > 0]
    if len(vols) >= 2:
        prev_avg_v = sum(vols[:-1]) / len(vols[:-1])
        cur_v = max(float(snap.total_volume_lots), vols[-1])
        vol_ratio_5d = round(cur_v / prev_avg_v, 2) if prev_avg_v > 0 else 1.0
    else:
        vol_ratio_5d = snap.volume_ratio

    vwap_dev = round(((lp - snap.avg_price) / snap.avg_price) * 100.0, 2) if snap.avg_price > 0 else 0.0

    # Composite Multi-Pillar Alpha Score (0..100)
    score = 50.0
    score += 10.0 if ma_align == "BULLISH" else (-10.0 if ma_align == "BEARISH" else 0.0)
    score += max(-12.0, min(12.0, ret_20d * 0.45))
    if rsi_14 < 32.0:
        score += 10.0  # oversold bounce bonus
    elif rsi_14 > 76.0:
        score -= 8.0   # overbought mean-reversion penalty
    score += max(-12.0, min(12.0, ms.obi_l5 * 14.0))
    score += max(-6.0, min(6.0, ms.microprice_skew_bps * 0.7))
    if ms.vpin_toxicity > 0.75:
        score -= 6.0
    alpha_score = round(max(0.0, min(100.0, score)), 1)

    if ma_align == "BULLISH" and ms.obi_l5 > 0.15 and rsi_14 < 75.0:
        regime = "多头趋势与盘口买压共振"
    elif rsi_14 <= 32.0 or boll_z <= -1.8:
        regime = "超跌均值回归窗口"
    elif rsi_14 >= 75.0 or boll_z >= 2.0:
        regime = "短期高位过热预警"
    elif ms.obi_l5 >= 0.25 or ms.microprice_skew_bps >= 2.5:
        regime = "微观盘口买压占优"
    elif ms.obi_l5 <= -0.25:
        regime = "微观盘口抛压承重"
    else:
        regime = "多空均衡震荡"

    return QuantFactorsResponse(
        symbol=meta.symbol,
        name=meta.name,
        timestamp=time.time(),
        last_price=round(lp, 2),
        ret_1d_pct=ret_1d,
        ret_5d_pct=ret_5d,
        ret_20d_pct=ret_20d,
        ret_60d_pct=ret_60d,
        ma5=round(ma5, 2),
        ma10=round(ma10, 2),
        ma20=round(ma20, 2),
        ma60=round(ma60, 2),
        ma_alignment=ma_align,  # type: ignore[arg-type]
        dist_ma20_pct=dist_ma20,
        rsi_14=rsi_14,
        kdj_k=round(k_val, 2),
        kdj_d=round(d_val, 2),
        kdj_j=j_val,
        boll_zscore=boll_z,
        atr_14=atr_14,
        atr_pct=atr_pct,
        realized_vol_20d_ann_pct=rvol_ann,
        amihud_illiquidity=amihud,
        vol_ratio_5d=vol_ratio_5d,
        vwap_deviation_pct=vwap_dev,
        obi_l5=ms.obi_l5,
        microprice_skew_bps=ms.microprice_skew_bps,
        vpin_toxicity=ms.vpin_toxicity,
        band_1pct_rmb=ms.band_1pct_rmb,
        composite_alpha_score=alpha_score,
        signal_regime=regime,
    )


def _walk_instant_sell_book(bids: list, qty: int, ref_price: float) -> tuple[float, float, float]:
    """Return (fillable_rmb, unfillable_rmb, slippage_rmb) for dumping `qty` shares into live L2 bids."""
    rem = qty
    filled_shares = 0
    filled_rmb = 0.0
    for lvl in bids:
        if rem <= 0:
            break
        take = min(rem, lvl.volume)
        if take > 0:
            filled_shares += take
            filled_rmb += take * lvl.price
            rem -= take
    unfillable_rmb = round(rem * ref_price, 2)
    slippage_rmb = round(max(0.0, filled_shares * ref_price - filled_rmb), 2)
    return round(filled_rmb, 2), unfillable_rmb, slippage_rmb


def compute_portfolio_stress_test(
    account_snap: AccountSnapshot,
    margin_status: MarginStatusResponse,
    metas: dict[str, StockMeta],
    orderbooks: dict[str, OrderBookSnapshot],
    bars_by_symbol: dict[str, list[KlineBar]],
    csi300_bars: list[KlineBar],
    shock_pcts: Optional[list[float]] = None,
) -> PortfolioStressTestResponse:
    """
    Institutional Portfolio Risk Analytics:
    - Real Beta vs CSI 300 (sh000300) & annualized portfolio volatility
    - Historical 1-day VaR 95%, VaR 99% & CVaR / Expected Shortfall 95%
    - Sector Exposure & Concentration HHI
    - Real-Time L2 Orderbook Instant-Liquidation Slippage & Illiquid Tail Risk
    - Multi-Scenario Market Crash Stress Matrix (with Margin Maintenance Ratio & <130% Margin Call detection!)
    """
    net_eq = max(1.0, margin_status.net_equity)
    total_assets = margin_status.total_assets
    total_liab = margin_status.total_liability
    positions = [p for p in account_snap.positions if p.total_qty > 0]
    total_mv = sum(p.market_value for p in positions)

    # CSI 300 daily return series by date
    csi_map: dict[str, float] = {}
    for i in range(1, len(csi300_bars)):
        p0, p1 = csi300_bars[i - 1].close, csi300_bars[i].close
        if p0 > 0 and p1 > 0:
            csi_map[csi300_bars[i].time[:10]] = (p1 - p0) / p0

    pos_risks: list[PositionRiskItem] = []
    sector_weights: dict[str, float] = {}
    stock_ret_maps: dict[str, dict[str, float]] = {}
    pos_betas: dict[str, float] = {}
    total_liq_slip = 0.0
    total_unfillable = 0.0

    for p in positions:
        sym = p.symbol
        meta = metas.get(sym)
        sector = meta.sector if meta else "综合"
        w_eq = (p.market_value / net_eq) * 100.0
        sector_weights[sector] = round(sector_weights.get(sector, 0.0) + w_eq, 2)

        bars = bars_by_symbol.get(sym) or []
        rmap: dict[str, float] = {}
        for i in range(1, len(bars)):
            p0, p1 = bars[i - 1].close, bars[i].close
            if p0 > 0 and p1 > 0:
                rmap[bars[i].time[:10]] = (p1 - p0) / p0
        stock_ret_maps[sym] = rmap

        # Beta vs CSI 300 on overlapping dates
        common = [d for d in rmap if d in csi_map]
        beta = 1.0
        if len(common) >= 10:
            xs = [csi_map[d] for d in common[-60:]]
            ys = [rmap[d] for d in common[-60:]]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            vx = sum((x - mx) ** 2 for x in xs)
            cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            if vx > 1e-10:
                beta = round(max(-1.0, min(3.0, cov / vx)), 2)
        pos_betas[sym] = beta

        # Realized vol of position
        rvals = list(rmap.values())[-30:]
        if len(rvals) >= 5:
            mr = sum(rvals) / len(rvals)
            vr = sum((r - mr) ** 2 for r in rvals) / max(1, len(rvals) - 1)
            vol_ann = round(math.sqrt(vr) * math.sqrt(242.0) * 100.0, 2)
        else:
            vol_ann = 25.0

        # Walk live L2 bid book to estimate instant liquidation cost
        ob = orderbooks.get(sym)
        ref_p = ob.last_price if ob and ob.last_price > 0 else p.last_price
        if ob:
            _, unfill_rmb, slip_rmb = _walk_instant_sell_book(ob.bids, p.total_qty, ref_p)
        else:
            unfill_rmb, slip_rmb = 0.0, 0.0
        total_liq_slip = round(total_liq_slip + slip_rmb, 2)
        total_unfillable = round(total_unfillable + unfill_rmb, 2)

        pos_risks.append(
            PositionRiskItem(
                symbol=sym,
                name=p.name,
                sector=sector,
                market_value=round(p.market_value, 2),
                weight_pct=round(w_eq, 2),
                beta_csi300=beta,
                vol_ann_pct=vol_ann,
                instant_liq_slippage_rmb=slip_rmb,
                unfillable_illiquid_rmb=unfill_rmb,
            )
        )

    pos_risks.sort(key=lambda x: x.market_value, reverse=True)
    weights_mv = [p.market_value / total_mv for p in positions] if total_mv > 0 else []
    hhi = round(sum(w * w for w in weights_mv), 4) if weights_mv else 0.0
    top1_pct = round(pos_risks[0].weight_pct, 2) if pos_risks else 0.0
    port_beta = (
        round(sum((p.market_value / net_eq) * pos_betas.get(p.symbol, 1.0) for p in positions), 3)
        if positions
        else 0.0
    )

    # Historical daily portfolio return series across all positions
    all_dates: set[str] = set()
    for rmap in stock_ret_maps.values():
        all_dates.update(rmap.keys())
    sorted_dates = sorted(all_dates)[-60:]
    port_daily_rets: list[float] = []
    for d in sorted_dates:
        day_pnl_frac = 0.0
        has_any = False
        for p in positions:
            r = stock_ret_maps.get(p.symbol, {}).get(d)
            if r is not None:
                day_pnl_frac += (p.market_value / net_eq) * r
                has_any = True
        if has_any:
            port_daily_rets.append(day_pnl_frac)

    if len(port_daily_rets) >= 5:
        mr = sum(port_daily_rets) / len(port_daily_rets)
        vr = sum((r - mr) ** 2 for r in port_daily_rets) / max(1, len(port_daily_rets) - 1)
        daily_std = math.sqrt(vr)
        port_vol_ann = round(daily_std * math.sqrt(242.0) * 100.0, 2)

        sorted_r = sorted(port_daily_rets)
        idx95 = max(0, int(math.floor(len(sorted_r) * 0.05)))
        idx99 = max(0, int(math.floor(len(sorted_r) * 0.01)))
        hist_var95 = max(0.0, -sorted_r[idx95])
        hist_var99 = max(0.0, -sorted_r[idx99])
        tail95 = sorted_r[: max(1, idx95 + 1)]
        hist_cvar95 = max(0.0, -(sum(tail95) / len(tail95)))

        # Blend historical with parametric Gaussian floor so calm windows don't understate risk,
        # and enforce strict coherent risk-measure ordering: VaR99 >= VaR95 and CVaR95 >= VaR95.
        var95_frac = max(hist_var95, 1.645 * daily_std)
        var99_frac = max(var95_frac, hist_var99, 2.326 * daily_std)
        cvar95_frac = max(var95_frac, hist_cvar95, 2.063 * daily_std)
    elif positions:
        # Fallback parametric estimate using 25% annualized stock vol
        daily_std = (0.25 / math.sqrt(242.0)) * (total_mv / net_eq)
        port_vol_ann = round(daily_std * math.sqrt(242.0) * 100.0, 2)
        var95_frac = 1.645 * daily_std
        var99_frac = 2.326 * daily_std
        cvar95_frac = 2.063 * daily_std
    else:
        port_vol_ann = 0.0
        var95_frac = var99_frac = cvar95_frac = 0.0

    # Stress-Test Scenarios (Beta-scaled and clamped to real A-share daily board limit!)
    shocks = shock_pcts if shock_pcts else [-3.0, -5.0, -7.0, -10.0, 5.0]
    scenarios: list[StressScenarioResult] = []
    for sh in shocks:
        proj_pnl = 0.0
        for p in positions:
            meta = metas.get(p.symbol)
            lim_pct = (meta.limit_pct * 100.0) if meta else 10.0
            beta = pos_betas.get(p.symbol, 1.0)
            stock_move = max(-lim_pct, min(lim_pct, sh * max(0.3, beta)))
            proj_pnl += p.market_value * (stock_move / 100.0)
        proj_pnl = round(proj_pnl, 2)
        proj_pnl_pct = round((proj_pnl / net_eq) * 100.0, 2)
        proj_assets = round(max(0.0, total_assets + proj_pnl), 2)
        proj_eq = round(proj_assets - total_liab, 2)
        proj_mr = round((proj_assets / total_liab) * 100.0, 2) if total_liab > 0 else None
        triggers_mc = bool(proj_mr is not None and proj_mr < 130.0)
        lbl = (
            f"极端跌停股灾 (大盘 {sh:+.1f}%)" if sh <= -9.5
            else f"千股跌停级冲击 (大盘 {sh:+.1f}%)" if sh <= -7.5
            else f"系统性大跌 (大盘 {sh:+.1f}%)" if sh <= -5.0
            else f"回调冲击 (大盘 {sh:+.1f}%)" if sh < 0
            else f"基准零冲击 (大盘 0.0%)" if abs(sh) < 1e-6
            else f"逼空大涨行情 (大盘 {sh:+.1f}%)" if sh >= 7.0
            else f"普涨脉冲 (大盘 {sh:+.1f}%)"
        )
        scenarios.append(
            StressScenarioResult(
                scenario_name=lbl,
                market_shock_pct=round(sh, 2),
                projected_pnl_rmb=proj_pnl,
                projected_pnl_pct=proj_pnl_pct,
                projected_net_equity=proj_eq,
                projected_maintenance_ratio_pct=proj_mr,
                triggers_margin_call=triggers_mc,
            )
        )

    return PortfolioStressTestResponse(
        timestamp=time.time(),
        net_equity=round(net_eq, 2),
        gross_exposure_rmb=round(total_mv, 2),
        gross_exposure_pct=round((total_mv / net_eq) * 100.0, 2),
        portfolio_beta_csi300=port_beta,
        portfolio_vol_ann_pct=port_vol_ann,
        var_95_1d_pct=round(var95_frac * 100.0, 2),
        var_95_1d_rmb=round(var95_frac * net_eq, 2),
        var_99_1d_pct=round(var99_frac * 100.0, 2),
        var_99_1d_rmb=round(var99_frac * net_eq, 2),
        cvar_95_1d_pct=round(cvar95_frac * 100.0, 2),
        cvar_95_1d_rmb=round(cvar95_frac * net_eq, 2),
        concentration_hhi=hhi,
        top1_weight_pct=top1_pct,
        instant_liquidation_slippage_rmb=total_liq_slip,
        unfillable_illiquid_rmb=total_unfillable,
        sector_weights_pct=sector_weights,
        position_risks=pos_risks,
        scenarios=scenarios,
    )


def compute_pairs_analysis(
    meta_a: StockMeta,
    bars_a: list[KlineBar],
    price_a: float,
    meta_b: StockMeta,
    bars_b: list[KlineBar],
    price_b: float,
    req: PairsAnalyzeRequest,
) -> PairsAnalyzeResponse:
    """
    Institutional Statistical Arbitrage / Pairs-Trading Spread Analytics:
    - Date-aligned log-price OLS hedge ratio (beta), R^2 & Pearson correlation
    - Ornstein-Uhlenbeck AR(1) mean-reversion half-life in trading days
    - Live Z-Score overlaid with real-time/SIM orderbook prices & actionable stat-arb signal
    """
    map_a = {b.time[:10]: b.close for b in bars_a if b.close > 0}
    map_b = {b.time[:10]: b.close for b in bars_b if b.close > 0}
    common = sorted(set(map_a.keys()) & set(map_b.keys()))[-req.lookback_days :]
    if len(common) < 15:
        raise ValueError(f"配对标的共同历史交易日不足（仅 {len(common)} 日，至少需要 15 日）")

    pa_list = [map_a[d] for d in common]
    pb_list = [map_b[d] for d in common]
    if price_a > 0:
        pa_list[-1] = price_a
    if price_b > 0:
        pb_list[-1] = price_b

    xs = [math.log(p) for p in pb_list]
    ys = [math.log(p) for p in pa_list]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))

    beta = (sxy / sxx) if sxx > 1e-12 else 1.0
    alpha = my - beta * mx
    corr = (sxy / math.sqrt(sxx * syy)) if (sxx > 1e-12 and syy > 1e-12) else 0.0
    r2 = corr * corr

    spreads = [y - (alpha + beta * x) for x, y in zip(xs, ys)]
    s_mean = sum(spreads) / n
    s_var = sum((s - s_mean) ** 2 for s in spreads) / max(1, n - 1)
    s_std = math.sqrt(s_var)
    zscores = [((s - s_mean) / s_std) if s_std > 1e-9 else 0.0 for s in spreads]

    # Ornstein-Uhlenbeck AR(1) mean-reversion half-life: ds_t = a + lam * s_{t-1}
    s_lag = spreads[:-1]
    ds = [spreads[i] - spreads[i - 1] for i in range(1, n)]
    ml = sum(s_lag) / len(s_lag)
    md = sum(ds) / len(ds)
    v_lag = sum((v - ml) ** 2 for v in s_lag)
    cov_ld = sum((v - ml) * (d - md) for v, d in zip(s_lag, ds))
    lam = (cov_ld / v_lag) if v_lag > 1e-12 else 0.0
    half_life: Optional[float] = None
    if lam < -1e-4:
        hl = -math.log(2.0) / lam
        half_life = round(max(0.5, min(250.0, hl)), 2)

    cur_s = spreads[-1]
    cur_z = round(zscores[-1], 3)

    if cur_z <= -req.entry_z:
        signal = "LONG_A_SHORT_B"
        act_txt = f"价差显著低估 (Z={cur_z:+.2f} ≤ -{req.entry_z:.1f})：建议做多 {meta_a.name} / 对冲减持 {meta_b.name}"
    elif cur_z >= req.entry_z:
        signal = "SHORT_A_LONG_B"
        act_txt = f"价差显著高估 (Z={cur_z:+.2f} ≥ +{req.entry_z:.1f})：建议减持 {meta_a.name} / 做多 {meta_b.name}"
    elif abs(cur_z) <= req.exit_z:
        signal = "CLOSE_CONVERGED"
        act_txt = f"价差已回归均值收敛区 (|Z|={abs(cur_z):.2f} ≤ {req.exit_z:.1f})：适合平仓兑现配对收益"
    else:
        signal = "NEUTRAL"
        act_txt = f"价差处于中性观察区间 (Z={cur_z:+.2f})，等待偏离突破 ±{req.entry_z:.1f}σ"

    if r2 >= 0.55 and half_life is not None and half_life <= 22.0:
        qual = "STRONG"
    elif r2 >= 0.30 and half_life is not None and half_life <= 50.0:
        qual = "MODERATE"
    else:
        qual = "WEAK"

    hl_txt = f"半衰期 {half_life:.1f}日" if half_life is not None else "非显著均值回归"
    summary = f"{meta_a.name}/{meta_b.name} 对冲比 β={beta:.3f} · 相关性 {corr:+.2f} (R²={r2:.2f}) · {hl_txt} | {act_txt}"

    series = [
        PairsSpreadPoint(
            date=common[i],
            price_a=round(pa_list[i], 2),
            price_b=round(pb_list[i], 2),
            spread=round(spreads[i], 5),
            zscore=round(zscores[i], 3),
        )
        for i in range(max(0, n - 45), n)
    ]
    z_crossings = 0
    for i in range(1, len(series)):
        z_prev, z_cur = series[i - 1].zscore, series[i].zscore
        if (z_prev < 0 <= z_cur) or (z_prev > 0 >= z_cur):
            z_crossings += 1
    max_abs_z = round(max((abs(pt.zscore) for pt in series), default=abs(cur_z)), 3)

    return PairsAnalyzeResponse(
        symbol_a=meta_a.symbol,
        name_a=meta_a.name,
        symbol_b=meta_b.symbol,
        name_b=meta_b.name,
        aligned_days=n,
        hedge_ratio_beta=round(beta, 4),
        intercept_alpha=round(alpha, 5),
        r_squared=round(r2, 4),
        pearson_corr=round(corr, 4),
        half_life_days=half_life,
        spread_mean=round(s_mean, 5),
        spread_std=round(s_std, 5),
        current_spread=round(cur_s, 5),
        current_zscore=cur_z,
        z_crossing_count=z_crossings,
        max_abs_zscore=max_abs_z,
        signal=signal,  # type: ignore[arg-type]
        cointegration_quality=qual,  # type: ignore[arg-type]
        summary=summary,
        series=series,
    )
