from __future__ import annotations

import math
from typing import Optional

from backend.models import (
    ExecutionScheduleOption,
    ExecutionSimRequest,
    ExecutionSimResponse,
    KlineBar,
    MicrostructureAnalyticsResponse,
    OrderBookSnapshot,
    OrderType,
    Side,
    SmartOrderSizeRequest,
    SmartOrderSizeResponse,
    StockMeta,
)


def _realized_daily_vol(bars: list[KlineBar]) -> float:
    closes = [b.close for b in bars[-30:] if b.close > 0]
    if len(closes) < 5:
        return 0.022  # 2.2% typical A-share daily volatility fallback
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
    if len(rets) < 3:
        return 0.022
    m = sum(rets) / len(rets)
    var = sum((r - m) ** 2 for r in rets) / max(1, len(rets) - 1)
    return max(0.006, min(0.085, math.sqrt(var)))


def _almgren_chriss_weights(n: int, kappa_t: float) -> list[float]:
    """Compute exact discrete Almgren-Chriss optimal liquidation/acquisition slice weights."""
    if n <= 1:
        return [1.0]
    if kappa_t < 0.05:
        return [round(1.0 / n, 4)] * n
    denom = math.sinh(kappa_t)
    if abs(denom) < 1e-9:
        return [round(1.0 / n, 4)] * n
    # Remaining inventory fraction x_k = sinh(kappa_t * (1 - k/n)) / sinh(kappa_t)
    xs = [math.sinh(kappa_t * (1.0 - k / n)) / denom for k in range(n + 1)]
    raw = [max(0.001, xs[k] - xs[k + 1]) for k in range(n)]
    tot = sum(raw)
    return [round(w / tot, 4) for w in raw]


def _ashare_u_weights(n: int) -> list[float]:
    raw: list[float] = []
    for i in range(n):
        u = i / max(1, n - 1)
        raw.append(0.65 + 1.55 * ((2.0 * u - 1.0) ** 2))
    tot = sum(raw)
    return [round(w / tot, 4) for w in raw]


