"""Finite-capital accounts with T+1 settlement.

Every participant — the local user and every simulated counterparty — holds
an `Account`: limited cash, and per-symbol holdings split into
`old` (bought before today, sellable) and `new` (bought today, locked until the
next trading day).  Nobody can sell shares it does not hold or buy beyond its
cash; that is what keeps counterparties from being "invincible".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .statement import Statement


@dataclass
class Holding:
    old: int = 0          # 可卖（昨日及以前买入）
    new: int = 0          # 今日买入（T+1 锁定）
    frozen: int = 0       # 已被卖出委托冻结的可卖股
    cost: float = 0.0     # 持仓总成本（含费用）
    bought_today: int = 0
    sold_today: int = 0
    net_cash_today: float = 0.0

    @property
    def total(self) -> int:
        return self.old + self.new

    @property
    def sellable(self) -> int:
        return self.old - self.frozen

    def avg_cost(self) -> float:
        return self.cost / self.total if self.total > 0 else 0.0


@dataclass
class Account:
    aid: str
    cls: str                       # R / Q / I / H / U
    cash: float
    frozen_cash: float = 0.0
    holdings: dict[str, Holding] = field(default_factory=dict)
    realized_pnl: float = 0.0
    fees_paid: float = 0.0
    statement: Optional[Statement] = field(default=None, repr=False, compare=False)

    def post_cash(self, delta: float, kind: str, symbol: str = "", qty: int = 0,
                  fee: float = 0.0, realized: float = 0.0, flow: bool = False) -> None:
        self.cash += delta
        if self.statement is not None:
            self.statement.post(kind, delta, self.cash, symbol, qty, fee, realized, flow)

    def h(self, sym: str) -> Holding:
        x = self.holdings.get(sym)
        if x is None:
            x = Holding()
            self.holdings[sym] = x
        return x

    @property
    def free_cash(self) -> float:
        return self.cash - self.frozen_cash

    # -- order reservation ----------------------------------------------------
    def reserve_buy(self, amount: float) -> bool:
        if amount > self.free_cash + 1e-6:
            return False
        self.frozen_cash += amount
        return True

    def release_buy(self, amount: float) -> None:
        self.frozen_cash = max(0.0, self.frozen_cash - amount)

    def reserve_sell(self, sym: str, qty: int) -> bool:
        h = self.h(sym)
        if qty > h.sellable:
            return False
        h.frozen += qty
        return True

    def release_sell(self, sym: str, qty: int) -> None:
        h = self.h(sym)
        h.frozen = max(0, h.frozen - qty)

    # -- settlement ---------------------------------------------------------------
    def settle_buy(self, sym: str, qty: int, price: float, fee: float, reserved: float) -> None:
        amount = qty * price
        self.release_buy(reserved)
        self.post_cash(-amount - fee, "买入", sym, qty, fee)
        self.fees_paid += fee
        h = self.h(sym)
        # US equities settle T+0 (immediately sellable); A-shares follow strict T+1
        if sym.lower().startswith("us") and len(sym) >= 3 and sym[2:].isalpha():
            h.old += qty
        else:
            h.new += qty
        h.cost += amount + fee
        h.bought_today += qty
        h.net_cash_today -= amount + fee

    def settle_sell(self, sym: str, qty: int, price: float, fee: float) -> float:
        h = self.h(sym)
        amount = qty * price
        avg = h.avg_cost()
        h.frozen = max(0, h.frozen - qty)
        h.old -= qty
        h.cost -= avg * qty
        h.sold_today += qty
        h.net_cash_today += amount - fee
        self.fees_paid += fee
        pnl = amount - fee - avg * qty
        self.post_cash(amount - fee, "卖出", sym, -qty, fee, pnl)
        self.realized_pnl += pnl
        if h.total <= 0:
            h.cost = 0.0
        return pnl

    def roll_day(self) -> None:
        """T+1: today's purchases become sellable at the next trading day."""
        self.frozen_cash = 0.0
        for h in self.holdings.values():
            h.old += h.new
            h.new = 0
            h.frozen = 0
            h.bought_today = 0
            h.sold_today = 0
            h.net_cash_today = 0.0

    def equity(self, prices: dict[str, float]) -> float:
        v = self.cash
        for s, h in self.holdings.items():
            v += h.total * prices.get(s, 0.0)
        return v
