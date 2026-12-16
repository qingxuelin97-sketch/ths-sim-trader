from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Optional

from backend.engine.rules import calc_fees, now_cn_str, validate_buy_quantity, validate_sell_quantity
from backend.models import (
    AccountSnapshot,
    CashFlowItem,
    CorporateActionResponse,
    EquityCurvePoint,
    FeeConfig,
    FillRecord,
    MarginStatusResponse,
    ModelLogItem,
    OrderRecord,
    OrderStatus,
    OrderType,
    PositionItem,
    ShortBookResponse,
    ShortPositionItem,
    Side,
)


class PositionLedger:
    def __init__(self, symbol: str, name: str):
        self.symbol = symbol
        self.name = name
        self.total_qty: int = 0
        self.today_bought_qty: int = 0
        self.frozen_sell_qty: int = 0
        self.total_cost: float = 0.0
        self.realized_pnl: float = 0.0

    @property
    def avg_cost(self) -> float:
        return round(self.total_cost / self.total_qty, 4) if self.total_qty > 0 else 0.0

    def available_qty(self, t_plus_1_enabled: bool) -> int:
        if t_plus_1_enabled:
            return max(0, self.total_qty - self.today_bought_qty - self.frozen_sell_qty)
        return max(0, self.total_qty - self.frozen_sell_qty)


class ShortPositionLedger:
    """Authentic Chinese A-Share Securities Lending (融券) Short Liability Ledger."""

    def __init__(self, symbol: str, name: str):
        self.symbol = symbol
        self.name = name
        self.short_qty: int = 0
        self.total_gross_proceeds: float = 0.0
        self.frozen_proceeds: float = 0.0
        self.realized_pnl: float = 0.0

    @property
    def avg_short_price(self) -> float:
        return round(self.total_gross_proceeds / self.short_qty, 4) if self.short_qty > 0 else 0.0


