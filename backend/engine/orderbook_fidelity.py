"""
Level-2 Orderbook Microstructure Fidelity & Cont-Kukanov-Stoikov OFI Evaluator
(实盘 vs 拟真五档微结构深度/价差/坡度/报撤比 OTR 与 OFI 微价预测性实时诊断引擎).

Measures how closely each simulated A-share orderbook matches live exchange Level-2 books:
  1. Bid-Ask Spread (bps) — SIM vs LIVE
  2. Top-5 Depth (RMB) & Depth Ratio — SIM vs LIVE
  3. L1/L5 Queue Concentration (%) & Book Slope (L4-L5 / L1) — SIM vs LIVE
  4. Order-to-Trade Ratio (OTR = quote adds+cancels / trade fills)
  5. Cont-Kukanov-Stoikov OFI -> Short-Horizon Midprice Predictive Correlation
  6. Non-Hollow Book Integrity (0 non-vacuum empty-book steps)
"""
from __future__ import annotations

import math
from typing import Optional

from backend.models import OrderBookSnapshot, OrderbookFidelityItem, TapeFidelityItem


def extract_book_shape_metrics(
    snap: Optional[OrderBookSnapshot],
    *,
    winsorize_side_wall: bool = False,
    max_side_ratio: float = 12.0,
) -> dict[str, float]:
    """Extract L1-L5 spread, average side RMB depth, L1 concentration %, and L4-L5/L1 book slope.

    When `winsorize_side_wall=True` (for LIVE exchange snapshots), aligns strictly with
    `rules.validate_continuous_orderbook`: rejects extreme `>12:1` one-sided close/block walls
    (`valid_continuous = 0.0`) and winsorizes moderate `3.5..12:1` side asymmetry so single-side
    liquidation walls never masquerade as symmetric continuous depth.
    """
    if snap is None:
        return {
            "valid_continuous": 0.0,
            "spread_bps": 0.0,
            "top5_rmb": 0.0,
            "l1_share_pct": 0.0,
            "depth_slope": 0.0,
            "ask_levels": 0.0,
            "bid_levels": 0.0,
        }
    asks = snap.asks[:5]
    bids = snap.bids[:5]
    ask5_rmb = sum(l.price * l.volume for l in asks)
    bid5_rmb = sum(l.price * l.volume for l in bids)
    extreme_one_sided = False
    moderate_asym = False
    if ask5_rmb > 0 and bid5_rmb > 0:
        lo_side = min(ask5_rmb, bid5_rmb)
        hi_side = max(ask5_rmb, bid5_rmb)
        side_ratio = hi_side / max(1.0, lo_side)
        if winsorize_side_wall and side_ratio > max_side_ratio:
            extreme_one_sided = True
            top5_rmb = 0.5 * (lo_side + min(hi_side, lo_side * 3.5))
        elif winsorize_side_wall and side_ratio > 3.5:
            moderate_asym = True
            top5_rmb = 0.5 * (lo_side + lo_side * 3.5)
        else:
            top5_rmb = 0.5 * (ask5_rmb + bid5_rmb)
    else:
        top5_rmb = max(ask5_rmb, bid5_rmb)

    a1_rmb = (asks[0].price * asks[0].volume) if asks else 0.0
    b1_rmb = (bids[0].price * bids[0].volume) if bids else 0.0
    if a1_rmb > 0 and b1_rmb > 0:
        l1_rmb = 0.5 * (a1_rmb + b1_rmb)
    else:
        l1_rmb = max(a1_rmb, b1_rmb)
    if (moderate_asym or extreme_one_sided) and ask5_rmb > 0 and bid5_rmb > 0:
        l1_share_pct = 0.5 * ((a1_rmb / ask5_rmb) + (b1_rmb / bid5_rmb)) * 100.0
    else:
        l1_share_pct = (l1_rmb / top5_rmb * 100.0) if top5_rmb > 0 else 0.0

    outer_vals: list[float] = []
    for l in asks[3:5]:
        outer_vals.append(l.price * l.volume)
    for l in bids[3:5]:
        outer_vals.append(l.price * l.volume)
    outer_avg = (sum(outer_vals) / len(outer_vals)) if outer_vals else l1_rmb
    depth_slope = (outer_avg / l1_rmb) if l1_rmb > 0 else 0.0

    spread_bps = 0.0
    valid_cont = 0.0
    if asks and bids and asks[0].price > bids[0].price:
        mid = 0.5 * (asks[0].price + bids[0].price)
        if mid > 0:
            spread_bps = ((asks[0].price - bids[0].price) / mid) * 10_000.0
        if len(asks) >= 3 and len(bids) >= 3 and top5_rmb > 0 and l1_share_pct < 78.0 and not extreme_one_sided:
            valid_cont = 1.0

    return {
        "valid_continuous": valid_cont,
        "spread_bps": round(spread_bps, 2),
        "top5_rmb": round(top5_rmb, 2),
        "l1_share_pct": round(l1_share_pct, 2),
        "depth_slope": round(depth_slope, 3),
        "ask_levels": float(len(asks)),
        "bid_levels": float(len(bids)),
    }


