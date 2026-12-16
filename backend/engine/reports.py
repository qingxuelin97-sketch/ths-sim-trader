from __future__ import annotations

import csv
import io
import time
from typing import Any

from backend.models import (
    AccountSnapshot,
    ComplianceReportResponse,
    OrderStatus,
    Side,
    SymbolFeeBreakdown,
    TradingJournalResponse,
)


def build_compliance_report(
    account: Any,
    snapshot: AccountSnapshot,
    hub: Any,
    stp_events_count: int = 0,
    account_id: str = "default",
) -> ComplianceReportResponse:
    """
    Generate an institutional A-share Tax, Fee & Regulatory Compliance Reconciliation Report:
    - Exact commission / stamp duty / transfer fee / dividend tax / margin interest reconciliation.
    - Exchange quant-supervision metrics: Cancel-to-Order Ratio (撤单率), Order-to-Trade Ratio (报撤比),
      Wash-Trade / STP prevention count, risk breach & forced-liquidation audit counts.
    """
    fills = list(account.fills)
    orders = list(account.orders.values())
    cash_flows = list(account.cash_flows)

    buy_notional = 0.0
    sell_notional = 0.0
    tot_comm = 0.0
    tot_stamp = 0.0
    tot_trans = 0.0
    sym_map: dict[str, dict[str, Any]] = {}

    for f in fills:
        if f.side == Side.BUY:
            buy_notional += f.amount
        else:
            sell_notional += f.amount
        tot_comm += f.commission
        tot_stamp += f.stamp_duty
        tot_trans += f.transfer_fee

        bucket = sym_map.setdefault(
            f.symbol,
            {
                "symbol": f.symbol,
                "name": f.name,
                "fills_count": 0,
                "turnover_rmb": 0.0,
                "commission_rmb": 0.0,
                "stamp_duty_rmb": 0.0,
                "transfer_fee_rmb": 0.0,
                "total_fee_rmb": 0.0,
            },
        )
        bucket["fills_count"] += 1
        bucket["turnover_rmb"] += f.amount
        bucket["commission_rmb"] += f.commission
        bucket["stamp_duty_rmb"] += f.stamp_duty
        bucket["transfer_fee_rmb"] += f.transfer_fee
        bucket["total_fee_rmb"] += f.total_fee

    total_turnover = round(buy_notional + sell_notional, 2)
    tot_comm = round(tot_comm, 2)
    tot_stamp = round(tot_stamp, 2)
    tot_trans = round(tot_trans, 2)
    tot_trade_fees = round(tot_comm + tot_stamp + tot_trans, 2)

    div_net = 0.0
    div_tax = 0.0
    margin_int_paid = 0.0
    for cf in cash_flows:
        if "分红送转" in cf.action:
            div_net += max(0.0, cf.amount)
            div_tax += max(0.0, cf.fee)
        elif "偿还融资" in cf.action:
            margin_int_paid += max(0.0, cf.fee)

    eff_bps = round((tot_trade_fees / total_turnover) * 10_000.0, 2) if total_turnover > 0 else 0.0
    fee_drag = round((tot_trade_fees / max(1.0, account.initial_cash)) * 100.0, 3)

    n_orders = len(orders)
    n_filled = sum(1 for o in orders if o.filled_quantity > 0)
    # Count pure unfilled cancellations separately so partially-filled IOC orders
    # are never double-counted as both filled and cancelled.
    n_cancelled = sum(1 for o in orders if o.status == OrderStatus.CANCELLED and o.filled_quantity == 0)
    n_rejected = sum(1 for o in orders if o.status == OrderStatus.REJECTED)
    cancel_ratio = round((n_cancelled / n_orders) * 100.0, 2) if n_orders > 0 else 0.0
    otr = round(n_orders / max(1, n_filled), 2) if n_orders > 0 else 0.0

    audit_events = hub.list_audit_events(limit=500) if hub is not None else []
    risk_rejects = sum(1 for e in audit_events if e.event_type in ("RISK_BLOCKED", "ORDER_REJECTED"))
    margin_liqs = sum(1 for e in audit_events if e.event_type == "MARGIN_LIQUIDATION")
    alert_hits = sum(1 for e in audit_events if e.event_type == "ALERT_TRIGGERED")

    notes: list[str] = []
    status = "COMPLIANT"
    if margin_liqs > 0 or (risk_rejects >= 5):
        status = "WARNING_RISK_OR_MARGIN"
        if margin_liqs > 0:
            notes.append(f"触发过 {margin_liqs} 次两融强平处置，请核查维持担保比例与杠杆管理。")
        if risk_rejects >= 5:
            notes.append(f"累计 {risk_rejects} 次风控/合规拒单拦截，建议检查策略仓位上限与价格笼子参数。")
    elif n_orders >= 10 and cancel_ratio >= 60.0:
        status = "ATTENTION_HIGH_CANCEL_RATIO"
        notes.append(f"当前撤单率 {cancel_ratio:.1f}%（≥60%），高撤单率在 A 股程序化交易监管中属于重点关注行为。")
    else:
        notes.append("交易税费账实相符，委托撤单率与程序化合规指标均处于正常区间。")

    if stp_events_count > 0:
        notes.append(f"自成交防范 (STP) 已成功拦截/核减 {stp_events_count} 次潜在对倒自成交。")
    if div_tax > 0:
        notes.append(f"累计代扣股息红利税 ¥{div_tax:,.2f}，税后红利入账 ¥{div_net:,.2f}。")

    by_sym = [
        SymbolFeeBreakdown(
            symbol=b["symbol"],
            name=b["name"],
            fills_count=b["fills_count"],
            turnover_rmb=round(b["turnover_rmb"], 2),
            commission_rmb=round(b["commission_rmb"], 2),
            stamp_duty_rmb=round(b["stamp_duty_rmb"], 2),
            transfer_fee_rmb=round(b["transfer_fee_rmb"], 2),
            total_fee_rmb=round(b["total_fee_rmb"], 2),
        )
        for b in sorted(sym_map.values(), key=lambda x: x["turnover_rmb"], reverse=True)
    ]

    return ComplianceReportResponse(
        timestamp=time.time(),
        account_id=account_id,
        trading_day=account.trading_day,
        initial_cash_rmb=round(account.initial_cash, 2),
        total_equity_rmb=snapshot.total_equity,
        net_pnl_rmb=snapshot.total_pnl,
        buy_notional_rmb=round(buy_notional, 2),
        sell_notional_rmb=round(sell_notional, 2),
        total_turnover_rmb=total_turnover,
        total_commission_rmb=tot_comm,
        total_stamp_duty_rmb=tot_stamp,
        total_transfer_fee_rmb=tot_trans,
        total_trade_fees_rmb=tot_trade_fees,
        dividend_net_received_rmb=round(div_net, 2),
        dividend_tax_paid_rmb=round(div_tax, 2),
        margin_interest_paid_rmb=round(margin_int_paid, 2),
        margin_interest_accrued_rmb=round(account.accrued_margin_interest, 2),
        effective_fee_bps=eff_bps,
        fee_drag_on_initial_pct=fee_drag,
        orders_total=n_orders,
        orders_filled=n_filled,
        orders_cancelled=n_cancelled,
        orders_rejected=n_rejected,
        fills_total=len(fills),
        cancel_to_order_ratio_pct=cancel_ratio,
        order_to_trade_ratio=otr,
        stp_prevented_count=stp_events_count,
        risk_reject_count=risk_rejects,
        margin_liquidation_count=margin_liqs,
        alert_triggered_count=alert_hits,
        compliance_status=status,  # type: ignore[arg-type]
        compliance_notes=notes,
        by_symbol_fees=by_sym,
    )


