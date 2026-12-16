from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.engine.reports import build_compliance_report, export_audit_csv, export_fills_csv
from backend.main import app
from backend.models import (
    AccountSnapshot,
    AuditEventRecord,
    FeeConfig,
    FillRecord,
    OrderRecord,
    OrderStatus,
    OrderType,
    Side,
)


def test_iter190_compliance_no_ioc_double_count_authentic_otr_and_audit_csv():
    orders = {
        "o1": OrderRecord(
            order_id="o1",
            symbol="sh600519",
            name="贵州茅台",
            side=Side.BUY,
            order_type=OrderType.BEST_5_IOC,
            price=1500.0,
            quantity=300,
            filled_quantity=200,
            avg_fill_price=1500.0,
            status=OrderStatus.CANCELLED,  # IOC partial fill whose remainder auto-cancelled
            created_at=1.0,
            updated_at=1.1,
            time_str="10:00:00",
        ),
        "o2": OrderRecord(
            order_id="o2",
            symbol="sh600519",
            name="贵州茅台",
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            price=1510.0,
            quantity=200,
            filled_quantity=200,
            avg_fill_price=1510.0,
            status=OrderStatus.FILLED,
            created_at=2.0,
            updated_at=2.1,
            time_str="10:01:00",
        ),
        "o3": OrderRecord(
            order_id="o3",
            symbol="sh600519",
            name="贵州茅台",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            price=1490.0,
            quantity=100,
            filled_quantity=0,
            avg_fill_price=0.0,
            status=OrderStatus.CANCELLED,  # Pure unfilled cancel
            created_at=3.0,
            updated_at=3.5,
            time_str="10:02:00",
        ),
        "o4": OrderRecord(
            order_id="o4",
            symbol="sh600519",
            name="贵州茅台",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            price=2000.0,
            quantity=100,
            filled_quantity=0,
            avg_fill_price=0.0,
            status=OrderStatus.REJECTED,
            created_at=4.0,
            updated_at=4.1,
            time_str="10:03:00",
        ),
    }

    # 5 child fills across 2 executed orders (simulating multi-level sweep fills)
    fills = [
        FillRecord(
            fill_id=f"f{i}",
            order_id="o1" if i <= 2 else "o2",
            symbol="sh600519",
            name="贵州茅台",
            side=Side.BUY if i <= 2 else Side.SELL,
            price=1500.0 if i <= 2 else 1510.0,
            quantity=100 if i != 5 else 0,
            lots=1 if i != 5 else 0,
            amount=150000.0 if i <= 2 else (151000.0 if i < 5 else 0.0),
            commission=37.5,
            stamp_duty=0.0 if i <= 2 else 75.5,
            transfer_fee=1.5,
            total_fee=39.0 if i <= 2 else 114.5,
            timestamp=float(i),
            time_str=f"10:0{i}:00",
            sim_date="2026-12-11",
            role="TAKER",
            source="HUMAN",
        )
        for i in range(1, 5)
    ]

    account = SimpleNamespace(
        trading_day=2,
        initial_cash=1_000_000.0,
        accrued_margin_interest=0.0,
        orders=orders,
        fills=fills,
        cash_flows=[],
    )
    snap = AccountSnapshot(
        initial_cash=1_000_000.0,
        available_cash=1_001_000.0,
        frozen_cash=0.0,
        market_value=0.0,
        total_equity=1_001_000.0,
        total_pnl=1_000.0,
        total_pnl_pct=0.1,
        day_pnl=1_000.0,
        day_pnl_pct=0.1,
        realized_pnl=1_000.0,
        unrealized_pnl=0.0,
        total_fees_paid=307.0,
        total_slippage_cost=0.0,
        trade_count=4,
        trading_day=2,
        positions=[],
        fee_config=FeeConfig(),
    )
    audit_ev = AuditEventRecord(
        event_id="ev1",
        timestamp=10.0,
        time_str="10:03:00",
        event_type="ORDER_REJECTED",
        severity="WARN",
        symbol="sh600519",
        summary="价格笼子拦截",
    )
    hub = SimpleNamespace(list_audit_events=lambda limit=500: [audit_ev])

    rep = build_compliance_report(account=account, snapshot=snap, hub=hub, stp_events_count=0)
    assert rep.orders_total == 4
    assert rep.orders_filled == 2
    assert rep.orders_cancelled == 1, f"Partially-filled IOC order must not be counted as unfilled cancel, got {rep.orders_cancelled}"
    assert rep.orders_rejected == 1
    assert rep.orders_filled + rep.orders_cancelled + rep.orders_rejected <= rep.orders_total
    assert rep.cancel_to_order_ratio_pct == 25.0
    assert rep.order_to_trade_ratio == 2.0, f"OTR must be orders/filled_orders=2.0, got {rep.order_to_trade_ratio}"
    assert len(rep.by_symbol_fees) == 1 and rep.by_symbol_fees[0].symbol == "sh600519"

    fills_csv = export_fills_csv(account)
    assert fills_csv.startswith("\ufeff成交编号,")
    assert "仿真日期" in fills_csv.splitlines()[0]
    assert "2026-12-11" in fills_csv

    audit_csv = export_audit_csv([audit_ev])
    assert audit_csv.startswith("\ufeff事件编号,时间,级别,事件类型,标的,摘要")
    assert "ORDER_REJECTED" in audit_csv and "价格笼子拦截" in audit_csv

    client = TestClient(app)
    r = client.get("/api/v1/account/export/audit.csv")
    assert r.status_code == 200
    assert "text/csv" in r.headers.get("content-type", "")
    assert r.text.startswith("\ufeff事件编号,")