def simulate_execution_schedules(
    meta: StockMeta,
    snap: OrderBookSnapshot,
    ms: MicrostructureAnalyticsResponse,
    bars: list[KlineBar],
    req: ExecutionSimRequest,
) -> ExecutionSimResponse:
    """
    Almgren-Chriss Pre-Trade Optimal Execution & Implementation Shortfall Simulator:
    Calibrated directly to live L2 orderbook depth, Kyle's Lambda (`band_1pct_rmb`),
    20-day realized daily volatility, and A-share 240-minute session liquidity.
    Compares INSTANT_SWEEP, TWAP, VWAP (A-Share U-Curve), POV (15%), and ALMGREN_CHRISS_OPT.
    """
    ref_p = snap.last_price if snap.last_price > 0 else meta.prev_close
    order_rmb = round(ref_p * req.quantity, 2)
    adv_yi = meta.daily_turnover_yi if meta.daily_turnover_yi > 0 else 2.5
    adv_rmb = round(adv_yi * 1e8, 2)
    pct_adv = round((order_rmb / max(1.0, adv_rmb)) * 100.0, 3)

    sigma_day = _realized_daily_vol(bars)
    sigma_min = sigma_day / math.sqrt(240.0)  # A-share continuous session = 240 trading minutes
    band_1pct = ms.band_1pct_rmb if ms.band_1pct_rmb > 0 else max(300_000.0, adv_rmb * 0.004)
    half_spread_bps = max(0.5, ms.spread_bps * 0.5)

    # Risk-aversion weight translating 1-sigma timing risk (bps) into certainty-equivalent utility bps
    risk_mult = {"PASSIVE": 0.25, "BALANCED": 0.60, "URGENT": 1.25}[req.urgency]

    # Permanent impact (linear in order size / ADV^0.85, empirically ~10-40 bps per 1% ADV in A-shares)
    base_perm_bps = min(450.0, 32.0 * ((order_rmb / max(1.0, adv_rmb)) ** 0.72) * (sigma_day / 0.02))

    # Helper to compute Almgren-Chriss temporary impact + timing variance for any discrete schedule
    # Temporary impact scales super-linearly (power 0.65) with per-slice participation rate against horizon liquidity
    def _eval_schedule(
        strategy: str,
        label: str,
        weights: list[float],
        duration_min: float,
        liq_boost_mult: float = 1.0,
    ) -> ExecutionScheduleOption:
        n_sl = len(weights)
        dt_min = max(0.25, duration_min / max(1, n_sl))
        # Natural market volume available per slice (RMB)
        slice_mkt_rmb = max(50_000.0, (adv_rmb * (dt_min / 240.0)) * liq_boost_mult)
        # Impact per slice using Kyle's Lambda & square-root temporary impact law
        weighted_temp_bps = 0.0
        rem_frac = 1.0
        var_sum = 0.0
        max_part = 0.0
        for w in weights:
            sl_rmb = order_rmb * w
            part = sl_rmb / slice_mkt_rmb
            max_part = max(max_part, part)
            # Combine book-capacity impact (band_1pct) with temporary participation rate impact
            kyle_bps = (sl_rmb / max(100_000.0, band_1pct)) * 100.0 * 0.42
            sqrt_bps = (sigma_day * 10_000.0) * 0.35 * (part ** 0.62)
            sl_temp = min(600.0, 0.55 * kyle_bps + 0.45 * sqrt_bps)
            weighted_temp_bps += w * sl_temp
            # Timing risk accumulated while holding remaining inventory `rem_frac` over `dt_min`
            var_sum += (rem_frac ** 2) * (sigma_min ** 2) * dt_min
            rem_frac = max(0.0, rem_frac - w)

        timing_std_bps = round(math.sqrt(max(0.0, var_sum)) * 10_000.0, 2)
        # Permanent impact slightly lower for patient schedules due to lower information leakage
        perm_scale = 1.18 if strategy == "INSTANT_SWEEP" else (0.94 if strategy in ("VWAP_ASHARE_U", "POV_15") else 1.0)
        perm_bps = round(base_perm_bps * perm_scale, 2)
        temp_bps = round(weighted_temp_bps, 2)
        spread_bps = round(half_spread_bps, 2)
        exp_is = round(spread_bps + temp_bps + perm_bps, 2)
        risk_adj = round(exp_is + risk_mult * timing_std_bps, 2)
        est_cost = round(order_rmb * (exp_is / 10_000.0), 2)
        avg_part_pct = round(min(100.0, (order_rmb / max(1.0, adv_rmb * (duration_min / 240.0))) * 100.0), 2)

        return ExecutionScheduleOption(
            strategy=strategy,  # type: ignore[arg-type]
            label=label,
            slices=n_sl,
            est_duration_min=round(duration_min, 1),
            participation_rate_pct=avg_part_pct,
            spread_cost_bps=spread_bps,
            temporary_impact_bps=temp_bps,
            permanent_impact_bps=perm_bps,
            expected_is_bps=exp_is,
            timing_risk_std_bps=timing_std_bps,
            risk_adjusted_score_bps=risk_adj,
            est_total_cost_rmb=est_cost,
            slice_weights=weights,
        )

    # 1. Instant Sweep (walk live visible book to capture authentic thin-book exhaustion!)
    opp_levels = snap.asks if req.side == Side.BUY else snap.bids
    vis_rmb = sum(l.price * l.volume for l in opp_levels[:10])
    inst_opt = _eval_schedule("INSTANT_SWEEP", "瞬时扫盘 (IOC 一次性吃单)", [1.0], duration_min=0.25, liq_boost_mult=1.0)
    if vis_rmb > 0 and order_rmb > vis_rmb * 0.9:
        # Penalize exhausting visible L10 book (vacuum slippage!)
        exhaust_ratio = min(5.0, order_rmb / vis_rmb)
        extra_bps = round(45.0 * (exhaust_ratio - 0.8), 2)
        inst_opt.temporary_impact_bps = round(inst_opt.temporary_impact_bps + extra_bps, 2)
        inst_opt.expected_is_bps = round(inst_opt.spread_cost_bps + inst_opt.temporary_impact_bps + inst_opt.permanent_impact_bps, 2)
        inst_opt.risk_adjusted_score_bps = round(inst_opt.expected_is_bps + risk_mult * inst_opt.timing_risk_std_bps, 2)
        inst_opt.est_total_cost_rmb = round(order_rmb * (inst_opt.expected_is_bps / 10_000.0), 2)

    # 2. TWAP (uniform schedule over horizon_minutes)
    n = req.slices
    twap_w = [round(1.0 / n, 4)] * n
    twap_opt = _eval_schedule("TWAP", f"均匀拆单 TWAP ({n}片 / {req.horizon_minutes:.0f}分钟)", twap_w, req.horizon_minutes)

    # 3. VWAP A-Share U-Curve (aligns slices with natural A-share open/close volume depth -> ~1.22x effective liquidity)
    vwap_w = _ashare_u_weights(n)
    vwap_opt = _eval_schedule("VWAP_ASHARE_U", f"A股U型量能剖面 VWAP ({n}片)", vwap_w, req.horizon_minutes, liq_boost_mult=1.24)

    # 4. POV 15% (duration scales dynamically to maintain 15% volume participation)
    pov_dur = max(3.0, min(240.0, (order_rmb / max(1.0, adv_rmb * 0.15)) * 240.0))
    pov_n = max(3, min(20, int(round(pov_dur / 3.0))))
    pov_w = [round(1.0 / pov_n, 4)] * pov_n
    pov_opt = _eval_schedule("POV_15", f"15% 跟量算法 POV (预计 {pov_dur:.0f}分钟)", pov_w, pov_dur, liq_boost_mult=1.12)

    # 5. Almgren-Chriss Optimal Trajectory (kappa_T calibrated to urgency & volatility vs impact ratio)
    kappa_t = {"PASSIVE": 0.45, "BALANCED": 1.35, "URGENT": 2.65}[req.urgency]
    ac_w = _almgren_chriss_weights(n, kappa_t)
    ac_opt = _eval_schedule("ALMGREN_CHRISS_OPT", f"Almgren-Chriss 最优前重轨迹 ({req.urgency})", ac_w, req.horizon_minutes, liq_boost_mult=1.18)

    options = [inst_opt, twap_opt, vwap_opt, pov_opt, ac_opt]
    best = min(options, key=lambda o: o.risk_adjusted_score_bps)
    savings_bps = round(max(0.0, inst_opt.expected_is_bps - best.expected_is_bps), 2)
    savings_rmb = round(order_rmb * (savings_bps / 10_000.0), 2)

    reason = (
        f"订单金额 ¥{order_rmb/1e4:.1f}万（占日成交额 {pct_adv:.2f}%，日波动 {sigma_day*100:.2f}%）；"
        f"在 {req.urgency} 紧迫度下推荐 **{best.strategy}**（预期执行落差 {best.expected_is_bps:.1f}bps ± {best.timing_risk_std_bps:.1f}bps），"
        f"较瞬时扫盘预计节省冲击成本约 {savings_bps:.1f}bps（¥{savings_rmb:,.0f}）。"
    )

    return ExecutionSimResponse(
        symbol=meta.symbol,
        name=meta.name,
        side=req.side,
        quantity=req.quantity,
        ref_price=round(ref_p, 2),
        order_notional_rmb=order_rmb,
        adv_rmb=adv_rmb,
        order_pct_of_adv=pct_adv,
        daily_vol_pct=round(sigma_day * 100.0, 2),
        band_1pct_rmb=round(band_1pct, 2),
        urgency=req.urgency,
        recommended_strategy=best.strategy,
        recommendation_reason=reason,
        options=options,
    )