def export_fills_csv(account: Any) -> str:
    """Export all fills as UTF-8-BOM CSV (Excel-safe Chinese headers & names)."""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow([
        "成交编号", "委托编号", "时间", "代码", "名称", "方向", "角色",
        "成交价", "股数", "手数", "成交额(元)", "佣金(元)", "印花税(元)", "过户费(元)", "合计费用(元)", "来源", "仿真日期",
    ])
    for f in account.fills:
        w.writerow([
            f.fill_id, f.order_id, f.time_str, f.symbol, f.name,
            "买入" if f.side == Side.BUY else "卖出", f.role,
            f"{f.price:.2f}", f.quantity, f.lots, f"{f.amount:.2f}",
            f"{f.commission:.2f}", f"{f.stamp_duty:.2f}", f"{f.transfer_fee:.2f}", f"{f.total_fee:.2f}",
            f.source, getattr(f, "sim_date", "") or "",
        ])
    return buf.getvalue()


def export_journal_csv(journal: TradingJournalResponse) -> str:
    """Export FIFO-matched round-trip trading journal as UTF-8-BOM CSV."""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow([
        "回合序号", "代码", "名称", "股数", "建仓时间", "平仓时间", "持仓秒数",
        "建仓均价", "平仓均价", "毛盈亏(元)", "总费用(元)", "净盈亏(元)", "净收益率(%)", "胜负", "来源",
    ])
    for t in journal.trades:
        w.writerow([
            t.trade_no, t.symbol, t.name, t.quantity, t.entry_time, t.exit_time, f"{t.holding_sec:.1f}",
            f"{t.entry_price:.4f}", f"{t.exit_price:.4f}", f"{t.gross_pnl_rmb:.2f}",
            f"{t.total_fees_rmb:.2f}", f"{t.net_pnl_rmb:.2f}", f"{t.net_return_pct:.2f}",
            t.outcome, t.source,
        ])
    return buf.getvalue()


def export_cashflows_csv(account: Any) -> str:
    """Export cash-flow ledger (trades, dividends, margin interest, fees) as UTF-8-BOM CSV."""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(["流水编号", "时间", "标的", "摘要动作", "发生金额(元)", "税费/利息(元)", "变动后可用余额(元)", "备注"])
    for cf in account.cash_flows:
        w.writerow([
            cf.id, cf.time_str, cf.symbol, cf.action,
            f"{cf.amount:.2f}", f"{cf.fee:.2f}", f"{cf.balance_after:.2f}", cf.note,
        ])
    return buf.getvalue()


def export_audit_csv(audit_events: list[Any]) -> str:
    """Export structured execution & risk compliance audit events as UTF-8-BOM CSV."""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(["事件编号", "时间", "级别", "事件类型", "标的", "摘要"])
    for ev in audit_events:
        w.writerow([
            getattr(ev, "event_id", ""),
            getattr(ev, "time_str", ""),
            getattr(ev, "severity", "INFO"),
            getattr(ev, "event_type", ""),
            getattr(ev, "symbol", "") or "",
            getattr(ev, "summary", ""),
        ])
    return buf.getvalue()
