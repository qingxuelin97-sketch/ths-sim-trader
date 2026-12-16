from __future__ import annotations

import math
import time
from typing import Optional

from backend.models import (
    AccountSnapshot,
    CorrelationMatrixResponse,
    CorrelationSymbolStat,
    KlineBar,
    OrderBookSnapshot,
    RebalanceLegPlan,
    RebalanceRequest,
    Side,
    StockMeta,
)


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    vx = sum((xs[i] - mx) ** 2 for i in range(n))
    vy = sum((ys[i] - my) ** 2 for i in range(n))
    denom = math.sqrt(vx * vy)
    return round(cov / denom, 4) if denom > 1e-12 else 0.0


def compute_correlation_matrix(
    metas: dict[str, StockMeta],
    bars_by_symbol: dict[str, list[KlineBar]],
    csi300_bars: list[KlineBar],
    lookback_days: int = 60,
) -> CorrelationMatrixResponse:
    """
    Compute cross-sectional Pearson return correlation matrix, annualized return/volatility,
    Beta vs CSI 300, Sharpe ratio, and most/least correlated pairs across a multi-symbol universe.
    """
    syms = [s for s, bl in bars_by_symbol.items() if len(bl) >= 10]
    if len(syms) < 2:
        raise ValueError("相关性矩阵至少需要 2 个有效历史 K 线标的")

    # Build daily return maps
    ret_maps: dict[str, dict[str, float]] = {}
    for s in syms:
        bars = bars_by_symbol[s]
        rmap: dict[str, float] = {}
        for i in range(1, len(bars)):
            p0, p1 = bars[i - 1].close, bars[i].close
            if p0 > 0 and p1 > 0:
                rmap[bars[i].time[:10]] = (p1 - p0) / p0
        ret_maps[s] = rmap

    csi_map: dict[str, float] = {}
    for i in range(1, len(csi300_bars)):
        p0, p1 = csi300_bars[i - 1].close, csi300_bars[i].close
        if p0 > 0 and p1 > 0:
            csi_map[csi300_bars[i].time[:10]] = (p1 - p0) / p0

    common = set(ret_maps[syms[0]].keys())
    for s in syms[1:]:
        common &= set(ret_maps[s].keys())
    ordered = sorted(common)[-lookback_days:]
    if len(ordered) < 10:
        raise ValueError(f"标的公共交易日不足（仅 {len(ordered)} 日，至少需要 10 日）")

    series: dict[str, list[float]] = {s: [ret_maps[s][d] for d in ordered] for s in syms}
    matrix: dict[str, dict[str, float]] = {}
    pairs_flat: list[tuple[float, str, str]] = []

    for i, s1 in enumerate(syms):
        matrix[s1] = {}
        for j, s2 in enumerate(syms):
            if s1 == s2:
                matrix[s1][s2] = 1.0
            else:
                c = _pearson(series[s1], series[s2])
                matrix[s1][s2] = c
                if j > i:
                    pairs_flat.append((c, s1, s2))

    stats: list[CorrelationSymbolStat] = []
    for s in syms:
        rs = series[s]
        n = len(rs)
        mr = sum(rs) / n
        vr = sum((r - mr) ** 2 for r in rs) / max(1, n - 1)
        std_d = math.sqrt(vr)
        ann_ret = round(mr * 242.0 * 100.0, 2)
        ann_vol = round(std_d * math.sqrt(242.0) * 100.0, 2)
        sharpe = round((mr / std_d) * math.sqrt(242.0), 2) if std_d > 1e-9 else 0.0

        # Beta vs CSI 300
        csi_common = [d for d in ordered if d in csi_map]
        beta = 1.0
        if len(csi_common) >= 8:
            xs = [csi_map[d] for d in csi_common]
            ys = [ret_maps[s][d] for d in csi_common]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            vx = sum((x - mx) ** 2 for x in xs)
            cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            if vx > 1e-10:
                beta = round(max(-1.5, min(3.5, cov / vx)), 2)

        peer_corrs = [matrix[s][o] for o in syms if o != s]
        avg_peer = round(sum(peer_corrs) / len(peer_corrs), 4) if peer_corrs else 0.0
        meta = metas.get(s)
        stats.append(
            CorrelationSymbolStat(
                symbol=s,
                name=meta.name if meta else s,
                sector=meta.sector if meta else "综合",
                ann_return_pct=ann_ret,
                ann_vol_pct=ann_vol,
                beta_csi300=beta,
                sharpe_ratio=sharpe,
                avg_peer_corr=avg_peer,
            )
        )

    pairs_flat.sort(key=lambda x: x[0], reverse=True)
    most_pair = (
        {"symbol_a": pairs_flat[0][1], "symbol_b": pairs_flat[0][2], "corr": pairs_flat[0][0]}
        if pairs_flat
        else {}
    )
    least_pair = (
        {"symbol_a": pairs_flat[-1][1], "symbol_b": pairs_flat[-1][2], "corr": pairs_flat[-1][0]}
        if pairs_flat
        else {}
    )

    return CorrelationMatrixResponse(
        timestamp=time.time(),
        aligned_days=len(ordered),
        symbols=syms,
        correlation_matrix=matrix,
        symbol_stats=stats,
        most_correlated_pair=most_pair,
        least_correlated_pair=least_pair,
    )


