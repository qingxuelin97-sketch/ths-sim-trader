from __future__ import annotations

from types import SimpleNamespace

from backend.engine.analytics import compute_trading_journal
from backend.models import FillRecord, Side


def _mk_fill(
    fid: str,
    sym: str,
    name: str,
    side: Side,
    price: float,
    qty: int,
    fee: float,
    ts: float,
    tstr: str,
    sdate: str = "2026-12-10",
) -> FillRecord:
    return FillRecord(
        fill_id=fid,
        order_id=f"ord_{fid}",
        symbol=sym,
        name=name,
        side=side,
        price=price,
        quantity=qty,
        lots=qty // 100,
        amount=round(price * qty, 2),
        commission=fee,
        stamp_duty=0.0,
        transfer_fee=0.0,
        total_fee=fee,
        role="TAKER",
        source="HUMAN",
        timestamp=ts,
        time_str=tstr,
        sim_date=sdate,
    )


def test_iter188_trading_journal_cumulative_pnl_curve_and_drawdown_conservation():
    # Account fills are stored newest-first; construct 3 chronological round-trips:
    # Trade 1: Buy 1000 @ 10.0, Sell 1000 @ 12.0 -> gross +2000, fees 20 -> net +1980 (cum = +1980, peak = 1980, dd = 0)
    # Trade 2: Buy 1000 @ 12.0, Sell 1000 @ 11.0 -> gross -1000, fees 20 -> net -1020 (cum = +960, peak = 1980, dd = 1020)
    # Trade 3: Buy 1000 @ 11.0, Sell 1000 @ 13.0 -> gross +2000, fees 20 -> net +1980 (cum = +2940, peak = 2940, dd = 0)
    chrono = [
        _mk_fill("f1", "sz000001", "平安银行", Side.BUY, 10.0, 1000, 10.0, 1000.0, "09:35:00", "2026-12-09"),
        _mk_fill("f2", "sz000001", "平安银行", Side.SELL, 12.0, 1000, 10.0, 1300.0, "09:40:00", "2026-12-10"),
        _mk_fill("f3", "sz000001", "平安银行", Side.BUY, 12.0, 1000, 10.0, 1400.0, "09:45:00", "2026-12-10"),
        _mk_fill("f4", "sz000001", "平安银行", Side.SELL, 11.0, 1000, 10.0, 1700.0, "09:50:00", "2026-12-11"),
        _mk_fill("f5", "sh600519", "贵州茅台", Side.BUY, 11.0, 1000, 10.0, 1800.0, "09:55:00", "2026-12-11"),
        _mk_fill("f6", "sh600519", "贵州茅台", Side.SELL, 13.0, 1000, 10.0, 2100.0, "10:00:00", "2026-12-12"),
    ]
    fake_account = SimpleNamespace(fills=list(reversed(chrono)))
    j = compute_trading_journal(fake_account)

    assert j.closed_trades == 3
    assert j.win_trades == 2
    assert j.loss_trades == 1
    assert abs(j.total_net_pnl_rmb - 2940.0) <= 0.05
    assert len(j.cumulative_pnl_curve) == 3

    p1, p2, p3 = j.cumulative_pnl_curve
    assert p1.trade_no == 1 and abs(p1.cum_net_pnl_rmb - 1980.0) <= 0.05 and p1.drawdown_rmb == 0.0
    assert p2.trade_no == 2 and abs(p2.cum_net_pnl_rmb - 960.0) <= 0.05 and abs(p2.drawdown_rmb - 1020.0) <= 0.05
    assert p3.trade_no == 3 and abs(p3.cum_net_pnl_rmb - 2940.0) <= 0.05 and p3.drawdown_rmb == 0.0
    assert abs(j.max_realized_drawdown_rmb - 1020.0) <= 0.05
    assert j.cumulative_pnl_curve[-1].cum_net_pnl_rmb == j.total_net_pnl_rmb
    assert len(j.by_symbol) == 2
