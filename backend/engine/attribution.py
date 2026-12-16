from __future__ import annotations

import time
from typing import TYPE_CHECKING

from backend.models import (
    AccountSnapshot,
    ExposureBucket,
    OrderBookSnapshot,
    PortfolioAttributionResponse,
    PositionLiquidityHealth,
    ShortBookResponse,
    StockMeta,
)

if TYPE_CHECKING:
    from backend.engine.microstructure import SimStockEngine


def compute_portfolio_attribution(
    account_id: str,
    acct_snap: AccountSnapshot,
    short_book: ShortBookResponse,
    metas: dict[str, StockMeta],
    sim_engines: dict[str, SimStockEngine],
    orderbooks: dict[str, OrderBookSnapshot],
) -> PortfolioAttributionResponse:
    """
    Institutional Portfolio Risk, Exposure & Liquidity Attribution Engine:
    - Decomposes both Long holdings and Short securities-lending liabilities by Sector, Cap Tier, and Board.
    - Computes real ADV_20D Days-to-Liquidate (at 10% participation), Kyle's Lambda 1% Impact capacity ratio,
      T+1 locked intraday ratio, and live chip-resistance / broken-board risk alerts!
    """
    eq = max(1.0, float(acct_snap.total_equity))
    long_rmb = 0.0
    short_rmb = 0.0
    t1_locked_rmb = 0.0

    sec_map: dict[str, list[float]] = {}   # label -> [gross, net, pnl, count]
    tier_map: dict[str, list[float]] = {}
    board_map: dict[str, list[float]] = {}
    health_items: list[PositionLiquidityHealth] = []
    warnings: list[str] = []

    def _acc(d: dict[str, list[float]], key: str, gross: float, net: float, pnl: float) -> None:
        r = d.get(key)
        if r is None:
            r = [0.0, 0.0, 0.0, 0.0]
            d[key] = r
        r[0] += gross
        r[1] += net
        r[2] += pnl
        r[3] += 1.0

    # 1. Long positions
    for pos in acct_snap.positions:
        if pos.total_qty <= 0:
            continue
        sym = pos.symbol
        mv = float(pos.market_value)
        long_rmb += mv
        meta = metas.get(sym)
        sim = sim_engines.get(sym)
        ob = orderbooks.get(sym)
        sector = meta.sector if meta else "综合"
        board = meta.board if meta else "MAIN"
        tier = sim._cap_tier() if sim else "MID"
        adv20 = float(sim._adv_20d_rmb if (sim and sim._adv_20d_rmb > 0) else (sim._effective_daily_turnover_rmb() if sim else 500_000_000.0))
        band_1p = float(sim._band_1pct_rmb() if sim else 2_000_000.0)
        dtl = round(mv / max(100_000.0, adv20 * 0.10), 3)
        est_imp_pct = round(min(20.0, (mv / max(60_000.0, band_1p)) * 1.0), 2)
        t1_ratio = round((pos.today_bought_qty / max(1, pos.total_qty)) * 100.0, 1) if acct_snap.t_plus_1_enabled else 0.0
        if acct_snap.t_plus_1_enabled and pos.today_bought_qty > 0:
            t1_locked_rmb += mv * (pos.today_bought_qty / max(1, pos.total_qty))

        ov_chip = ob.overhead_chip_pressure if ob else 0.0
        b_state = ob.board_state if ob else "NONE"
        att = ob.attention_score if ob else 15.0

        _acc(sec_map, sector, mv, mv, pos.unrealized_pnl)
        _acc(tier_map, tier, mv, mv, pos.unrealized_pnl)
        _acc(board_map, board, mv, mv, pos.unrealized_pnl)

        health_items.append(
            PositionLiquidityHealth(
                symbol=sym,
                name=pos.name,
                side="LONG",
                sector=sector,
                cap_tier=tier,
                board=board,
                market_value_rmb=round(mv, 2),
                weight_pct=round((mv / eq) * 100.0, 2),
                t1_locked_pct=t1_ratio,
                adv_20d_rmb=round(adv20, 2),
                days_to_liquidate_10pct_adv=dtl,
                band_1pct_rmb=round(band_1p, 2),
                est_exit_impact_pct=est_imp_pct,
                overhead_chip_pressure=ov_chip,
                board_state=b_state,
                attention_score=att,
            )
        )
        if est_imp_pct >= 2.5:
            warnings.append(f"⚠️ {pos.name}({sym}) 多头仓位 ¥{mv / 1e4:.1f}万 约为其 1% 盘口冲击容量的 {est_imp_pct:.1f} 倍，瞬时清仓滑点风险高！")
        if b_state == "BIG_NOODLE_DUMP":
            warnings.append(f"🚨 持仓 {pos.name}({sym}) 正处于炸板大面跳水状态，谨防踩踏风险！")
        if ov_chip >= 0.58:
            warnings.append(f"⚠️ 持仓 {pos.name}({sym}) 上方历史套牢筹码压力较高 ({ov_chip:.2f})，冲高易遇解套抛压。")

    # 2. Short securities-lending liabilities (融券空仓)
    for sp in short_book.positions:
        if sp.short_qty <= 0:
            continue
        sym = sp.symbol
        mv = float(sp.short_market_value)
        short_rmb += mv
        meta = metas.get(sym)
        sim = sim_engines.get(sym)
        ob = orderbooks.get(sym)
        sector = meta.sector if meta else "综合"
        board = meta.board if meta else "MAIN"
        tier = sim._cap_tier() if sim else "MID"
        adv20 = float(sim._adv_20d_rmb if (sim and sim._adv_20d_rmb > 0) else (sim._effective_daily_turnover_rmb() if sim else 500_000_000.0))
        band_1p = float(sim._band_1pct_rmb() if sim else 2_000_000.0)
        dtl = round(mv / max(100_000.0, adv20 * 0.10), 3)
        est_imp_pct = round(min(20.0, (mv / max(60_000.0, band_1p)) * 1.0), 2)
        b_state = ob.board_state if ob else "NONE"
        att = ob.attention_score if ob else 15.0

        _acc(sec_map, sector, mv, -mv, sp.unrealized_pnl)
        _acc(tier_map, tier, mv, -mv, sp.unrealized_pnl)
        _acc(board_map, board, mv, -mv, sp.unrealized_pnl)

        health_items.append(
            PositionLiquidityHealth(
                symbol=sym,
                name=sp.name,
                side="SHORT",
                sector=sector,
                cap_tier=tier,
                board=board,
                market_value_rmb=round(mv, 2),
                weight_pct=round((mv / eq) * 100.0, 2),
                t1_locked_pct=0.0,
                adv_20d_rmb=round(adv20, 2),
                days_to_liquidate_10pct_adv=dtl,
                band_1pct_rmb=round(band_1p, 2),
                est_exit_impact_pct=est_imp_pct,
                overhead_chip_pressure=ob.overhead_chip_pressure if ob else 0.0,
                board_state=b_state,
                attention_score=att,
            )
        )
        if ob and ob.is_limit_up:
            warnings.append(f"🚨 融券空仓 {sp.name}({sym}) 已被涨停封死，面临逼空无法买券还券风险！")

    gross_rmb = round(long_rmb + short_rmb, 2)
    net_rmb = round(long_rmb - short_rmb, 2)
    gross_pct = round((gross_rmb / eq) * 100.0, 2)
    net_pct = round((net_rmb / eq) * 100.0, 2)
    cash_pct = round(((acct_snap.available_cash + acct_snap.frozen_cash) / eq) * 100.0, 2)
    t1_locked_pct = round((t1_locked_rmb / max(1.0, long_rmb)) * 100.0, 1) if long_rmb > 0 else 0.0
    w_dtl = (
        round(sum(h.days_to_liquidate_10pct_adv * h.market_value_rmb for h in health_items) / max(1.0, gross_rmb), 3)
        if gross_rmb > 0
        else 0.0
    )

    def _to_buckets(d: dict[str, list[float]]) -> list[ExposureBucket]:
        items = [
            ExposureBucket(
                label=k,
                gross_rmb=round(v[0], 2),
                net_rmb=round(v[1], 2),
                weight_pct=round((v[0] / eq) * 100.0, 2),
                unrealized_pnl_rmb=round(v[2], 2),
                count=int(v[3]),
            )
            for k, v in d.items()
        ]
        items.sort(key=lambda x: x.gross_rmb, reverse=True)
        return items

    sec_buckets = _to_buckets(sec_map)
    tier_buckets = _to_buckets(tier_map)
    board_buckets = _to_buckets(board_map)

    if sec_buckets and sec_buckets[0].weight_pct >= 45.0:
        warnings.append(f"⚠️ 单一行业「{sec_buckets[0].label}」敞口占比达 {sec_buckets[0].weight_pct:.1f}%，行业集中度偏高。")
    micro_small_pct = sum(b.weight_pct for b in tier_buckets if b.label in ("MICRO", "SMALL"))
    if micro_small_pct >= 45.0:
        warnings.append(f"⚠️ 微小盘股总敞口达 {micro_small_pct:.1f}%，需重点关注盘口流动性衰减与冲击成本。")
    if long_rmb > 0 and t1_locked_pct >= 75.0:
        warnings.append(f"⚠️ 当前多头持仓 {t1_locked_pct:.0f}% 受 T+1 锁仓限制（今日买入当日不可卖出），日内缺乏止损弹性。")

    health_items.sort(key=lambda h: h.market_value_rmb, reverse=True)
    # Institutional Concentration Analytics: Herfindahl-Hirschman Index (HHI, 0..10000) & Effective N Positions (1/sum(w_i^2))
    if health_items and gross_rmb > 0:
        hhi_index = round(sum(((h.market_value_rmb / gross_rmb) * 100.0) ** 2 for h in health_items), 1)
        effective_positions = round(10000.0 / max(1.0, hhi_index), 2)
        top1_weight_pct = round(health_items[0].weight_pct, 2)
        if gross_pct < 20.0:
            div_grade = "轻仓试水"
        elif effective_positions >= 4.0:
            div_grade = "均衡分散"
        elif effective_positions >= 2.2:
            div_grade = "适度集中"
        elif effective_positions >= 1.35:
            div_grade = "高度集中"
        else:
            div_grade = "单吊重仓"
        if effective_positions < 1.5 and gross_pct >= 50.0:
            warnings.append(
                f"⚠️ 组合单票集中度极高（有效持仓数 {effective_positions:.2f} 只 / HHI {hhi_index:.0f}，重仓 {health_items[0].name} {top1_weight_pct:.1f}%），建议分散个股非系统性风险！"
            )
    else:
        hhi_index = 0.0
        effective_positions = 0.0
        top1_weight_pct = 0.0
        div_grade = "空仓"

    if health_items:
        top_sec = sec_buckets[0].label if sec_buckets else "无"
        summary = (
            f"账户[{account_id}] 总权益 ¥{eq:,.0f}：总风险敞口 {gross_pct:.1f}%（净敞口 {net_pct:+.1f}%，多 ¥{long_rmb / 1e4:.1f}万 / 空 ¥{short_rmb / 1e4:.1f}万），"
            f"第一重仓板块【{top_sec}】，有效持仓 {effective_positions:.1f} 只（{div_grade} · HHI {hhi_index:.0f}），10%ADV加权变现 {w_dtl:.2f}天，T+1锁仓 {t1_locked_pct:.0f}%，共 {len(warnings)} 项风控提示。"
        )
    else:
        summary = f"账户[{account_id}] 当前空仓观望（现金占比 {cash_pct:.1f}%），无持仓风险敞口。"

    return PortfolioAttributionResponse(
        timestamp=time.time(),
        account_id=account_id,
        total_equity_rmb=round(eq, 2),
        cash_weight_pct=cash_pct,
        long_exposure_rmb=round(long_rmb, 2),
        short_exposure_rmb=round(short_rmb, 2),
        gross_exposure_rmb=gross_rmb,
        net_exposure_rmb=net_rmb,
        gross_exposure_pct=gross_pct,
        net_exposure_pct=net_pct,
        t1_locked_weight_pct=t1_locked_pct,
        weighted_days_to_liquidate=w_dtl,
        hhi_index=hhi_index,
        effective_positions=effective_positions,
        top1_weight_pct=top1_weight_pct,
        diversification_grade=div_grade,
        sector_exposures=sec_buckets,
        cap_tier_exposures=tier_buckets,
        board_exposures=board_buckets,
        positions_health=health_items,
        risk_warnings=warnings,
        summary=summary,
    )