def evaluate_orderbook_fidelity(
    symbol: str,
    name: str,
    cap_tier: str,
    sim_snap: OrderBookSnapshot,
    live_snap: Optional[OrderBookSnapshot],
    telemetry: dict[str, float],
) -> OrderbookFidelityItem:
    """Compare a stock's SIM L2 book + OFI/OTR microstructure against its live exchange 5-level book."""
    sm = extract_book_shape_metrics(sim_snap, winsorize_side_wall=False)
    lm = extract_book_shape_metrics(live_snap, winsorize_side_wall=True)
    has_live = lm["valid_continuous"] > 0.5

    depth_ratio = round(sm["top5_rmb"] / lm["top5_rmb"], 3) if (has_live and lm["top5_rmb"] > 0) else 1.0

    ofi_ema = round(float(telemetry.get("ofi_ema", 0.0)), 4)
    obi_l5 = round(float(telemetry.get("obi_l5", 0.0)), 4)
    ofi_corr = round(float(telemetry.get("ofi_return_corr", 0.0)), 4)
    ofi_samples = int(telemetry.get("ofi_samples", 0))
    otr = round(float(telemetry.get("order_to_trade_ratio", 0.0)), 2)
    empty_steps = int(telemetry.get("empty_book_steps", 0))

    # 1. Spread fidelity (0..100)
    if has_live:
        spr_tol = max(12.0, lm["spread_bps"] * 1.45)
        spread_sc = max(0.0, 100.0 * (1.0 - abs(sm["spread_bps"] - lm["spread_bps"]) / spr_tol))
    else:
        # Reasonable continuous spread check when live market is in auction/closed
        spread_sc = 90.0 if (0.0 < sm["spread_bps"] <= 90.0) else 65.0

    # 2. Top-5 depth fidelity (log-symmetric error, 0..100)
    if has_live and sm["top5_rmb"] > 0 and lm["top5_rmb"] > 0:
        log_err = abs(math.log(sm["top5_rmb"] / lm["top5_rmb"]))
        depth_sc = max(0.0, 100.0 * (1.0 - log_err / 1.40))
    else:
        depth_sc = 82.0 if sm["top5_rmb"] > 0 else 0.0

    # 3. Book shape (L1 concentration % & L4-L5/L1 slope, 0..100)
    if has_live:
        l1_sc = max(0.0, 100.0 * (1.0 - abs(sm["l1_share_pct"] - lm["l1_share_pct"]) / 24.0))
        slope_sc = max(0.0, 100.0 * (1.0 - abs(sm["depth_slope"] - lm["depth_slope"]) / 1.65))
        shape_sc = 0.55 * l1_sc + 0.45 * slope_sc
    else:
        l1_ok = 8.0 <= sm["l1_share_pct"] <= 38.0
        shape_sc = 88.0 if l1_ok else 65.0

    # 4. OFI predictive microprice + OTR health (0..100)
    if ofi_samples >= 18:
        # Authentic A-share short-horizon OFI -> return correlation is positive (+0.08..+0.55)
        if ofi_corr >= 0.08:
            ofi_sc = min(100.0, 72.0 + min(28.0, (ofi_corr - 0.08) * 100.0))
        elif ofi_corr >= 0.0:
            ofi_sc = 58.0 + ofi_corr * 175.0
        else:
            ofi_sc = max(25.0, 55.0 + ofi_corr * 90.0)
    else:
        ofi_sc = 76.0  # Warmup neutral prior until >= 18 ticks collected

    if otr <= 0.0:
        otr_sc = 70.0
    elif 1.8 <= otr <= 28.0:
        otr_sc = 95.0
    elif otr < 1.8:
        otr_sc = max(40.0, 95.0 - (1.8 - otr) * 30.0)
    else:
        otr_sc = max(55.0, 95.0 - (otr - 28.0) * 1.2)
    micro_sc = 0.55 * ofi_sc + 0.45 * otr_sc

    # 5. Non-hollow book health (0..100)
    sides_ok = sm["ask_levels"] >= 5 and sm["bid_levels"] >= 5
    health_sc = 100.0 if (empty_steps == 0 and sides_ok) else (max(0.0, 75.0 - empty_steps * 5.0) if sides_ok else 35.0)

    total_sc = round(
        0.25 * spread_sc + 0.30 * depth_sc + 0.20 * shape_sc + 0.15 * micro_sc + 0.10 * health_sc,
        1,
    )

    notes: list[str] = []
    if has_live:
        if depth_ratio > 2.2:
            notes.append(f"SIM五档厚度偏厚({depth_ratio:.2f}x)")
        elif depth_ratio < 0.45:
            notes.append(f"SIM五档厚度偏薄({depth_ratio:.2f}x)")
        if abs(sm["spread_bps"] - lm["spread_bps"]) > max(12.0, lm["spread_bps"] * 0.8):
            notes.append(f"价差偏离(SIM {sm['spread_bps']:.1f}bp vs 实盘 {lm['spread_bps']:.1f}bp)")
    if empty_steps > 0:
        notes.append(f"异常空盘步 {empty_steps}")
    if ofi_samples >= 18 and ofi_corr >= 0.10:
        notes.append(f"OFI微价预测正相关({ofi_corr:+.2f})")
    diagnosis = "；".join(notes) if notes else "五档厚度、价差、队列坡度与盘口微结构健康度表现优良"

    return OrderbookFidelityItem(
        symbol=symbol,
        name=name,
        cap_tier=cap_tier,
        has_live_continuous=has_live,
        live_spread_bps=lm["spread_bps"],
        sim_spread_bps=sm["spread_bps"],
        live_top5_rmb=lm["top5_rmb"],
        sim_top5_rmb=sm["top5_rmb"],
        depth_ratio=depth_ratio,
        live_l1_share_pct=lm["l1_share_pct"],
        sim_l1_share_pct=sm["l1_share_pct"],
        live_depth_slope=lm["depth_slope"],
        sim_depth_slope=sm["depth_slope"],
        sim_ofi_ema=ofi_ema,
        sim_obi_l5=obi_l5,
        sim_ofi_return_corr=ofi_corr,
        sim_ofi_samples=ofi_samples,
        sim_order_to_trade_ratio=otr,
        sim_empty_book_steps=empty_steps,
        fidelity_score=total_sc,
        diagnosis=diagnosis,
    )


