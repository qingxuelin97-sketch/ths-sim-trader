from __future__ import annotations

import math
import time
from typing import Any, Optional

from backend.models import (
    AbnormalMonitorResponse,
    AccountTcaResponse,
    ExecutionQualityBucket,
    ExecutionQualityResponse,
    JournalEquityPoint,
    KlineBar,
    MicrostructureAnalyticsResponse,
    OrderBookSnapshot,
    OrderRecord,
    RoundTripTradeRecord,
    Side,
    StockMeta,
    SweepImpactPoint,
    SymbolPnlSummary,
    TcaAttributionItem,
    TickTrade,
    TradingJournalResponse,
)


def _walk_sweep_curve(
    levels: list[Any],
    ref_price: float,
    side: Side,
    tiers_rmb: tuple[float, ...] = (100_000.0, 500_000.0, 1_000_000.0, 3_000_000.0, 5_000_000.0, 10_000_000.0),
) -> list[SweepImpactPoint]:
    """Exact non-mutating FIFO liquidity walk across live visible orderbook levels."""
    points: list[SweepImpactPoint] = []
    for target_rmb in tiers_rmb:
        rem_rmb = target_rmb
        filled_rmb = 0.0
        filled_shares = 0
        worst_p = 0.0
        levels_used = 0
        for lvl in levels:
            if rem_rmb <= 1e-6:
                break
            if lvl.price <= 0 or lvl.volume <= 0:
                continue
            lvl_rmb = lvl.price * lvl.volume
            levels_used += 1
            if lvl_rmb <= rem_rmb:
                filled_rmb += lvl_rmb
                filled_shares += lvl.volume
                rem_rmb -= lvl_rmb
                worst_p = lvl.price
            else:
                # Round down to valid 100-share lot
                take_shares = min(lvl.volume, int(rem_rmb / lvl.price) // 100 * 100)
                if take_shares > 0:
                    filled_rmb += take_shares * lvl.price
                    filled_shares += take_shares
                    rem_rmb = max(0.0, rem_rmb - take_shares * lvl.price)
                    worst_p = lvl.price
                break

        avg_p = (filled_rmb / filled_shares) if filled_shares > 0 else 0.0
        if avg_p > 0 and ref_price > 0:
            raw_slip = ((avg_p - ref_price) / ref_price) * 10_000.0 if side == Side.BUY else ((ref_price - avg_p) / ref_price) * 10_000.0
        else:
            raw_slip = 0.0
        fill_pct = min(100.0, (filled_rmb / target_rmb) * 100.0) if target_rmb > 0 else 0.0
        total_book_rmb = sum(l.price * l.volume for l in levels)
        points.append(
            SweepImpactPoint(
                notional_rmb=round(target_rmb, 2),
                fillable_rmb=round(filled_rmb, 2),
                fill_ratio_pct=round(fill_pct, 2),
                avg_price=round(avg_p, 4),
                worst_price=round(worst_p, 2),
                slippage_bps=round(raw_slip, 2),
                levels_consumed=levels_used,
                exhausts_book=(target_rmb >= total_book_rmb and total_book_rmb > 0) or len(levels) == 0,
            )
        )
    return points


def _depth_hhi(levels: list[Any]) -> float:
    """Herfindahl-Hirschman Index (0..1) of orderbook depth concentration across visible levels."""
    vols = [float(l.volume) for l in levels if l.volume > 0]
    tot = sum(vols)
    if tot <= 0:
        return 0.0
    return round(sum((v / tot) ** 2 for v in vols), 4)


def compute_microstructure_analytics(
    snap: OrderBookSnapshot,
    ticks: list[TickTrade],
    meta: StockMeta,
    cap_tier: str = "MID",
    band_1pct_rmb: float = 0.0,
    cvd_divergence: str = "NEUTRAL",
    cvd_net_rmb: float = 0.0,
    active_tactical_play: str = "NONE",
) -> MicrostructureAnalyticsResponse:
    bids = snap.bids
    asks = snap.asks

    def _obi(k: int) -> float:
        bv = sum(l.volume for l in bids[:k])
        av = sum(l.volume for l in asks[:k])
        tot = bv + av
        return round((bv - av) / tot, 4) if tot > 0 else 0.0

    best_bid = bids[0].price if bids else 0.0
    best_ask = asks[0].price if asks else 0.0
    if best_bid > 0 and best_ask > 0:
        mid = (best_bid + best_ask) / 2.0
        bv1 = float(bids[0].volume)
        av1 = float(asks[0].volume)
        microprice = (best_bid * av1 + best_ask * bv1) / max(1.0, bv1 + av1)
        micro_skew_bps = ((microprice - mid) / mid) * 10_000.0
    else:
        mid = snap.last_price
        microprice = snap.last_price
        micro_skew_bps = 0.0

    ask5_rmb = sum(l.price * l.volume for l in asks[:5])
    ask10_rmb = sum(l.price * l.volume for l in asks[:10])
    bid5_rmb = sum(l.price * l.volume for l in bids[:5])
    bid10_rmb = sum(l.price * l.volume for l in bids[:10])

    # Tape flow toxicity (VPIN proxy) & realized tick volatility
    buy_notional = 0.0
    sell_notional = 0.0
    log_rets: list[float] = []
    ordered_ticks = list(reversed(ticks[:60]))
    for idx, t in enumerate(ordered_ticks):
        notional = t.price * t.quantity
        if t.side == "B":
            buy_notional += notional
        elif t.side == "S":
            sell_notional += notional
        if idx > 0 and ordered_ticks[idx - 1].price > 0 and t.price > 0:
            log_rets.append(math.log(t.price / ordered_ticks[idx - 1].price))

    tot_tape = buy_notional + sell_notional
    vpin_proxy = round(abs(buy_notional - sell_notional) / tot_tape, 4) if tot_tape > 0 else 0.0
    agg_buy_ratio = round((buy_notional / tot_tape) * 100.0, 2) if tot_tape > 0 else 50.0

    if len(log_rets) >= 3:
        mean_r = sum(log_rets) / len(log_rets)
        var_r = sum((r - mean_r) ** 2 for r in log_rets) / max(1, len(log_rets) - 1)
        realized_vol_bps = round(math.sqrt(max(0.0, var_r)) * 10_000.0, 2)
    else:
        realized_vol_bps = 0.0

    float_rmb = (snap.float_cap_yi or meta.float_cap_yi or 0.0) * 1e8
    seal_to_float_pct = (
        round((snap.seal_amount_yuan / float_rmb) * 100.0, 3)
        if (snap.seal_amount_yuan > 0 and float_rmb > 0)
        else 0.0
    )

    ref_buy = best_ask if best_ask > 0 else snap.last_price
    ref_sell = best_bid if best_bid > 0 else snap.last_price
    buy_curve = _walk_sweep_curve(asks, ref_buy, Side.BUY)
    sell_curve = _walk_sweep_curve(bids, ref_sell, Side.SELL)

    return MicrostructureAnalyticsResponse(
        symbol=snap.symbol,
        name=meta.name,
        mode=snap.mode.value,
        timestamp=time.time(),
        last_price=snap.last_price,
        mid_price=round(mid, 4),
        microprice=round(microprice, 4),
        microprice_skew_bps=round(micro_skew_bps, 2),
        spread_bps=snap.spread_bps,
        obi_l1=_obi(1),
        obi_l5=_obi(5),
        obi_l10=_obi(10),
        bid_hhi=_depth_hhi(bids[:10]),
        ask_hhi=_depth_hhi(asks[:10]),
        ask5_rmb=round(ask5_rmb, 2),
        ask10_rmb=round(ask10_rmb, 2),
        bid5_rmb=round(bid5_rmb, 2),
        bid10_rmb=round(bid10_rmb, 2),
        cap_tier=cap_tier,
        band_1pct_rmb=round(band_1pct_rmb, 2),
        vpin_toxicity=vpin_proxy,
        aggressive_buy_ratio_pct=agg_buy_ratio,
        realized_tick_vol_bps=realized_vol_bps,
        seal_to_float_pct=seal_to_float_pct,
        market_regime=snap.market_regime,
        cvd_divergence=cvd_divergence,
        cvd_net_rmb=round(cvd_net_rmb, 2),
        active_tactical_play=active_tactical_play,
        buy_impact_curve=buy_curve,
        sell_impact_curve=sell_curve,
    )


def compute_account_tca(account: Any) -> AccountTcaResponse:
    """Institutional Post-Trade Transaction Cost Analysis (TCA) across all account executions."""
    orders: list[OrderRecord] = list(account.orders.values())
    fills = list(account.fills)

    total_req_shares = sum(o.quantity for o in orders if o.status.value != "REJECTED")
    total_filled_shares = sum(o.filled_quantity for o in orders if o.status.value != "REJECTED")
    fill_rate_pct = round((total_filled_shares / total_req_shares) * 100.0, 2) if total_req_shares > 0 else 0.0

    total_notional = sum(f.amount for f in fills)
    maker_notional = sum(f.amount for f in fills if f.role == "MAKER")
    taker_notional = sum(f.amount for f in fills if f.role == "TAKER")
    auction_notional = sum(f.amount for f in fills if f.role == "AUCTION")

    maker_ratio_pct = round((maker_notional / total_notional) * 100.0, 2) if total_notional > 0 else 0.0
    taker_ratio_pct = round((taker_notional / total_notional) * 100.0, 2) if total_notional > 0 else 0.0
    auction_ratio_pct = round((auction_notional / total_notional) * 100.0, 2) if total_notional > 0 else 0.0

    # Weighted arrival-price implementation shortfall
    weighted_slip_num = 0.0
    weighted_slip_den = 0.0
    price_improved_orders = 0
    for o in orders:
        if o.filled_quantity > 0 and o.avg_fill_price > 0:
            notional = o.filled_quantity * o.avg_fill_price
            weighted_slip_num += o.slippage_bps * notional
            weighted_slip_den += notional
            if o.slippage_bps < -0.05:
                price_improved_orders += 1

    vwap_slip_bps = round(weighted_slip_num / weighted_slip_den, 2) if weighted_slip_den > 0 else 0.0
    fee_drag_bps = round((account.total_fees_paid / total_notional) * 10_000.0, 2) if total_notional > 0 else 0.0
    total_is_bps = round(vwap_slip_bps + fee_drag_bps, 2)

    # Group attributions by symbol and by source
    def _build_attr(group_fn) -> list[TcaAttributionItem]:
        buckets: dict[str, dict[str, float]] = {}
        for o in orders:
            if o.filled_quantity <= 0:
                continue
            key = group_fn(o)
            b = buckets.setdefault(key, {"orders": 0.0, "notional": 0.0, "slip_num": 0.0, "fees": 0.0, "slip_rmb": 0.0})
            notional = o.filled_quantity * o.avg_fill_price
            b["orders"] += 1.0
            b["notional"] += notional
            b["slip_num"] += o.slippage_bps * notional
            b["fees"] += (o.total_commission + o.total_stamp_duty + o.total_transfer_fee)
            if o.benchmark_price > 0:
                diff = (o.avg_fill_price - o.benchmark_price) if o.side == Side.BUY else (o.benchmark_price - o.avg_fill_price)
                b["slip_rmb"] += diff * o.filled_quantity
        items: list[TcaAttributionItem] = []
        for k, b in sorted(buckets.items(), key=lambda kv: kv[1]["notional"], reverse=True):
            n = b["notional"]
            avg_s = (b["slip_num"] / n) if n > 0 else 0.0
            f_bps = (b["fees"] / n * 10_000.0) if n > 0 else 0.0
            items.append(
                TcaAttributionItem(
                    key=k,
                    order_count=int(b["orders"]),
                    filled_notional=round(n, 2),
                    vwap_slippage_bps=round(avg_s, 2),
                    slippage_cost_rmb=round(b["slip_rmb"], 2),
                    fees_rmb=round(b["fees"], 2),
                    total_cost_bps=round(avg_s + f_bps, 2),
                )
            )
        return items

    def _source_bucket(o: OrderRecord) -> str:
        s = o.source or "HUMAN"
        if s.startswith(("TWAP:", "POV:", "VWAP:", "ALGO:", "TRAIL:")):
            return s.split(":", 1)[0]
        return s

    return AccountTcaResponse(
        timestamp=time.time(),
        total_orders=len(orders),
        filled_orders=sum(1 for o in orders if o.filled_quantity > 0),
        rejected_orders=sum(1 for o in orders if o.status.value == "REJECTED"),
        fill_rate_pct=fill_rate_pct,
        total_filled_notional=round(total_notional, 2),
        maker_ratio_pct=maker_ratio_pct,
        taker_ratio_pct=taker_ratio_pct,
        auction_ratio_pct=auction_ratio_pct,
        vwap_slippage_bps=vwap_slip_bps,
        fee_drag_bps=fee_drag_bps,
        total_implementation_shortfall_bps=total_is_bps,
        total_slippage_cost_rmb=round(account.total_slippage_cost, 2),
        total_fees_rmb=round(account.total_fees_paid, 2),
        price_improved_orders=price_improved_orders,
        by_symbol=_build_attr(lambda o: f"{o.symbol}({o.name})"),
        by_source=_build_attr(_source_bucket),
    )


def benchmark_index_for_board(market: str, board: str) -> tuple[str, str]:
    """Return official SSE/SZSE/BSE benchmark index used for A-share abnormal fluctuation deviation rules."""
    b = board.upper()
    if b == "CHINEXT":
        return "sz399006", "创业板指"
    if b == "STAR":
        return "sh000688", "科创50"
    if b == "BSE":
        return "bj899050", "北证50"
    if market.upper() == "SZ":
        return "sz399001", "深证成指"
    return "sh000001", "上证指数"


def compute_abnormal_monitor(
    meta: StockMeta,
    stock_bars: list[KlineBar],
    bench_bars: list[KlineBar],
    current_price: float,
) -> AbnormalMonitorResponse:
    """
    Authentic Chinese A-share Exchange Regulatory Abnormal Fluctuation Monitor (一般异动 & 严重异动预警):
    - 3-day cumulative deviation threshold: MAIN ±20%, ST ±12%, CHINEXT/STAR ±30%, BSE ±40%
    - 10-day severe abnormal threshold: +100% (ST +50%)
    - 30-day severe abnormal threshold: +200% (ST +100%)
    - Calculates exact next-trading-day redline trigger prices (`next_day_abnormal_trigger_price`, `next_day_severe_trigger_price`).
    """
    board_u = meta.board.upper()
    is_st = board_u == "ST" or "ST" in meta.name.upper()
    if is_st:
        thr_3d, thr_10d, thr_30d = 12.0, 50.0, 100.0
    elif board_u in ("CHINEXT", "STAR"):
        thr_3d, thr_10d, thr_30d = 30.0, 100.0, 200.0
    elif board_u == "BSE":
        thr_3d, thr_10d, thr_30d = 40.0, 100.0, 200.0
    else:
        thr_3d, thr_10d, thr_30d = 20.0, 100.0, 200.0

    bench_sym, bench_name = benchmark_index_for_board(meta.market, meta.board)

    # Extract chronologically sorted closes and overlay current live/SIM price on the latest day
    closes = [b.close for b in stock_bars if b.close > 0]
    if not closes:
        closes = [max(0.01, meta.prev_close), max(0.01, current_price or meta.prev_close)]
    elif current_price > 0:
        closes = closes[:-1] + [current_price]

    lp = closes[-1]
    bench_by_date = {b.time[:10]: b.close for b in bench_bars if b.close > 0}
    bench_closes = [b.close for b in bench_bars if b.close > 0]

    def _window_ret(series: list[float], days: int) -> float:
        if len(series) < 2:
            return 0.0
        base_idx = max(0, len(series) - 1 - days)
        base_p = series[base_idx]
        if base_p <= 0:
            return 0.0
        return round(((series[-1] / base_p) - 1.0) * 100.0, 2)

    def _aligned_bench_ret(days: int) -> float:
        if len(stock_bars) >= 2 and bench_by_date:
            base_idx = max(0, len(stock_bars) - 1 - days)
            d0 = stock_bars[base_idx].time[:10]
            d1 = stock_bars[-1].time[:10]
            p0 = bench_by_date.get(d0)
            p1 = bench_by_date.get(d1)
            if p0 and p1 and p0 > 0:
                return round(((p1 / p0) - 1.0) * 100.0, 2)
        return _window_ret(bench_closes, days)

    s_3d = _window_ret(closes, 3)
    b_3d = _aligned_bench_ret(3)
    dev_3d = round(s_3d - b_3d, 2)

    s_10d = _window_ret(closes, 10)
    b_10d = _aligned_bench_ret(10)
    dev_10d = round(s_10d - b_10d, 2)

    s_30d = _window_ret(closes, 30)
    b_30d = _aligned_bench_ret(30)
    dev_30d = round(s_30d - b_30d, 2)

    head_3d = round(thr_3d - abs(dev_3d), 2)
    head_10d = round(thr_10d - dev_10d, 2)
    head_30d = round(thr_30d - dev_30d, 2)

    # Next-trading-day upside redline prices (rolling window shifts by 1 day tomorrow: base is t-2 for 3d, t-9 for 10d!)
    base_2d = closes[max(0, len(closes) - 3)] if len(closes) >= 3 else closes[0]
    base_9d = closes[max(0, len(closes) - 10)] if len(closes) >= 10 else closes[0]
    b_2d = _aligned_bench_ret(2)
    b_9d = _aligned_bench_ret(9)
    next_abn_price = round(base_2d * (1.0 + (thr_3d + b_2d) / 100.0), 2)
    next_sev_price = round(base_9d * (1.0 + (thr_10d + b_9d) / 100.0), 2)

    if dev_10d >= thr_10d or dev_30d >= thr_30d:
        status = "SEVERE_ABNORMAL_WARNING"
        summary = (
            f"🚨 触发交易所严重异动监管红线！10日偏离 {dev_10d:+.2f}% (阈值{thr_10d:.0f}%) / "
            f"30日偏离 {dev_30d:+.2f}% (阈值{thr_30d:.0f}%)，存在重点监控及停牌核查风险！"
        )
    elif abs(dev_3d) >= thr_3d:
        status = "ABNORMAL_TRIGGERED"
        summary = (
            f"⚠ 触发 3 日一般异动公告标准：近3日累计偏离 {dev_3d:+.2f}%（±{thr_3d:.0f}%红线）；"
            f"距 10 日严重异动剩余空间 {head_10d:+.2f}%（次日红线价 ¥{next_sev_price:.2f}）"
        )
    elif head_3d <= 5.0 or head_10d <= 15.0:
        status = "APPROACHING_ABNORMAL"
        summary = (
            f"⚡ 逼近监管异动线：近3日偏离 {dev_3d:+.2f}%（仅余 {head_3d:.2f}%，次日触发价 ¥{next_abn_price:.2f}）；"
            f"近10日偏离 {dev_10d:+.2f}%（次日严重异动价 ¥{next_sev_price:.2f}）"
        )
    else:
        status = "NORMAL"
        summary = (
            f"正常区间：3日偏离 {dev_3d:+.2f}% / 10日偏离 {dev_10d:+.2f}% / 30日偏离 {dev_30d:+.2f}%，"
            f"次日触发3日异动参考价 ¥{next_abn_price:.2f}"
        )

    return AbnormalMonitorResponse(
        symbol=meta.symbol,
        name=meta.name,
        board=meta.board,
        benchmark_symbol=bench_sym,
        benchmark_name=bench_name,
        last_price=round(lp, 2),
        status=status,  # type: ignore[arg-type]
        rule_3d_threshold_pct=thr_3d,
        rule_10d_threshold_pct=thr_10d,
        rule_30d_threshold_pct=thr_30d,
        stock_return_3d_pct=s_3d,
        benchmark_return_3d_pct=b_3d,
        deviation_3d_pct=dev_3d,
        headroom_3d_pct=head_3d,
        stock_return_10d_pct=s_10d,
        benchmark_return_10d_pct=b_10d,
        deviation_10d_pct=dev_10d,
        headroom_10d_pct=head_10d,
        stock_return_30d_pct=s_30d,
        benchmark_return_30d_pct=b_30d,
        deviation_30d_pct=dev_30d,
        headroom_30d_pct=head_30d,
        next_day_abnormal_trigger_price=next_abn_price,
        next_day_severe_trigger_price=next_sev_price,
        warning_summary=summary,
    )


def compute_trading_journal(account: Any) -> TradingJournalResponse:
    """
    Reconstruct exact FIFO-matched round-trip trades from chronological fills,
    computing institutional trading-journal metrics: Expectancy, Payoff Ratio, Profit Factor,
    Win/Loss Streaks, Holding Duration, Best/Worst Trades & Per-Symbol Attribution.
    """
    from collections import deque

    # account.fills is newest-first; replay oldest-first for authentic FIFO lot matching
    chrono_fills = list(reversed(account.fills))
    # symbol -> deque of [rem_qty, unit_price, unit_fee, time_str, timestamp, name, source]
    open_lots: dict[str, deque[list[Any]]] = {}
    trades: list[RoundTripTradeRecord] = []
    trade_no = 0

    for f in chrono_fills:
        sym = f.symbol
        ts_lbl = f"{f.sim_date[5:]} {f.time_str}" if (getattr(f, "sim_date", "") and len(f.sim_date) >= 10) else f.time_str
        if f.side == Side.BUY:
            q = open_lots.setdefault(sym, deque())
            unit_fee = (f.total_fee / f.quantity) if f.quantity > 0 else 0.0
            q.append([f.quantity, f.price, unit_fee, ts_lbl, f.timestamp, f.name, f.source])
        else:
            q = open_lots.get(sym)
            if not q:
                continue
            rem_sell = f.quantity
            sell_unit_fee = (f.total_fee / f.quantity) if f.quantity > 0 else 0.0
            matched_qty = 0
            entry_cost = 0.0
            entry_fee_sum = 0.0
            first_entry_time = ""
            first_entry_ts = f.timestamp
            entry_name = f.name
            entry_src = f.source

            while rem_sell > 0 and q:
                lot = q[0]
                take = min(rem_sell, lot[0])
                if not first_entry_time:
                    first_entry_time = lot[3]
                    first_entry_ts = lot[4]
                    entry_name = lot[5] or f.name
                    entry_src = f.source if f.source != "HUMAN" else lot[6]
                matched_qty += take
                entry_cost += take * lot[1]
                entry_fee_sum += take * lot[2]
                lot[0] -= take
                rem_sell -= take
                if lot[0] <= 0:
                    q.popleft()

            if matched_qty > 0:
                trade_no += 1
                avg_entry = entry_cost / matched_qty
                gross_pnl = round((f.price - avg_entry) * matched_qty, 2)
                tot_fees = round(entry_fee_sum + sell_unit_fee * matched_qty, 2)
                net_pnl = round(gross_pnl - tot_fees, 2)
                cost_basis = entry_cost + entry_fee_sum
                net_ret = round((net_pnl / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
                outcome = "WIN" if net_pnl > 0.01 else ("LOSS" if net_pnl < -0.01 else "FLAT")
                trades.append(
                    RoundTripTradeRecord(
                        trade_no=trade_no,
                        symbol=sym,
                        name=entry_name,
                        quantity=matched_qty,
                        entry_time=first_entry_time or ts_lbl,
                        exit_time=ts_lbl,
                        holding_sec=round(max(0.0, f.timestamp - first_entry_ts), 1),
                        entry_price=round(avg_entry, 4),
                        exit_price=round(f.price, 4),
                        gross_pnl_rmb=gross_pnl,
                        total_fees_rmb=tot_fees,
                        net_pnl_rmb=net_pnl,
                        net_return_pct=net_ret,
                        outcome=outcome,  # type: ignore[arg-type]
                        source=entry_src,
                    )
                )

    n = len(trades)
    wins = [t for t in trades if t.net_pnl_rmb > 0.01]
    losses = [t for t in trades if t.net_pnl_rmb < -0.01]
    win_rate = round((len(wins) / n) * 100.0, 2) if n > 0 else 0.0
    tot_gross = round(sum(t.gross_pnl_rmb for t in trades), 2)
    tot_fees = round(sum(t.total_fees_rmb for t in trades), 2)
    tot_net = round(sum(t.net_pnl_rmb for t in trades), 2)
    avg_win = round(sum(t.net_pnl_rmb for t in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(t.net_pnl_rmb for t in losses) / len(losses), 2) if losses else 0.0
    payoff = round(avg_win / abs(avg_loss), 2) if abs(avg_loss) > 1e-6 else (99.0 if avg_win > 0 else 0.0)
    gross_w = sum(t.net_pnl_rmb for t in wins)
    gross_l = abs(sum(t.net_pnl_rmb for t in losses))
    pf = round(gross_w / gross_l, 2) if gross_l > 1e-6 else (99.0 if gross_w > 0 else 0.0)
    expectancy = round(tot_net / n, 2) if n > 0 else 0.0
    avg_hold = round(sum(t.holding_sec for t in trades) / n, 1) if n > 0 else 0.0

    # Consecutive streaks
    max_w = max_l = cur_w = cur_l = 0
    for t in trades:
        if t.outcome == "WIN":
            cur_w += 1
            cur_l = 0
            max_w = max(max_w, cur_w)
        elif t.outcome == "LOSS":
            cur_l += 1
            cur_w = 0
            max_l = max(max_l, cur_l)
        else:
            cur_w = cur_l = 0

    best_tr = max(trades, key=lambda t: t.net_pnl_rmb) if trades else None
    worst_tr = min(trades, key=lambda t: t.net_pnl_rmb) if trades else None

    # Per-symbol attribution
    sym_buckets: dict[str, list[RoundTripTradeRecord]] = {}
    for t in trades:
        sym_buckets.setdefault(t.symbol, []).append(t)
    by_sym: list[SymbolPnlSummary] = []
    for sym, tlist in sym_buckets.items():
        w_cnt = sum(1 for x in tlist if x.net_pnl_rmb > 0.01)
        by_sym.append(
            SymbolPnlSummary(
                symbol=sym,
                name=tlist[0].name,
                closed_trades=len(tlist),
                win_rate_pct=round((w_cnt / len(tlist)) * 100.0, 1),
                net_pnl_rmb=round(sum(x.net_pnl_rmb for x in tlist), 2),
                total_fees_rmb=round(sum(x.total_fees_rmb for x in tlist), 2),
                avg_return_pct=round(sum(x.net_return_pct for x in tlist) / len(tlist), 2),
            )
        )
    by_sym.sort(key=lambda x: x.net_pnl_rmb, reverse=True)

    # Chronological cumulative realized PnL & drawdown trajectory
    cum_pnl = 0.0
    peak_pnl = 0.0
    max_dd_rmb = 0.0
    cum_curve: list[JournalEquityPoint] = []
    for t in trades:
        cum_pnl = round(cum_pnl + t.net_pnl_rmb, 2)
        if cum_pnl > peak_pnl:
            peak_pnl = cum_pnl
        dd = round(max(0.0, peak_pnl - cum_pnl), 2)
        if dd > max_dd_rmb:
            max_dd_rmb = dd
        cum_curve.append(
            JournalEquityPoint(
                trade_no=t.trade_no,
                exit_time=t.exit_time,
                symbol=t.symbol,
                name=t.name,
                trade_pnl_rmb=t.net_pnl_rmb,
                cum_net_pnl_rmb=cum_pnl,
                drawdown_rmb=dd,
            )
        )

    return TradingJournalResponse(
        timestamp=time.time(),
        closed_trades=n,
        win_trades=len(wins),
        loss_trades=len(losses),
        win_rate_pct=win_rate,
        total_gross_pnl_rmb=tot_gross,
        total_fees_rmb=tot_fees,
        total_net_pnl_rmb=tot_net,
        avg_win_rmb=avg_win,
        avg_loss_rmb=avg_loss,
        payoff_ratio=payoff,
        profit_factor=pf,
        expectancy_rmb=expectancy,
        max_consecutive_wins=max_w,
        max_consecutive_losses=max_l,
        avg_holding_sec=avg_hold,
        max_realized_drawdown_rmb=round(max_dd_rmb, 2),
        best_trade=best_tr,
        worst_trade=worst_tr,
        by_symbol=by_sym,
        cumulative_pnl_curve=cum_curve[-200:],
        trades=list(reversed(trades))[:200],
    )


def compute_execution_quality(
    account: Any,
    cap_tier_by_symbol: dict[str, str],
) -> ExecutionQualityResponse:
    """
    Institutional Account-Wide Execution Quality & Hidden Impact Cost Attribution:
    - Computes notional-weighted slippage (bps), price improvement savings (RMB), fee drag (bps),
      Maker vs Taker fill ratio, and breakdowns by Cap Tier (MICRO/SMALL/MID/MEGA) & Order Type!
    """
    orders = [o for o in account.orders.values() if o.filled_quantity > 0]
    fills = list(account.fills)
    if not orders:
        return ExecutionQualityResponse(
            timestamp=time.time(),
            total_filled_orders=0,
            total_fills=0,
            total_notional_rmb=0.0,
            overall_score=100.0,
            weighted_slippage_bps=0.0,
            total_slippage_cost_rmb=0.0,
            price_improvement_rmb=0.0,
            total_fees_rmb=0.0,
            fee_drag_bps=0.0,
            maker_fill_ratio_pct=0.0,
            diagnostics=["尚无成交记录，成交后系统将自动按盘股分层与订单类型归因滑点与执行质量。"],
            summary="尚无历史成交记录，执行质量评分暂为基准 100.0。",
        )

    tot_notional = 0.0
    tot_slip_rmb = 0.0
    tot_improv_rmb = 0.0
    tot_fees = 0.0
    maker_notional = 0.0

    # Aggregate Maker/Taker from FillRecords by order_id
    maker_by_oid: dict[str, tuple[float, float]] = {}
    for f in fills:
        val = f.price * f.quantity
        m_v, t_v = maker_by_oid.get(f.order_id, (0.0, 0.0))
        if getattr(f, "role", "TAKER") == "MAKER":
            m_v += val
        else:
            t_v += val
        maker_by_oid[f.order_id] = (m_v, t_v)

    tier_acc: dict[str, list[float]] = {}  # [cnt, notional, slip_weighted_sum, maker_notional, fees]
    otype_acc: dict[str, list[float]] = {}

    for o in orders:
        notional = o.avg_fill_price * o.filled_quantity
        if notional <= 0:
            continue
        bench = o.benchmark_price if o.benchmark_price > 0 else o.avg_fill_price
        if o.side == Side.BUY:
            slip_bps = ((o.avg_fill_price - bench) / bench) * 10_000.0 if bench > 0 else 0.0
        else:
            slip_bps = ((bench - o.avg_fill_price) / bench) * 10_000.0 if bench > 0 else 0.0
        slip_rmb = notional * (slip_bps / 10_000.0)
        ord_fee = o.total_commission + o.total_stamp_duty + o.total_transfer_fee
        tot_notional += notional
        tot_fees += ord_fee
        if slip_rmb > 0:
            tot_slip_rmb += slip_rmb
        else:
            tot_improv_rmb += abs(slip_rmb)

        m_v, t_v = maker_by_oid.get(o.order_id, (0.0, notional))
        m_share = (m_v / (m_v + t_v)) if (m_v + t_v) > 0 else 0.0
        ord_maker_rmb = notional * m_share
        maker_notional += ord_maker_rmb

        tier = cap_tier_by_symbol.get(o.symbol, "MID")
        for acc, key in ((tier_acc, tier), (otype_acc, o.order_type.value)):
            st = acc.setdefault(key, [0.0, 0.0, 0.0, 0.0, 0.0])
            st[0] += 1.0
            st[1] += notional
            st[2] += slip_bps * notional
            st[3] += ord_maker_rmb
            st[4] += ord_fee

    w_slip_bps = round(((tot_slip_rmb - tot_improv_rmb) / tot_notional) * 10_000.0, 2) if tot_notional > 0 else 0.0
    fee_drag_bps = round((tot_fees / tot_notional) * 10_000.0, 2) if tot_notional > 0 else 0.0
    maker_pct = round((maker_notional / tot_notional) * 100.0, 1) if tot_notional > 0 else 0.0

    # Score (0..100): penalize excessive positive slippage, reward Maker passive fills & price improvement
    score = 88.0 - max(0.0, w_slip_bps) * 0.95 + min(12.0, maker_pct * 0.14) - max(0.0, fee_drag_bps - 12.0) * 0.4
    if w_slip_bps < 0:
        score += min(10.0, abs(w_slip_bps) * 0.6)
    score = round(max(0.0, min(100.0, score)), 1)

    def _to_buckets(acc: dict[str, list[float]]) -> list[ExecutionQualityBucket]:
        out: list[ExecutionQualityBucket] = []
        for k, st in sorted(acc.items(), key=lambda kv: kv[1][1], reverse=True):
            n_rmb = st[1]
            out.append(
                ExecutionQualityBucket(
                    bucket=k,
                    orders_count=int(st[0]),
                    filled_notional_rmb=round(n_rmb, 2),
                    avg_slippage_bps=round(st[2] / n_rmb, 2) if n_rmb > 0 else 0.0,
                    maker_ratio_pct=round((st[3] / n_rmb) * 100.0, 1) if n_rmb > 0 else 0.0,
                    total_fee_rmb=round(st[4], 2),
                )
            )
        return out

    tier_buckets = _to_buckets(tier_acc)
    otype_buckets = _to_buckets(otype_acc)

    diags: list[str] = []
    if w_slip_bps > 20.0:
        diags.append(f"账户加权滑点偏高（{w_slip_bps:+.1f}bp），建议大单改用 ICEBERG / TWAP / VWAP 拆单并使用 smart-size 控单笔上限。")
    elif w_slip_bps <= 3.0:
        diags.append(f"执行冲击控制优异（加权滑点仅 {w_slip_bps:+.1f}bp，价格改善节省 ¥{tot_improv_rmb:,.2f}）。")
    if maker_pct < 25.0 and len(orders) >= 2:
        diags.append(f"主动吃单比例偏高（Maker 被动成交仅 {maker_pct:.1f}%），在震荡盘中可适度挂买一/卖一吃回吐降低冲击。")
    for tb in tier_buckets:
        if tb.bucket in ("MICRO", "SMALL") and tb.avg_slippage_bps > 30.0:
            diags.append(f"{tb.bucket} 中小盘平均滑点达 {tb.avg_slippage_bps:+.1f}bp，建议严控单笔扫盘深度占比。")
    if not diags:
        diags.append("整体执行质量稳健，手续费与隐性冲击成本均处于健康区间。")

    summary = (
        f"账户执行质量评分 {score:.1f}/100（累计 {len(orders)} 笔成交 / ¥{tot_notional/1e4:.1f}万）："
        f"加权滑点 {w_slip_bps:+.2f}bp（滑点成本 ¥{tot_slip_rmb:,.2f} / 价格改善 ¥{tot_improv_rmb:,.2f}），"
        f"Maker 占比 {maker_pct:.1f}%，费率拖累 {fee_drag_bps:.1f}bp。"
    )
    return ExecutionQualityResponse(
        timestamp=time.time(),
        total_filled_orders=len(orders),
        total_fills=len(fills),
        total_notional_rmb=round(tot_notional, 2),
        overall_score=score,
        weighted_slippage_bps=w_slip_bps,
        total_slippage_cost_rmb=round(tot_slip_rmb, 2),
        price_improvement_rmb=round(tot_improv_rmb, 2),
        total_fees_rmb=round(tot_fees, 2),
        fee_drag_bps=fee_drag_bps,
        maker_fill_ratio_pct=maker_pct,
        by_cap_tier=tier_buckets,
        by_order_type=otype_buckets,
        diagnostics=diags,
        summary=summary,
    )