def compute_smart_order_size(
    meta: StockMeta,
    book: object,
    snap: OrderBookSnapshot,
    cap_tier: str,
    source_mode: str,
    account_equity_rmb: float,
    available_cash_rmb: float,
    available_sell_qty: int,
    req: SmartOrderSizeRequest,
    margin_applied: bool = False,
    extra_warnings: Optional[list[str]] = None,
) -> SmartOrderSizeResponse:
    """
    Liquidity-Aware Institutional Smart Order Sizer (风控预算 + 现金/两融/T+1持仓 + 盘口滑点与深度四重约束测算器):
    Binary-searches the actual L2 orderbook via `preview_match` so small/micro-caps (e.g. ST华谊)
    never get accidentally smashed with oversized clips, while automatically suggesting ICEBERG/TWAP/VWAP
    and strictly honoring STAR >=200-share & odd-lot full-clearance rules!
    """
    is_buy = req.side == Side.BUY
    opp_levels = snap.asks if is_buy else snap.bids
    ref_p = (opp_levels[0].price if opp_levels else snap.last_price) or meta.prev_close
    ref_p = max(0.01, float(ref_p))
    l5_rmb = round(sum(l.price * l.volume for l in opp_levels[:5]), 2)
    l1_rmb = (opp_levels[0].price * opp_levels[0].volume) if opp_levels else 0.0

    # Authentic A-share board lot rules:
    # STAR 688: >= 200 shares + 1-share increments for both BUY and partial SELL (odd-lot <200 must clear in full)
    # Main/ChiNext/BSE/ST: 100-share lots for BUY & partial SELL (odd-lot <100 must clear in full)
    is_star = meta.board == "STAR"
    min_lot = 200 if is_star else 100
    avail_sell_int = max(0, int(available_sell_qty))
    is_odd_lot_sell = (not is_buy) and (0 < avail_sell_int < min_lot)

    def _round_qty(raw_sh: float) -> int:
        if raw_sh <= 0:
            return 0
        if is_buy:
            if is_star:
                q_int = int(raw_sh)
                return q_int if q_int >= 200 else 0
            return (int(raw_sh) // 100) * 100
        # Sell side: allow odd-lot full clearance if selling all available shares;
        # STAR board requires >=200 shares in 1-share increments for partial sells.
        q_int = int(raw_sh)
        if avail_sell_int > 0 and q_int >= avail_sell_int:
            return avail_sell_int
        if is_star:
            if q_int >= 200:
                return q_int
            return avail_sell_int if 0 < avail_sell_int < 200 else 0
        return (q_int // 100) * 100

    # 1. Risk-budget notional = equity * (risk_budget_pct / stop_loss_pct)
    if req.target_notional_rmb is not None:
        risk_notional = float(req.target_notional_rmb)
    else:
        risk_notional = max(0.0, account_equity_rmb * (req.risk_budget_pct / max(0.5, req.stop_loss_pct)))
    risk_qty = _round_qty(risk_notional / ref_p)

    # 2. Account cash / T+1 sellable cap
    if is_buy:
        acct_cap_rmb = max(0.0, available_cash_rmb * 0.996)
        acct_qty = _round_qty(acct_cap_rmb / ref_p)
    else:
        acct_qty = avail_sell_int

    # 3. Book depth participation cap (% of top-5 visible depth)
    depth_cap_rmb = l5_rmb * (req.max_book_participation_pct / 100.0) if l5_rmb > 0 else 0.0
    depth_qty = _round_qty(depth_cap_rmb / ref_p)

    # 4. Binary-search exact max quantity whose L2 sweep slippage <= max_slippage_bps!
    def _eval_slip(q_test: int) -> tuple[float, float, int]:
        if q_test <= 0:
            return 0.0, ref_p, 0
        pv = book.preview_match(req.side, OrderType.MARKET_IOC, None, q_test)  # type: ignore[attr-defined]
        filled = int(pv["immediate_fill_qty"])
        if filled < q_test:
            return 9999.0, float(pv["est_avg_price"] or ref_p), filled
        bench = float(pv["benchmark_price"] or ref_p)
        avg_p = float(pv["est_avg_price"] or bench)
        slip = (((avg_p - bench) / bench) * 10_000.0) if is_buy else (((bench - avg_p) / bench) * 10_000.0)
        return max(0.0, round(slip, 2)), round(avg_p, 3), filled

    warnings: list[str] = list(extra_warnings or [])

    if is_odd_lot_sell:
        # Exchange rule: remaining odd-lot (<200 on STAR or <100 on other boards) must be sold all at once
        slip_qty = acct_qty if opp_levels else 0
        depth_qty = acct_qty if opp_levels else 0
        rec_qty = acct_qty
        binding = "POSITION_T1_LIMIT"
        warnings.append(
            f"当前可卖零股 {acct_qty} 股不足单笔起卖门槛（{min_lot}股），按A股规则须一次性全部清仓卖出。"
        )
    else:
        hi_search = max(min_lot, min(max(risk_qty, depth_qty, min_lot), max(acct_qty, min_lot)))
        if not is_buy:
            hi_search = min(hi_search, acct_qty)
        slip_qty = 0
        if opp_levels and hi_search >= min_lot and (is_buy or acct_qty >= min_lot):
            lo_s, hi_s = min_lot, hi_search
            s_min, _, f_min = _eval_slip(min_lot)
            if f_min >= min_lot and s_min <= req.max_slippage_bps:
                slip_qty = min_lot
                while lo_s <= hi_s:
                    mid_raw = (lo_s + hi_s) // 2
                    mid_q = _round_qty(mid_raw)
                    if mid_q < min_lot:
                        break
                    sl_m, _, fl_m = _eval_slip(mid_q)
                    if fl_m >= mid_q and sl_m <= req.max_slippage_bps:
                        slip_qty = max(slip_qty, mid_q)
                        lo_s = mid_q + (1 if is_star else 100)
                    else:
                        hi_s = mid_q - (1 if is_star else 100)

        # Combine all 4 constraints & identify binding constraint
        candidates: list[tuple[str, int]] = [
            ("RISK_BUDGET", risk_qty),
            ("CASH_LIMIT" if is_buy else "POSITION_T1_LIMIT", acct_qty),
            ("BOOK_DEPTH_CAP", depth_qty),
            ("SLIPPAGE_CAP", slip_qty),
        ]
        binding, rec_qty = min(candidates, key=lambda kv: kv[1])
        if rec_qty <= 0 and acct_qty >= min_lot and opp_levels:
            rec_qty = min_lot
            binding = "BOARD_MIN_LOT"
        # Final board-compliance guard on partial SELL
        if not is_buy and rec_qty > 0 and rec_qty != acct_qty:
            if is_star and rec_qty < 200:
                rec_qty = 200 if acct_qty >= 200 else acct_qty
            elif (not is_star) and (rec_qty % 100 != 0):
                rec_qty = (rec_qty // 100) * 100
                if rec_qty <= 0 and acct_qty >= 100:
                    rec_qty = 100

    exp_slip, est_avg, _ = _eval_slip(rec_qty) if rec_qty > 0 else (0.0, ref_p, 0)
    if exp_slip >= 9999.0:
        exp_slip = 0.0
    rec_notional = round(rec_qty * est_avg, 2)
    liq_cap_rmb = round(min(depth_qty, slip_qty) * ref_p, 2)
    part_pct = round((rec_notional / l5_rmb) * 100.0, 1) if l5_rmb > 0 else 0.0

    # Recommend optimal execution algorithm based on footprint vs L1 & L5 depth
    if not opp_levels:
        rec_algo = "LIMIT"
        slices = 1
        warnings.append("当前对手盘空档（可能涨跌停封死），仅可挂限价单排队。")
    elif risk_notional > max(1.0, l5_rmb * 0.65):
        rec_algo = "VWAP" if cap_tier in ("MID", "MEGA") else "TWAP"
        slices = max(3, min(15, int(math.ceil(risk_notional / max(50_000.0, l5_rmb * 0.25)))))
        warnings.append(
            f"原风险预算金额 ¥{risk_notional/1e4:.1f}万超过当前五档深度 65%（¥{l5_rmb/1e4:.1f}万），强烈建议拆分为 {slices} 笔 {rec_algo} 执行防打穿盘口！"
        )
    elif rec_notional > max(1.0, l1_rmb * 0.85) and rec_qty >= 400:
        rec_algo = "ICEBERG"
        slices = max(2, min(8, int(math.ceil(rec_notional / max(30_000.0, l1_rmb * 0.5)))))
        warnings.append("单笔金额接近或超过一档深度，建议使用冰山单 (ICEBERG) 隐藏大单意图防做市商抢跑。")
    elif exp_slip <= 10.0:
        rec_algo = "BEST_5_IOC"
        slices = 1
    else:
        rec_algo = "LIMIT"
        slices = 2

    if cap_tier == "MICRO":
        warnings.append("微盘低流动性标的（MICRO），盘口承接脆弱且易触发做市商撤单，建议严控单笔敞口。")

    margin_tag = "⚡融资口径 " if margin_applied else ""
    summary = (
        f"[{cap_tier}/{source_mode}] {margin_tag}{meta.name}({meta.symbol}) {req.side.value} 建议单笔 {rec_qty}股 (约 ¥{rec_notional/1e4:.2f}万)，"
        f"预计滑点 {exp_slip:.1f}bp（占五档深度 {part_pct:.1f}%），主约束「{binding}」，推荐执行方式 **{rec_algo}**"
        + (f"（建议拆 {slices} 笔）。" if slices > 1 else "。")
    )
    entry_px = est_avg if est_avg > 0 else ref_p
    sl_px = round(max(0.01, entry_px * (1.0 - req.stop_loss_pct / 100.0)), 2) if is_buy else round(entry_px * (1.0 + req.stop_loss_pct / 100.0), 2)
    tp_px = round(entry_px * (1.0 + req.take_profit_pct / 100.0), 2) if is_buy else round(max(0.01, entry_px * (1.0 - req.take_profit_pct / 100.0)), 2)
    max_loss_rmb = round(abs(entry_px - sl_px) * rec_qty, 2)
    target_profit_rmb = round(abs(tp_px - entry_px) * rec_qty, 2)
    rr_ratio = round(target_profit_rmb / max(1e-6, max_loss_rmb), 2) if max_loss_rmb > 0 else round(req.take_profit_pct / max(0.1, req.stop_loss_pct), 2)
    return SmartOrderSizeResponse(
        symbol=meta.symbol,
        name=meta.name,
        board=meta.board,
        cap_tier=cap_tier,
        side=req.side,
        source_mode=source_mode,
        ref_price=round(ref_p, 2),
        account_equity_rmb=round(account_equity_rmb, 2),
        available_cash_rmb=round(available_cash_rmb, 2),
        margin_buying_power_applied=margin_applied,
        risk_budget_notional_rmb=round(risk_notional, 2),
        liquidity_capped_notional_rmb=liq_cap_rmb,
        recommended_quantity=rec_qty,
        recommended_notional_rmb=rec_notional,
        expected_slippage_bps=exp_slip,
        est_avg_price=round(est_avg, 2),
        l5_depth_rmb=l5_rmb,
        book_participation_pct=part_pct,
        binding_constraint=binding,  # type: ignore[arg-type]
        recommended_algo=rec_algo,  # type: ignore[arg-type]
        suggested_slices=slices,
        stop_loss_price=sl_px,
        take_profit_price=tp_px,
        max_loss_rmb=max_loss_rmb,
        target_profit_rmb=target_profit_rmb,
        risk_reward_ratio=rr_ratio,
        warnings=warnings,
        summary=summary,
    )