def evaluate_tape_fidelity(
    symbol: str,
    name: str,
    cap_tier: str,
    sim_tape: dict[str, float],
    live_outer_buy_pct: float,
    live_median_lots: int,
    live_p90_lots: int,
    live_big_order_share_pct: float,
    live_sign_acf1: float,
) -> TapeFidelityItem:
    """Compare SIM realized tick-tape distribution (outer/inner ratio, p50/p90 lots, big-order share, sign acf1) vs LIVE."""
    n_ticks = int(sim_tape.get("ticks_count", 0))
    sim_outer = round(float(sim_tape.get("outer_buy_pct", 50.0)), 1)
    sim_med = int(sim_tape.get("median_lots", 0))
    sim_p90 = int(sim_tape.get("p90_lots", 0))
    sim_big = round(float(sim_tape.get("big_order_share_pct", 0.0)), 1)
    sim_acf = round(float(sim_tape.get("sign_acf1", 0.0)), 3)
    sim_run = round(float(sim_tape.get("mean_sign_run", 2.0)), 2)

    live_outer = round(float(live_outer_buy_pct), 1)
    live_big = round(float(live_big_order_share_pct), 1)
    live_acf = round(float(live_sign_acf1), 3)

    # 1. Outer/Inner active buy ratio alignment (25%)
    outer_sc = max(0.0, 100.0 * (1.0 - abs(sim_outer - live_outer) / 30.0))

    # 2. Median & p90 tick-print lot distribution alignment (35%)
    if live_median_lots > 0 and sim_med > 0:
        med_sc = max(0.0, 100.0 * (1.0 - abs(math.log((sim_med + 1.0) / (live_median_lots + 1.0))) / 1.45))
    else:
        med_sc = 78.0
    if live_p90_lots > 0 and sim_p90 > 0:
        p90_sc = max(0.0, 100.0 * (1.0 - abs(math.log((sim_p90 + 1.0) / (live_p90_lots + 1.0))) / 1.65))
    else:
        p90_sc = 78.0
    size_sc = 0.55 * med_sc + 0.45 * p90_sc

    # 3. Big-order share alignment (20%)
    big_sc = max(0.0, 100.0 * (1.0 - abs(sim_big - live_big) / 35.0)) if (live_big > 0 and n_ticks >= 10) else 80.0

    # 4. Trade-sign persistence alignment (20%)
    sign_sc = max(0.0, 100.0 * (1.0 - abs(sim_acf - live_acf) / 0.35)) if n_ticks >= 12 else 78.0

    total = round(0.25 * outer_sc + 0.35 * size_sc + 0.20 * big_sc + 0.20 * sign_sc, 1)
    notes: list[str] = []
    if abs(sim_outer - live_outer) > 15.0:
        notes.append(f"外盘占比偏离(SIM {sim_outer:.0f}% vs 实盘 {live_outer:.0f}%)")
    if live_median_lots > 0 and sim_med > 0 and (sim_med > live_median_lots * 2.5 or sim_med < live_median_lots * 0.4):
        notes.append(f"中位数手数偏离(SIM {sim_med}手 vs 实盘 {live_median_lots}手)")
    if n_ticks < 10:
        notes.append("逐笔样本积累中")
    diag = "；".join(notes) if notes else "逐笔手数分位、内外盘方向与同向连击特征与实盘高度贴合"

    return TapeFidelityItem(
        symbol=symbol,
        name=name,
        cap_tier=cap_tier,
        sim_ticks_count=n_ticks,
        live_outer_buy_pct=live_outer,
        sim_outer_buy_pct=sim_outer,
        live_median_lots=int(live_median_lots),
        sim_median_lots=sim_med,
        live_p90_lots=int(live_p90_lots),
        sim_p90_lots=sim_p90,
        live_big_order_share_pct=live_big,
        sim_big_order_share_pct=sim_big,
        live_sign_acf1=live_acf,
        sim_sign_acf1=sim_acf,
        sim_mean_sign_run=sim_run,
        tape_fidelity_score=total,
        diagnosis=diag,
    )