class TradingAccount:
    """
    Realistic Chinese A-Share Trading Account:
    - Enforces T+1 settlement (today's buys locked until next trading day)
    - Exact cash freeze on buy order submission & refund on price improvement/cancel
    - Exact share freeze on sell order submission & release on cancel
    - Real A-share fees (commission + min 5 RMB option + sell stamp duty + transfer fee)
    - Slippage & execution quality analytics
    - Audit trail of Model / AI Agent API actions
    """

    def __init__(self, initial_cash: float = 1_000_000.0, fee_config: Optional[FeeConfig] = None):
        self.fee_config = fee_config or FeeConfig()
        self.t_plus_1_enabled: bool = True
        self.reset(initial_cash)

    def reset(self, initial_cash: float = 1_000_000.0) -> None:
        self.initial_cash: float = float(initial_cash)
        self.available_cash: float = float(initial_cash)
        self.frozen_cash: float = 0.0
        # Authentic A-Share Margin Trading (两融: 融资 + 融券) ledger
        self.margin_enabled: bool = False
        self.max_leverage: float = 2.0
        self.margin_annual_rate_pct: float = 8.35
        self.short_annual_rate_pct: float = 10.35
        self.margin_debt: float = 0.0
        self.accrued_margin_interest: float = 0.0
        self.short_positions: dict[str, ShortPositionLedger] = {}
        self.prev_day_equity: float = float(initial_cash)
        self.total_fees_paid: float = 0.0
        self.total_slippage_cost: float = 0.0
        self.total_realized_pnl: float = 0.0
        self.closed_wins: int = 0
        self.closed_losses: int = 0
        self.gross_profit: float = 0.0
        self.gross_loss: float = 0.0
        self.peak_equity: float = float(initial_cash)
        self.max_drawdown_pct: float = 0.0
        self._last_curve_ts: float = time.time()
        self.equity_curve: list[EquityCurvePoint] = [
            EquityCurvePoint(time_str=now_cn_str(), equity=round(float(initial_cash), 2), pnl_pct=0.0)
        ]
        self.trading_day: int = 1
        self.positions: dict[str, PositionLedger] = {}
        self.orders: dict[str, OrderRecord] = {}
        self.order_sequence: list[str] = []
        self.fills: list[FillRecord] = []
        self.cash_flows: list[CashFlowItem] = []
        self.model_logs: list[ModelLogItem] = []
        self._add_cash_flow("SYSTEM", "账户初始化", initial_cash, 0.0, f"初始本金 ¥{initial_cash:,.2f}")

    def _add_cash_flow(self, symbol: str, action: str, amount: float, fee: float, note: str) -> None:
        ts = time.time()
        self.cash_flows.insert(
            0,
            CashFlowItem(
                id=f"cf_{uuid.uuid4().hex[:10]}",
                time_str=now_cn_str(ts),
                timestamp=ts,
                symbol=symbol,
                action=action,
                amount=round(amount, 2),
                fee=round(fee, 2),
                balance_after=round(self.available_cash, 2),
                note=note,
            ),
        )
        if len(self.cash_flows) > 500:
            self.cash_flows = self.cash_flows[:500]

    def log_model_action(
        self,
        source: str,
        action: str,
        symbol: str,
        detail: str,
        status: str,
        requested_qty: int = 0,
        filled_qty: int = 0,
        slippage_bps: float = 0.0,
    ) -> None:
        ts = time.time()
        self.model_logs.insert(
            0,
            ModelLogItem(
                id=f"ml_{uuid.uuid4().hex[:10]}",
                timestamp=ts,
                time_str=now_cn_str(ts),
                source=source,
                action=action,
                symbol=symbol,
                detail=detail,
                status=status,
                requested_qty=requested_qty,
                filled_qty=filled_qty,
                slippage_bps=round(slippage_bps, 2),
            ),
        )
        if len(self.model_logs) > 300:
            self.model_logs = self.model_logs[:300]

    def validate_and_freeze_order(
        self,
        symbol: str,
        name: str,
        side: Side,
        order_type: OrderType,
        freeze_price: float,
        quantity: int,
        board: str = "MAIN",
        use_margin: bool = False,
        latest_prices: Optional[dict[str, float]] = None,
    ) -> tuple[bool, str, float]:
        """
        Validate A-share lot rules (including STAR 200+1 rule), T+1 sellability, and cash/margin sufficiency.
        Returns (ok, reject_reason, frozen_cash_amount).
        """
        if quantity <= 0:
            return False, "委托股数必须大于 0", 0.0

        if side == Side.BUY:
            ok_qty, err_qty = validate_buy_quantity(board, quantity)
            if not ok_qty:
                return False, err_qty, 0.0
            if use_margin and (board == "ST" or "ST" in name.upper()):
                return (
                    False,
                    f"{name}({symbol}) 为风险警示(ST/*ST)标的，依据沪深交易所两融细则禁止融资买入",
                    0.0,
                )
            est_notional = freeze_price * quantity
            comm, stamp, trans = calc_fees(Side.BUY, est_notional, self.fee_config)
            need_cash = round(est_notional + comm + stamp + trans, 2)
            if self.available_cash + 1e-6 >= need_cash:
                self.available_cash = round(self.available_cash - need_cash, 2)
                self.frozen_cash = round(self.frozen_cash + need_cash, 2)
                return True, "", need_cash
            if use_margin:
                if not self.margin_enabled:
                    return False, "两融模式未开启：请先调用 POST /api/v1/account/margin/config 开启融资融券权限", 0.0
                ms = self.get_margin_status(latest_prices or {})
                if ms.risk_status == "LIQUIDATION_130":
                    return False, f"维持担保比例 {ms.maintenance_ratio_pct:.1f}% < 130% 强平线，禁止新增融资买入！", 0.0
                shortfall = round(need_cash - max(0.0, self.available_cash), 2)
                if shortfall > ms.margin_buying_power + 1e-6:
                    return (
                        False,
                        f"融资额度不足：需借入 ¥{shortfall:,.2f}，当前最大可融资额度 ¥{ms.margin_buying_power:,.2f}（最高 {self.max_leverage:.1f}x）",
                        0.0,
                    )
                cash_used = round(max(0.0, self.available_cash), 2)
                self.available_cash = round(self.available_cash - cash_used, 2)
                self.margin_debt = round(self.margin_debt + shortfall, 2)
                self.frozen_cash = round(self.frozen_cash + need_cash, 2)
                self._add_cash_flow(
                    symbol,
                    "融资借入",
                    shortfall,
                    0.0,
                    f"融资买入 {name} 借入 ¥{shortfall:,.2f}（年化 {self.margin_annual_rate_pct:.2f}%）",
                )
                return True, "", need_cash
            return (
                False,
                f"可用资金不足：需要 ¥{need_cash:,.2f}（含预估费用），当前可用 ¥{self.available_cash:,.2f}",
                0.0,
            )
        else:
            pos = self.positions.get(symbol)
            if pos is None or pos.total_qty <= 0:
                return False, f"当前无 {name}({symbol}) 持仓，A股现货不支持裸卖空", 0.0
            avail = pos.available_qty(self.t_plus_1_enabled)
            if quantity > avail:
                if self.t_plus_1_enabled and pos.today_bought_qty > 0 and quantity <= (pos.total_qty - pos.frozen_sell_qty):
                    return (
                        False,
                        f"T+1 交收限制：当日买入 {pos.today_bought_qty} 股次日方可卖出，当前可卖仅 {avail} 股",
                        0.0,
                    )
                return False, f"可卖股数不足：委托 {quantity} 股，当前可卖 {avail} 股（冻结 {pos.frozen_sell_qty} 股）", 0.0
            ok_sell, err_sell = validate_sell_quantity(board, quantity, avail)
            if not ok_sell:
                return False, err_sell, 0.0
            pos.frozen_sell_qty += quantity
            return True, "", 0.0

    def create_order_record(
        self,
        symbol: str,
        name: str,
        side: Side,
        order_type: OrderType,
        price: float,
        quantity: int,
        frozen_cash: float,
        source: str,
        reason: str,
        benchmark_price: float = 0.0,
        display_quantity: Optional[int] = None,
        latency_ms: int = 0,
        time_str_override: Optional[str] = None,
    ) -> OrderRecord:
        ts = time.time()
        oid = f"ORD{int(ts * 1000) % 10_000_000}_{uuid.uuid4().hex[:5].upper()}"
        rec = OrderRecord(
            order_id=oid,
            symbol=symbol,
            name=name,
            side=side,
            order_type=order_type,
            price=round(price, 2),
            quantity=quantity,
            display_quantity=display_quantity,
            filled_quantity=0,
            remaining_quantity=quantity,
            avg_fill_price=0.0,
            status=OrderStatus.NEW,
            created_at=ts,
            updated_at=ts,
            time_str=time_str_override or now_cn_str(ts),
            source=source,
            reason=reason,
            frozen_cash=round(frozen_cash, 2),
            benchmark_price=round(benchmark_price, 2),
            latency_ms=latency_ms,
        )
        self.orders[oid] = rec
        self.order_sequence.insert(0, oid)
        if len(self.order_sequence) > 500:
            old_oid = self.order_sequence.pop()
            old = self.orders.get(old_oid)
            if old and old.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED):
                self.orders.pop(old_oid, None)
        return rec

    def apply_fill(
        self,
        order: OrderRecord,
        fill_price: float,
        fill_qty: int,
        role: str,
        time_str_override: Optional[str] = None,
        sim_date: str = "",
        sim_time: str = "",
    ) -> FillRecord:
        """Settle a single partial or full fill on an order with exact cash/position/fee math."""
        ts = time.time()
        amount = round(fill_price * fill_qty, 2)
        comm, stamp, trans = calc_fees(order.side, amount, self.fee_config)
        # Note: if an order fills in multiple partials, avoid charging min_commission repeatedly per micro-fill
        # when already charged on earlier fill of the same order
        if order.filled_quantity > 0 and self.fee_config.min_commission > 0:
            total_amt_after = order.avg_fill_price * order.filled_quantity + amount
            expected_total_comm = round(max(self.fee_config.min_commission, total_amt_after * self.fee_config.commission_rate), 2)
            comm = round(max(0.0, expected_total_comm - order.total_commission), 2)

        total_fee = round(comm + stamp + trans, 2)
        self.total_fees_paid = round(self.total_fees_paid + total_fee, 2)

        norm_role = "AUCTION" if role == "AUCTION" else ("TAKER" if role == "TAKER" else "MAKER")
        fill = FillRecord(
            fill_id=f"F{uuid.uuid4().hex[:10].upper()}",
            order_id=order.order_id,
            symbol=order.symbol,
            name=order.name,
            side=order.side,
            price=round(fill_price, 2),
            quantity=fill_qty,
            lots=fill_qty // 100,
            amount=amount,
            commission=comm,
            stamp_duty=stamp,
            transfer_fee=trans,
            total_fee=total_fee,
            timestamp=ts,
            time_str=time_str_override or now_cn_str(ts),
            sim_date=sim_date,
            sim_time=sim_time,
            role=norm_role,  # type: ignore[arg-type]
            source=order.source,
        )

        # Update order aggregates
        prev_notional = order.avg_fill_price * order.filled_quantity
        order.filled_quantity += fill_qty
        order.remaining_quantity = max(0, order.quantity - order.filled_quantity)
        order.avg_fill_price = round((prev_notional + amount) / order.filled_quantity, 4)
        order.total_commission = round(order.total_commission + comm, 2)
        order.total_stamp_duty = round(order.total_stamp_duty + stamp, 2)
        order.total_transfer_fee = round(order.total_transfer_fee + trans, 2)
        order.updated_at = ts
        order.fills.append(fill)

        # Slippage vs benchmark price at submission
        if order.benchmark_price > 0:
            if order.side == Side.BUY:
                diff = fill_price - order.benchmark_price
            else:
                diff = order.benchmark_price - fill_price
            slip_cost = round(diff * fill_qty, 2)
            order.slippage_cost = round(order.slippage_cost + slip_cost, 2)
            self.total_slippage_cost = round(self.total_slippage_cost + slip_cost, 2)
            avg_diff = (order.avg_fill_price - order.benchmark_price) if order.side == Side.BUY else (order.benchmark_price - order.avg_fill_price)
            order.slippage_bps = round((avg_diff / order.benchmark_price) * 10_000.0, 2)

        # Settle cash & position
        if order.side == Side.BUY:
            actual_spend = round(amount + total_fee, 2)
            # Release proportional frozen cash or exact frozen cash on final fill
            if order.remaining_quantity == 0:
                release_frozen = order.frozen_cash
                order.frozen_cash = 0.0
            else:
                prop = fill_qty / (order.remaining_quantity + fill_qty)
                release_frozen = round(order.frozen_cash * prop, 2)
                order.frozen_cash = round(max(0.0, order.frozen_cash - release_frozen), 2)

            self.frozen_cash = round(max(0.0, self.frozen_cash - release_frozen), 2)
            refund = round(release_frozen - actual_spend, 2)
            self.available_cash = round(self.available_cash + refund, 2)

            pos = self.positions.get(order.symbol)
            if pos is None:
                pos = PositionLedger(order.symbol, order.name)
                self.positions[order.symbol] = pos
            pos.total_qty += fill_qty
            pos.today_bought_qty += fill_qty
            pos.total_cost = round(pos.total_cost + amount + total_fee, 2)

            self._add_cash_flow(
                order.symbol,
                f"买入成交({fill.role})",
                -actual_spend,
                total_fee,
                f"{order.name} {fill_qty}股 @ ¥{fill_price:.2f}",
            )
        else:
            pos = self.positions[order.symbol]
            cost_per_share = pos.total_cost / pos.total_qty if pos.total_qty > 0 else fill_price
            reduced_cost = cost_per_share * fill_qty
            net_proceeds = round(amount - total_fee, 2)
            realized = round(net_proceeds - reduced_cost, 2)

            pos.total_qty -= fill_qty
            pos.frozen_sell_qty = max(0, pos.frozen_sell_qty - fill_qty)
            pos.total_cost = round(max(0.0, pos.total_cost - reduced_cost), 2)
            pos.realized_pnl = round(pos.realized_pnl + realized, 2)
            self.total_realized_pnl = round(self.total_realized_pnl + realized, 2)
            if realized > 0:
                self.closed_wins += 1
                self.gross_profit = round(self.gross_profit + realized, 2)
            elif realized < 0:
                self.closed_losses += 1
                self.gross_loss = round(self.gross_loss + abs(realized), 2)
            if pos.total_qty <= 0:
                pos.total_qty = 0
                pos.today_bought_qty = 0
                pos.frozen_sell_qty = 0
                pos.total_cost = 0.0

            self.available_cash = round(self.available_cash + net_proceeds, 2)
            self._add_cash_flow(
                order.symbol,
                f"卖出成交({fill.role})",
                net_proceeds,
                total_fee,
                f"{order.name} {fill_qty}股 @ ¥{fill_price:.2f}（实现盈亏 ¥{realized:+.2f}）",
            )

        self.fills.insert(0, fill)
        if len(self.fills) > 1000:
            self.fills = self.fills[:1000]

        if order.remaining_quantity == 0:
            order.status = OrderStatus.FILLED
            order.queue_ahead = 0
        else:
            order.status = OrderStatus.PARTIALLY_FILLED

        return fill

    def release_unfilled(self, order: OrderRecord, status: OrderStatus, reason: str = "") -> None:
        """Unfreeze remaining cash or sell shares when an order is cancelled or rejected."""
        unfilled = order.remaining_quantity
        if order.side == Side.BUY and order.frozen_cash > 0:
            refund = order.frozen_cash
            order.frozen_cash = 0.0
            self.frozen_cash = round(max(0.0, self.frozen_cash - refund), 2)
            self.available_cash = round(self.available_cash + refund, 2)
        elif order.side == Side.SELL and unfilled > 0:
            pos = self.positions.get(order.symbol)
            if pos is not None:
                pos.frozen_sell_qty = max(0, pos.frozen_sell_qty - unfilled)

        order.remaining_quantity = 0
        order.queue_ahead = 0
        order.status = status
        order.updated_at = time.time()
        if reason:
            if status == OrderStatus.REJECTED:
                order.reject_reason = reason
            else:
                order.liquidity_note = reason

    def decrement_resting_order(
        self,
        order: OrderRecord,
        dec_qty: int,
        fully_cancelled: bool,
        reason: str = "STP自成交防对倒核减挂单",
    ) -> None:
        """Partially or fully cancel a resting order due to Self-Trade Prevention (STP)."""
        if fully_cancelled or dec_qty >= order.remaining_quantity:
            self.release_unfilled(order, OrderStatus.CANCELLED, reason)
            return
        if dec_qty <= 0 or order.remaining_quantity <= 0:
            return
        prev_rem = order.remaining_quantity
        if order.side == Side.BUY and order.frozen_cash > 0:
            refund = round(order.frozen_cash * (dec_qty / prev_rem), 2)
            refund = min(refund, order.frozen_cash)
            order.frozen_cash = round(order.frozen_cash - refund, 2)
            self.frozen_cash = round(max(0.0, self.frozen_cash - refund), 2)
            self.available_cash = round(self.available_cash + refund, 2)
        elif order.side == Side.SELL:
            pos = self.positions.get(order.symbol)
            if pos is not None:
                pos.frozen_sell_qty = max(0, pos.frozen_sell_qty - dec_qty)
        order.remaining_quantity = max(0, prev_rem - dec_qty)
        order.quantity = max(order.filled_quantity, order.quantity - dec_qty)
        order.updated_at = time.time()
        order.liquidity_note = f"{reason} (-{dec_qty}股)"

    def advance_trading_day(
        self,
        latest_prices: dict[str, float],
        sim_date_label: Optional[str] = None,
    ) -> None:
        """Simulate end-of-day T+1 settlement, force-record daily NAV point & accrue daily A-share margin financing interest."""
        snap = self.snapshot(latest_prices)
        self.prev_day_equity = snap.total_equity
        self.trading_day += 1
        # Force-append a clean daily equity-curve point on EVERY simulated day roll (bypassing the 3s wall-clock
        # throttle so rapid `+5日/+10日/+20日` multi-day runs preserve every single daily NAV & drawdown sample!)
        day_lbl = sim_date_label or f"D{self.trading_day}"
        self._last_curve_ts = time.time()
        if not self.equity_curve or self.equity_curve[-1].time_str != day_lbl:
            self.equity_curve.append(
                EquityCurvePoint(time_str=day_lbl, equity=snap.total_equity, pnl_pct=snap.total_pnl_pct)
            )
            if len(self.equity_curve) > 160:
                self.equity_curve = self.equity_curve[-160:]
        else:
            self.equity_curve[-1] = EquityCurvePoint(
                time_str=day_lbl, equity=snap.total_equity, pnl_pct=snap.total_pnl_pct
            )
        for pos in self.positions.values():
            pos.today_bought_qty = 0
        if self.margin_debt > 0:
            daily_int = round(self.margin_debt * (self.margin_annual_rate_pct / 100.0) / 360.0, 2)
            if daily_int > 0:
                self.accrued_margin_interest = round(self.accrued_margin_interest + daily_int, 2)
                self._add_cash_flow(
                    "MARGIN",
                    "融资计息",
                    0.0,
                    daily_int,
                    f"融资负债 ¥{self.margin_debt:,.2f} 日息计提 ¥{daily_int:.2f}（年化 {self.margin_annual_rate_pct:.2f}%）",
                )
        short_mv = self._short_market_value(latest_prices)
        if short_mv > 0:
            daily_short_fee = round(short_mv * (self.short_annual_rate_pct / 100.0) / 360.0, 2)
            if daily_short_fee > 0:
                self.accrued_margin_interest = round(self.accrued_margin_interest + daily_short_fee, 2)
                self._add_cash_flow(
                    "SHORT",
                    "融券计息",
                    0.0,
                    daily_short_fee,
                    f"融券负债市值 ¥{short_mv:,.2f} 日融券费 ¥{daily_short_fee:.2f}（年化 {self.short_annual_rate_pct:.2f}%）",
                )
        self._add_cash_flow(
            "SYSTEM",
            f"切换第 {self.trading_day} 交易日",
            0.0,
            0.0,
            "T+1 交收完成：昨日买入持仓已全部解锁可卖",
        )

    def _short_market_value(self, latest_prices: dict[str, float]) -> float:
        smv = 0.0
        for sym, sp in self.short_positions.items():
            if sp.short_qty > 0:
                smv += latest_prices.get(sym, sp.avg_short_price) * sp.short_qty
        return round(smv, 2)

    def _short_proceeds_frozen(self) -> float:
        return round(sum(sp.frozen_proceeds for sp in self.short_positions.values() if sp.short_qty > 0), 2)

    def configure_margin(self, enabled: bool, max_leverage: float = 2.0, annual_rate_pct: float = 8.35) -> None:
        self.margin_enabled = bool(enabled)
        self.max_leverage = float(max(1.1, min(3.0, max_leverage)))
        self.margin_annual_rate_pct = float(max(2.0, min(18.0, annual_rate_pct)))

    def get_margin_status(self, latest_prices: dict[str, float]) -> MarginStatusResponse:
        mv = 0.0
        for sym, pos in self.positions.items():
            if pos.total_qty > 0:
                mv += latest_prices.get(sym, pos.avg_cost) * pos.total_qty
        mv = round(mv, 2)
        short_mv = self._short_market_value(latest_prices)
        short_frozen = self._short_proceeds_frozen()
        cash_bal = round(self.available_cash + self.frozen_cash, 2)
        # Authentic CSRC Maintenance Ratio: (Cash + Frozen Short Proceeds + Long MV) / (Margin Debt + Short MV + Accrued Interest)
        total_assets = round(cash_bal + short_frozen + mv, 2)
        total_liab = round(self.margin_debt + self.accrued_margin_interest + short_mv, 2)
        net_eq = round(total_assets - total_liab, 2)
        if total_liab > 0:
            maint_pct: Optional[float] = round((total_assets / total_liab) * 100.0, 2)
            risk_st = "LIQUIDATION_130" if maint_pct < 130.0 else ("WARNING_140" if maint_pct < 140.0 else "SAFE")
        else:
            maint_pct = None
            risk_st = "SAFE"
        max_debt = max(0.0, net_eq * (self.max_leverage - 1.0)) if self.margin_enabled else 0.0
        buying_power = round(max(0.0, max_debt - total_liab), 2)
        return MarginStatusResponse(
            margin_enabled=self.margin_enabled,
            max_leverage=self.max_leverage,
            annual_rate_pct=self.margin_annual_rate_pct,
            total_assets=total_assets,
            cash_balance=cash_bal,
            market_value=mv,
            margin_debt=round(self.margin_debt, 2),
            accrued_interest=round(self.accrued_margin_interest, 2),
            short_market_value=short_mv,
            short_proceeds_frozen=short_frozen,
            short_annual_rate_pct=self.short_annual_rate_pct,
            total_liability=total_liab,
            net_equity=net_eq,
            maintenance_ratio_pct=maint_pct,
            margin_buying_power=buying_power,
            risk_status=risk_st,  # type: ignore[arg-type]
        )

    def get_short_book(self, latest_prices: dict[str, float]) -> ShortBookResponse:
        items: list[ShortPositionItem] = []
        tot_mv = 0.0
        tot_froz = 0.0
        tot_unr = 0.0
        for sym, sp in self.short_positions.items():
            if sp.short_qty <= 0:
                continue
            lp = latest_prices.get(sym, sp.avg_short_price)
            smv = round(lp * sp.short_qty, 2)
            unr = round(sp.frozen_proceeds - smv, 2)
            unr_pct = round((unr / sp.frozen_proceeds) * 100.0, 2) if sp.frozen_proceeds > 0 else 0.0
            tot_mv += smv
            tot_froz += sp.frozen_proceeds
            tot_unr += unr
            items.append(
                ShortPositionItem(
                    symbol=sym,
                    name=sp.name,
                    short_qty=sp.short_qty,
                    avg_short_price=sp.avg_short_price,
                    last_price=round(lp, 2),
                    short_market_value=smv,
                    frozen_proceeds_rmb=round(sp.frozen_proceeds, 2),
                    unrealized_pnl=unr,
                    unrealized_pnl_pct=unr_pct,
                    realized_pnl=round(sp.realized_pnl, 2),
                )
            )
        return ShortBookResponse(
            margin_enabled=self.margin_enabled,
            short_annual_rate_pct=self.short_annual_rate_pct,
            total_short_market_value=round(tot_mv, 2),
            total_frozen_proceeds_rmb=round(tot_froz, 2),
            total_unrealized_short_pnl=round(tot_unr, 2),
            positions=items,
        )

    def record_short_sell(
        self,
        symbol: str,
        name: str,
        fill_qty: int,
        avg_fill_price: float,
        source: str = "HUMAN",
        time_str_override: Optional[str] = None,
        sim_date: str = "",
        sim_time: str = "",
    ) -> tuple[float, float, float, ShortPositionLedger]:
        """Settle executed 融券卖出 fill: lock net proceeds in frozen_proceeds (cannot be spent on other buys!)."""
        gross = round(fill_qty * avg_fill_price, 2)
        comm, stamp, trans = calc_fees(Side.SELL, gross, self.fee_config)
        fee = round(comm + stamp + trans, 2)
        net_proceeds = round(max(0.0, gross - fee), 2)
        self.total_fees_paid = round(self.total_fees_paid + fee, 2)

        sp = self.short_positions.get(symbol)
        if sp is None:
            sp = ShortPositionLedger(symbol, name)
            self.short_positions[symbol] = sp
        sp.name = name
        sp.short_qty += fill_qty
        sp.total_gross_proceeds = round(sp.total_gross_proceeds + gross, 2)
        sp.frozen_proceeds = round(sp.frozen_proceeds + net_proceeds, 2)

        ts = time.time()
        self.fills.insert(
            0,
            FillRecord(
                fill_id=f"SH{uuid.uuid4().hex[:9].upper()}",
                order_id=f"SHORT-{uuid.uuid4().hex[:8].upper()}",
                symbol=symbol,
                name=name,
                side=Side.SELL,
                price=round(avg_fill_price, 2),
                quantity=fill_qty,
                lots=fill_qty // 100,
                amount=gross,
                commission=comm,
                stamp_duty=stamp,
                transfer_fee=trans,
                total_fee=fee,
                timestamp=ts,
                time_str=time_str_override or now_cn_str(ts),
                sim_date=sim_date,
                sim_time=sim_time,
                role="TAKER",
                source=f"SHORT:{source}",
            ),
        )
        self._add_cash_flow(
            symbol,
            "融券卖出(资金冻结)",
            0.0,
            fee,
            f"融券卖出 {fill_qty}股 @ ¥{avg_fill_price:.2f} · 所得 ¥{net_proceeds:,.2f} 锁定至融券专用冻结金（税费 ¥{fee:.2f}）",
        )
        return gross, fee, net_proceeds, sp

    def record_buy_to_cover(
        self,
        symbol: str,
        name: str,
        fill_qty: int,
        avg_fill_price: float,
        source: str = "HUMAN",
        time_str_override: Optional[str] = None,
        sim_date: str = "",
        sim_time: str = "",
    ) -> tuple[float, float, float, float, ShortPositionLedger]:
        """Settle executed 买券还券 fill: release pro-rata frozen proceeds & credit/debit exact short PnL to available_cash."""
        sp = self.short_positions.get(symbol)
        if sp is None or sp.short_qty < fill_qty:
            raise ValueError(f"当前 {symbol} 融券负债股数不足以还券 {fill_qty} 股")

        gross_cover = round(fill_qty * avg_fill_price, 2)
        comm, stamp, trans = calc_fees(Side.BUY, gross_cover, self.fee_config)
        fee = round(comm + stamp + trans, 2)
        total_cover_cost = round(gross_cover + fee, 2)
        self.total_fees_paid = round(self.total_fees_paid + fee, 2)

        frac = fill_qty / sp.short_qty
        rel_frozen = round(sp.frozen_proceeds * frac, 2) if fill_qty < sp.short_qty else round(sp.frozen_proceeds, 2)
        rel_gross = round(sp.total_gross_proceeds * frac, 2) if fill_qty < sp.short_qty else round(sp.total_gross_proceeds, 2)
        pnl = round(rel_frozen - total_cover_cost, 2)

        sp.short_qty -= fill_qty
        sp.frozen_proceeds = round(max(0.0, sp.frozen_proceeds - rel_frozen), 2)
        sp.total_gross_proceeds = round(max(0.0, sp.total_gross_proceeds - rel_gross), 2)
        sp.realized_pnl = round(sp.realized_pnl + pnl, 2)

        self.available_cash = round(self.available_cash + pnl, 2)
        self.total_realized_pnl = round(self.total_realized_pnl + pnl, 2)
        if pnl >= 0:
            self.closed_wins += 1
            self.gross_profit = round(self.gross_profit + pnl, 2)
        else:
            self.closed_losses += 1
            self.gross_loss = round(self.gross_loss + abs(pnl), 2)

        ts = time.time()
        self.fills.insert(
            0,
            FillRecord(
                fill_id=f"CV{uuid.uuid4().hex[:9].upper()}",
                order_id=f"COVER-{uuid.uuid4().hex[:8].upper()}",
                symbol=symbol,
                name=name,
                side=Side.BUY,
                price=round(avg_fill_price, 2),
                quantity=fill_qty,
                lots=fill_qty // 100,
                amount=gross_cover,
                commission=comm,
                stamp_duty=stamp,
                transfer_fee=trans,
                total_fee=fee,
                timestamp=ts,
                time_str=time_str_override or now_cn_str(ts),
                sim_date=sim_date,
                sim_time=sim_time,
                role="TAKER",
                source=f"COVER:{source}",
            ),
        )
        self._add_cash_flow(
            symbol,
            "买券还券(平空结算)",
            pnl,
            fee,
            f"买券还券 {fill_qty}股 @ ¥{avg_fill_price:.2f} · 释放冻结金 ¥{rel_frozen:,.2f}，实现空头净盈亏 ¥{pnl:+,.2f}",
        )
        return gross_cover, fee, -rel_frozen, pnl, sp

    def repay_margin_debt(self, amount: float, latest_prices: dict[str, float]) -> MarginStatusResponse:
        total_liab = round(self.margin_debt + self.accrued_margin_interest, 2)
        if total_liab <= 0:
            raise ValueError("当前无两融负债可偿还")
        pay = round(min(float(amount), total_liab), 2)
        if self.available_cash + 1e-6 < pay:
            raise ValueError(f"可用资金不足：需偿还 ¥{pay:,.2f}，当前可用 ¥{self.available_cash:,.2f}")
        self.available_cash = round(self.available_cash - pay, 2)
        int_paid = round(min(pay, self.accrued_margin_interest), 2)
        self.accrued_margin_interest = round(max(0.0, self.accrued_margin_interest - int_paid), 2)
        prin_paid = round(pay - int_paid, 2)
        self.margin_debt = round(max(0.0, self.margin_debt - prin_paid), 2)
        self._add_cash_flow(
            "MARGIN",
            "偿还融资负债",
            -pay,
            int_paid,
            f"还款 ¥{pay:,.2f}（还本 ¥{prin_paid:,.2f} + 还息 ¥{int_paid:,.2f}，剩余负债 ¥{self.margin_debt + self.accrued_margin_interest:,.2f}）",
        )
        return self.get_margin_status(latest_prices)

    def apply_corporate_action(
        self,
        symbol: str,
        cash_per_10: float,
        bonus_per_10: float,
        holding_period: str = "1M_TO_1Y",
    ) -> CorporateActionResponse:
        """Simulate authentic A-share Ex-Dividend / Ex-Rights (除权除息 + 股息红利税分档 20%/10%/0%)."""
        pos = self.positions.get(symbol)
        if pos is None or pos.total_qty <= 0:
            raise ValueError(f"当前未持有 {symbol}，无法执行除权除息分红派发")
        before_qty = pos.total_qty
        before_cost = pos.avg_cost
        tax_rate = {"UNDER_1M": 0.20, "1M_TO_1Y": 0.10, "OVER_1Y": 0.0}.get(holding_period, 0.10)
        gross_div = round((before_qty / 10.0) * max(0.0, cash_per_10), 2)
        div_tax = round(gross_div * tax_rate, 2)
        net_div = round(gross_div - div_tax, 2)
        bonus_shares = int(round((before_qty / 10.0) * max(0.0, bonus_per_10)))

        if net_div > 0:
            self.available_cash = round(self.available_cash + net_div, 2)
            pos.total_cost = round(max(0.0, pos.total_cost - net_div), 2)
        if bonus_shares > 0:
            pos.total_qty += bonus_shares
        after_cost = pos.avg_cost
        note = (
            f"除权除息执行：每10股派¥{cash_per_10:.2f}送转{bonus_per_10:.1f}股 · "
            f"税后到账 ¥{net_div:,.2f}（红利税 {tax_rate*100:.0f}% = ¥{div_tax:,.2f}），新增 {bonus_shares} 股"
        )
        self._add_cash_flow(symbol, "分红送转(除权除息)", net_div, div_tax, note)
        return CorporateActionResponse(
            symbol=symbol,
            name=pos.name,
            held_shares_before=before_qty,
            held_shares_after=pos.total_qty,
            gross_dividend_rmb=gross_div,
            dividend_tax_rmb=div_tax,
            net_dividend_rmb=net_div,
            bonus_shares_added=bonus_shares,
            avg_cost_before=before_cost,
            avg_cost_after=after_cost,
            note=note,
        )

    def snapshot(self, latest_prices: dict[str, float]) -> AccountSnapshot:
        pos_items: list[PositionItem] = []
        market_value = 0.0
        for sym, pos in self.positions.items():
            if pos.total_qty <= 0:
                continue
            lp = latest_prices.get(sym, pos.avg_cost)
            mv = round(lp * pos.total_qty, 2)
            market_value = round(market_value + mv, 2)
            unreal = round(mv - pos.total_cost, 2)
            unreal_pct = round((unreal / pos.total_cost) * 100.0, 2) if pos.total_cost > 0 else 0.0
            pos_items.append(
                PositionItem(
                    symbol=sym,
                    name=pos.name,
                    total_qty=pos.total_qty,
                    available_qty=pos.available_qty(self.t_plus_1_enabled),
                    today_bought_qty=pos.today_bought_qty,
                    frozen_sell_qty=pos.frozen_sell_qty,
                    avg_cost=pos.avg_cost,
                    last_price=round(lp, 2),
                    market_value=mv,
                    unrealized_pnl=unreal,
                    unrealized_pnl_pct=unreal_pct,
                    realized_pnl=pos.realized_pnl,
                )
            )

        short_mv = self._short_market_value(latest_prices)
        short_frozen = self._short_proceeds_frozen()
        total_liability = round(self.margin_debt + self.accrued_margin_interest + short_mv, 2)
        total_equity = round(self.available_cash + self.frozen_cash + short_frozen + market_value - total_liability, 2)
        total_pnl = round(total_equity - self.initial_cash, 2)
        total_pnl_pct = round((total_pnl / self.initial_cash) * 100.0, 2) if self.initial_cash > 0 else 0.0
        day_pnl = round(total_equity - self.prev_day_equity, 2)
        day_pnl_pct = round((day_pnl / self.prev_day_equity) * 100.0, 2) if self.prev_day_equity > 0 else 0.0

        # Track Peak Equity, Max Drawdown & Live Equity Curve
        if total_equity > self.peak_equity:
            self.peak_equity = total_equity
        if self.peak_equity > 0:
            dd = ((self.peak_equity - total_equity) / self.peak_equity) * 100.0
            if dd > self.max_drawdown_pct:
                self.max_drawdown_pct = round(dd, 2)

        now_ts = time.time()
        last_pt = self.equity_curve[-1] if self.equity_curve else None
        if last_pt is None or (abs(total_equity - last_pt.equity) >= 1.0 and (now_ts - self._last_curve_ts) >= 3.0) or (now_ts - self._last_curve_ts) >= 20.0:
            self._last_curve_ts = now_ts
            self.equity_curve.append(EquityCurvePoint(time_str=now_cn_str(now_ts), equity=total_equity, pnl_pct=total_pnl_pct))
            if len(self.equity_curve) > 160:
                self.equity_curve = self.equity_curve[-160:]

        closed_total = self.closed_wins + self.closed_losses
        win_rate = round((self.closed_wins / closed_total) * 100.0, 1) if closed_total > 0 else 0.0
        pf = round(self.gross_profit / self.gross_loss, 2) if self.gross_loss > 0 else (round(self.gross_profit / 100.0, 2) if self.gross_profit > 0 else 0.0)
        ms_bp = self.get_margin_status(latest_prices).margin_buying_power if self.margin_enabled else 0.0

        return AccountSnapshot(
            initial_cash=self.initial_cash,
            available_cash=round(self.available_cash, 2),
            frozen_cash=round(self.frozen_cash, 2),
            market_value=market_value,
            total_equity=total_equity,
            total_pnl=total_pnl,
            total_pnl_pct=total_pnl_pct,
            day_pnl=day_pnl,
            day_pnl_pct=day_pnl_pct,
            realized_pnl=round(self.total_realized_pnl, 2),
            win_rate_pct=win_rate,
            closed_trades=closed_total,
            max_drawdown_pct=round(self.max_drawdown_pct, 2),
            profit_factor=pf,
            total_fees_paid=round(self.total_fees_paid, 2),
            total_slippage_cost=round(self.total_slippage_cost, 2),
            trade_count=len(self.fills),
            trading_day=self.trading_day,
            t_plus_1_enabled=self.t_plus_1_enabled,
            margin_enabled=self.margin_enabled,
            max_leverage=self.max_leverage,
            margin_buying_power=round(ms_bp, 2),
            margin_debt=round(self.margin_debt, 2),
            fee_config=self.fee_config,
            positions=pos_items,
            equity_curve=self.equity_curve[-80:],
        )

    def get_orders(self, active_only: bool = False, symbol: Optional[str] = None) -> list[OrderRecord]:
        out: list[OrderRecord] = []
        for oid in self.order_sequence:
            o = self.orders.get(oid)
            if o is None:
                continue
            if symbol and o.symbol != symbol:
                continue
            if active_only and o.status not in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED, OrderStatus.NEW):
                continue
            out.append(o)
        return out

    # ==================== LOCAL JSON PERSISTENCE ====================

    def to_dict(self) -> dict[str, object]:
        """Serialize complete account state for cross-restart persistence."""
        pos_dump: dict[str, dict[str, object]] = {}
        for sym, pos in self.positions.items():
            if pos.total_qty <= 0 and abs(pos.realized_pnl) < 1e-6:
                continue
            pos_dump[sym] = {
                "symbol": pos.symbol,
                "name": pos.name,
                "total_qty": pos.total_qty,
                "today_bought_qty": pos.today_bought_qty,
                "frozen_sell_qty": pos.frozen_sell_qty,
                "total_cost": round(pos.total_cost, 2),
                "realized_pnl": round(pos.realized_pnl, 2),
            }
        return {
            "version": 1,
            "saved_at": time.time(),
            "initial_cash": self.initial_cash,
            "available_cash": round(self.available_cash, 2),
            "frozen_cash": round(self.frozen_cash, 2),
            "margin_enabled": self.margin_enabled,
            "max_leverage": self.max_leverage,
            "margin_annual_rate_pct": self.margin_annual_rate_pct,
            "short_annual_rate_pct": self.short_annual_rate_pct,
            "margin_debt": round(self.margin_debt, 2),
            "accrued_margin_interest": round(self.accrued_margin_interest, 2),
            "short_positions": {
                sym: {
                    "symbol": sp.symbol,
                    "name": sp.name,
                    "short_qty": sp.short_qty,
                    "total_gross_proceeds": round(sp.total_gross_proceeds, 2),
                    "frozen_proceeds": round(sp.frozen_proceeds, 2),
                    "realized_pnl": round(sp.realized_pnl, 2),
                }
                for sym, sp in self.short_positions.items()
                if sp.short_qty > 0 or abs(sp.realized_pnl) > 1e-6
            },
            "prev_day_equity": round(self.prev_day_equity, 2),
            "total_fees_paid": round(self.total_fees_paid, 2),
            "total_slippage_cost": round(self.total_slippage_cost, 2),
            "total_realized_pnl": round(self.total_realized_pnl, 2),
            "closed_wins": self.closed_wins,
            "closed_losses": self.closed_losses,
            "gross_profit": round(self.gross_profit, 2),
            "gross_loss": round(self.gross_loss, 2),
            "peak_equity": round(self.peak_equity, 2),
            "max_drawdown_pct": round(self.max_drawdown_pct, 2),
            "trading_day": self.trading_day,
            "t_plus_1_enabled": self.t_plus_1_enabled,
            "fee_config": self.fee_config.model_dump(),
            "positions": pos_dump,
            "order_sequence": self.order_sequence[:300],
            "orders": {
                oid: self.orders[oid].model_dump()
                for oid in self.order_sequence[:300]
                if oid in self.orders
            },
            "fills": [f.model_dump() for f in self.fills[:500]],
            "cash_flows": [c.model_dump() for c in self.cash_flows[:300]],
            "equity_curve": [p.model_dump() for p in self.equity_curve[-160:]],
            "model_logs": [m.model_dump() for m in self.model_logs[:150]],
        }

    def load_from_dict(self, data: dict[str, object]) -> None:
        """Restore persisted account state and cleanly refund any orphaned pre-restart open orders."""
        self.initial_cash = float(data.get("initial_cash", 1_000_000.0))  # type: ignore[arg-type]
        self.available_cash = float(data.get("available_cash", self.initial_cash))  # type: ignore[arg-type]
        self.frozen_cash = float(data.get("frozen_cash", 0.0))  # type: ignore[arg-type]
        self.margin_enabled = bool(data.get("margin_enabled", False))
        self.max_leverage = float(data.get("max_leverage", 2.0))  # type: ignore[arg-type]
        self.margin_annual_rate_pct = float(data.get("margin_annual_rate_pct", 8.35))  # type: ignore[arg-type]
        self.short_annual_rate_pct = float(data.get("short_annual_rate_pct", 10.35))  # type: ignore[arg-type]
        self.margin_debt = float(data.get("margin_debt", 0.0))  # type: ignore[arg-type]
        self.accrued_margin_interest = float(data.get("accrued_margin_interest", 0.0))  # type: ignore[arg-type]
        self.short_positions = {}
        raw_sp = data.get("short_positions")
        if isinstance(raw_sp, dict):
            for sym, spd in raw_sp.items():
                if not isinstance(spd, dict):
                    continue
                sp = ShortPositionLedger(str(spd.get("symbol", sym)), str(spd.get("name", sym)))
                sp.short_qty = int(spd.get("short_qty", 0))
                sp.total_gross_proceeds = float(spd.get("total_gross_proceeds", 0.0))
                sp.frozen_proceeds = float(spd.get("frozen_proceeds", 0.0))
                sp.realized_pnl = float(spd.get("realized_pnl", 0.0))
                self.short_positions[sym] = sp
        self.prev_day_equity = float(data.get("prev_day_equity", self.initial_cash))  # type: ignore[arg-type]
        self.total_fees_paid = float(data.get("total_fees_paid", 0.0))  # type: ignore[arg-type]
        self.total_slippage_cost = float(data.get("total_slippage_cost", 0.0))  # type: ignore[arg-type]
        self.total_realized_pnl = float(data.get("total_realized_pnl", 0.0))  # type: ignore[arg-type]
        self.closed_wins = int(data.get("closed_wins", 0))  # type: ignore[arg-type]
        self.closed_losses = int(data.get("closed_losses", 0))  # type: ignore[arg-type]
        self.gross_profit = float(data.get("gross_profit", 0.0))  # type: ignore[arg-type]
        self.gross_loss = float(data.get("gross_loss", 0.0))  # type: ignore[arg-type]
        self.peak_equity = float(data.get("peak_equity", self.initial_cash))  # type: ignore[arg-type]
        self.max_drawdown_pct = float(data.get("max_drawdown_pct", 0.0))  # type: ignore[arg-type]
        self.trading_day = int(data.get("trading_day", 1))  # type: ignore[arg-type]
        self.t_plus_1_enabled = bool(data.get("t_plus_1_enabled", True))
        if isinstance(data.get("fee_config"), dict):
            self.fee_config = FeeConfig.model_validate(data["fee_config"])

        self.positions = {}
        raw_pos = data.get("positions")
        if isinstance(raw_pos, dict):
            for sym, p in raw_pos.items():
                if not isinstance(p, dict):
                    continue
                led = PositionLedger(str(p.get("symbol", sym)), str(p.get("name", sym)))
                led.total_qty = int(p.get("total_qty", 0))
                led.today_bought_qty = int(p.get("today_bought_qty", 0))
                led.frozen_sell_qty = int(p.get("frozen_sell_qty", 0))
                led.total_cost = float(p.get("total_cost", 0.0))
                led.realized_pnl = float(p.get("realized_pnl", 0.0))
                self.positions[sym] = led

        self.orders = {}
        raw_orders = data.get("orders")
        if isinstance(raw_orders, dict):
            for oid, od in raw_orders.items():
                if isinstance(od, dict):
                    self.orders[oid] = OrderRecord.model_validate(od)
        raw_seq = data.get("order_sequence")
        self.order_sequence = [str(x) for x in raw_seq if str(x) in self.orders] if isinstance(raw_seq, list) else list(self.orders.keys())

        raw_fills = data.get("fills")
        self.fills = [FillRecord.model_validate(f) for f in raw_fills if isinstance(f, dict)] if isinstance(raw_fills, list) else []

        raw_cf = data.get("cash_flows")
        self.cash_flows = [CashFlowItem.model_validate(c) for c in raw_cf if isinstance(c, dict)] if isinstance(raw_cf, list) else []

        raw_ec = data.get("equity_curve")
        self.equity_curve = [EquityCurvePoint.model_validate(p) for p in raw_ec if isinstance(p, dict)] if isinstance(raw_ec, list) else []
        if not self.equity_curve:
            self.equity_curve = [EquityCurvePoint(time_str=now_cn_str(), equity=round(self.initial_cash, 2), pnl_pct=0.0)]

        raw_ml = data.get("model_logs")
        self.model_logs = [ModelLogItem.model_validate(m) for m in raw_ml if isinstance(m, dict)] if isinstance(raw_ml, list) else []

        # Safely release any orphaned open orders from prior process lifetime so frozen cash/shares never leak
        for oid in self.order_sequence:
            o = self.orders.get(oid)
            if o and o.status in (OrderStatus.NEW, OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED):
                self.release_unfilled(o, OrderStatus.CANCELLED, "服务重启前未成交挂单已自动撤单并解冻")
        # Guarantee zero lingering frozen funds/shares after orphan cleanup
        if self.frozen_cash > 0:
            self.available_cash = round(self.available_cash + self.frozen_cash, 2)
            self.frozen_cash = 0.0
        for pos in self.positions.values():
            pos.frozen_sell_qty = 0

    def save_to_file(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def load_from_file(self, path: Path) -> bool:
        if not path.exists():
            return False
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.load_from_dict(raw)
                return True
        except Exception:
            return False
        return False