def compute_rebalance_plan(
    account_snap: AccountSnapshot,
    metas: dict[str, StockMeta],
    orderbooks: dict[str, OrderBookSnapshot],
    bars_by_symbol: dict[str, list[KlineBar]],
    alpha_scores: dict[str, float],
    req: RebalanceRequest,
    normalized_targets: list[str],
    normalized_custom_weights: dict[str, float],
) -> tuple[dict[str, float], list[RebalanceLegPlan], float, float]:
    """
    Compute A-share compliant portfolio rebalance plan (SELL legs ordered BEFORE BUY legs
    so freed proceeds fund buys cleanly, obeying 100-share / STAR >=200 lots & T+1 available qty).
    Returns (target_weights_pct, ordered_legs, total_sell_rmb, total_buy_rmb).
    """
    equity = max(1.0, account_snap.total_equity)
    investable_frac = max(0.0, min(1.0, (100.0 - req.cash_reserve_pct) / 100.0))

    # 1. Resolve raw target weights according to weighting scheme
    # If caller passed custom target_weights while leaving weighting_mode at default EQUAL_WEIGHT,
    # automatically honor the supplied custom weights instead of silently falling back to equal weight!
    effective_mode = (
        "CUSTOM"
        if (normalized_custom_weights and req.weighting_mode == "EQUAL_WEIGHT")
        else req.weighting_mode
    )
    raw_w: dict[str, float] = {}
    if effective_mode == "CUSTOM" and normalized_custom_weights:
        for s, w in normalized_custom_weights.items():
            if w > 0:
                raw_w[s] = float(w)
    elif effective_mode == "INVERSE_VOL":
        for s in normalized_targets:
            bars = bars_by_symbol.get(s) or []
            rets = [
                (bars[i].close - bars[i - 1].close) / bars[i - 1].close
                for i in range(max(1, len(bars) - 25), len(bars))
                if bars[i - 1].close > 0
            ]
            if len(rets) >= 5:
                mr = sum(rets) / len(rets)
                vr = sum((r - mr) ** 2 for r in rets) / max(1, len(rets) - 1)
                vol = max(0.005, math.sqrt(vr))
            else:
                vol = 0.02
            raw_w[s] = 1.0 / vol
    elif req.weighting_mode == "ALPHA_SCORE":
        for s in normalized_targets:
            raw_w[s] = max(10.0, float(alpha_scores.get(s, 50.0)))
    else:
        # EQUAL_WEIGHT
        for s in normalized_targets:
            raw_w[s] = 1.0

    w_sum = sum(raw_w.values())
    if w_sum <= 1e-9:
        raise ValueError("目标持仓权重和必须大于 0")
    target_frac: dict[str, float] = {s: (w / w_sum) * investable_frac for s, w in raw_w.items()}
    target_weights_pct: dict[str, float] = {s: round(f * 100.0, 2) for s, f in target_frac.items()}

    # 2. Build universe including held positions (to liquidate unlisted if requested)
    pos_map = {p.symbol: p for p in account_snap.positions if p.total_qty > 0}
    all_syms = list(target_frac.keys())
    if req.liquidate_unlisted:
        for sym in pos_map:
            if sym not in target_frac:
                all_syms.append(sym)
                target_frac[sym] = 0.0
                target_weights_pct[sym] = 0.0

    sell_legs: list[RebalanceLegPlan] = []
    buy_legs: list[RebalanceLegPlan] = []
    hold_legs: list[RebalanceLegPlan] = []
    tot_sell = 0.0
    tot_buy = 0.0

    for sym in all_syms:
        meta = metas.get(sym)
        ob = orderbooks.get(sym)
        pos = pos_map.get(sym)
        cur_mv = pos.market_value if pos else 0.0
        cur_w = round((cur_mv / equity) * 100.0, 2)
        tgt_w = target_weights_pct.get(sym, 0.0)
        tgt_mv = equity * target_frac.get(sym, 0.0)
        delta_rmb = round(tgt_mv - cur_mv, 2)
        drift_pct = round(tgt_w - cur_w, 2)
        ref_price = (
            ob.last_price if (ob and ob.last_price > 0)
            else (pos.last_price if (pos and pos.last_price > 0) else (meta.prev_close if meta else 0.0))
        )
        name = meta.name if meta else (pos.name if pos else sym)

        if ref_price <= 0 or abs(delta_rmb) < req.min_trade_rmb:
            hold_legs.append(
                RebalanceLegPlan(
                    symbol=sym,
                    name=name,
                    current_weight_pct=cur_w,
                    target_weight_pct=tgt_w,
                    drift_pct=drift_pct,
                    action="HOLD",
                    planned_quantity=0,
                    ref_price=round(ref_price, 2),
                    est_notional_rmb=0.0,
                    status="SKIPPED_DUST",
                    message=f"偏离额 ¥{abs(delta_rmb):,.0f} 小于最小调仓阈值 ¥{req.min_trade_rmb:,.0f}",
                )
            )
            continue

        if delta_rmb < 0:
            # SELL leg (strictly respects T+1 available_qty AND SSE STAR >=200 / odd-lot clearance rules!)
            avail_qty = pos.available_qty if pos else 0
            raw_sell = int(abs(delta_rmb) // ref_price)
            board = meta.board if meta else ("STAR" if sym.startswith(("sh688", "sh689")) else "MAIN")
            if board == "STAR":
                if avail_qty <= 0:
                    qty = 0
                elif avail_qty < 200:
                    # SSE STAR mandatory odd-lot full clearance when < 200 available
                    qty = avail_qty if (tgt_w == 0.0 or raw_sell >= int(avail_qty * 0.7)) else 0
                elif pos and tgt_w == 0.0 and avail_qty == pos.total_qty:
                    qty = avail_qty
                elif raw_sell >= 200:
                    qty = min(avail_qty, raw_sell)
                elif abs(delta_rmb) >= ref_price * 200 * 0.7:
                    qty = 200
                else:
                    qty = 0
            else:
                # Non-STAR: 100-share lots, or mandatory full clearance if holding odd lot < 100
                if avail_qty <= 0:
                    qty = 0
                elif avail_qty < 100:
                    qty = avail_qty if (tgt_w == 0.0 or raw_sell >= int(avail_qty * 0.7)) else 0
                elif pos and tgt_w == 0.0 and avail_qty == pos.total_qty:
                    qty = avail_qty
                else:
                    qty = min(avail_qty, (raw_sell // 100) * 100)
                    if qty == 0 and avail_qty >= 100 and abs(delta_rmb) >= ref_price * 100 * 0.7:
                        qty = 100
            if qty <= 0:
                min_sell_lbl = "科创板最小卖出200股" if board == "STAR" else "1 手"
                msg = (
                    f"受 A 股 T+1 限制当日买入不可卖出（持仓 {pos.total_qty if pos else 0} 股，可卖 0 股）"
                    if (pos and pos.total_qty > 0 and avail_qty == 0)
                    else f"减持金额不足{min_sell_lbl}或无可卖持仓"
                )
                hold_legs.append(
                    RebalanceLegPlan(
                        symbol=sym, name=name, current_weight_pct=cur_w, target_weight_pct=tgt_w,
                        drift_pct=drift_pct, action="HOLD", planned_quantity=0,
                        ref_price=round(ref_price, 2), est_notional_rmb=0.0,
                        status="BLOCKED_T1" if (pos and avail_qty == 0) else "SKIPPED_DUST",
                        message=msg,
                    )
                )
                continue
            est_amt = round(qty * ref_price, 2)
            tot_sell = round(tot_sell + est_amt, 2)
            sell_legs.append(
                RebalanceLegPlan(
                    symbol=sym, name=name, current_weight_pct=cur_w, target_weight_pct=tgt_w,
                    drift_pct=drift_pct, action="SELL", planned_quantity=qty,
                    ref_price=round(ref_price, 2), est_notional_rmb=est_amt,
                    status="PLANNED",
                    message=f"先卖减仓 {qty}股（权重 {cur_w:.1f}% → {tgt_w:.1f}%）",
                )
            )
        else:
            # BUY leg (strictly obeys A-share 100-share lot or STAR >=200 rules!)
            raw_buy = int(delta_rmb // ref_price)
            board = meta.board if meta else "MAIN"
            qty = (raw_buy if raw_buy >= 200 else 0) if board == "STAR" else ((raw_buy // 100) * 100)
            if qty <= 0:
                hold_legs.append(
                    RebalanceLegPlan(
                        symbol=sym, name=name, current_weight_pct=cur_w, target_weight_pct=tgt_w,
                        drift_pct=drift_pct, action="HOLD", planned_quantity=0,
                        ref_price=round(ref_price, 2), est_notional_rmb=0.0,
                        status="SKIPPED_DUST",
                        message=f"目标增持额 ¥{delta_rmb:,.0f} 不足最小买入单位（现价 ¥{ref_price:.2f}）",
                    )
                )
                continue
            est_amt = round(qty * ref_price, 2)
            tot_buy = round(tot_buy + est_amt, 2)
            buy_legs.append(
                RebalanceLegPlan(
                    symbol=sym, name=name, current_weight_pct=cur_w, target_weight_pct=tgt_w,
                    drift_pct=drift_pct, action="BUY", planned_quantity=qty,
                    ref_price=round(ref_price, 2), est_notional_rmb=est_amt,
                    status="PLANNED",
                    message=f"增持买入 {qty}股（权重 {cur_w:.1f}% → {tgt_w:.1f}%）",
                )
            )

    sell_legs.sort(key=lambda x: x.est_notional_rmb, reverse=True)
    buy_legs.sort(key=lambda x: x.est_notional_rmb, reverse=True)
    return target_weights_pct, sell_legs + buy_legs + hold_legs, tot_sell, tot_buy
