"""Per-role CNY cash journal and flow-adjusted performance, shared by HTTP and Pyodide."""
from __future__ import annotations

from collections import deque

from . import rules as R


class Statement:
    def __init__(self, eng, initial: float):
        self.eng = eng
        self.entries = deque(maxlen=10000)
        self.points = deque(maxlen=3000)
        self.sequence = 0
        self.net_subscriptions = 0.0
        self.by_symbol: dict[str, dict] = {}
        self.basis = initial
        self.day_start = initial
        self.next_sample = 0.0
        self.peak = initial
        self.max_drawdown = 0.0
        self.migrated = False

    def open(self, capital):
        # An account can start with loans. Only its own capital belongs in P&L.
        self.basis = self.peak = self.day_start = capital
        self.points.append(self._point(capital))

    def profit(self, equity):
        return equity - self.net_subscriptions - self.basis

    def post(self, kind, delta, balance, symbol="", qty=0, fee=0.0, realized=0.0, flow=False):
        if flow:
            self.net_subscriptions += delta
        self.sequence += 1
        self.entries.append({"id": self.sequence, "date": self.eng.date, "time": R.clock_str(self.eng.t),
                             "kind": kind, "symbol": symbol, "qty": qty, "fee": round(fee, 2),
                             "net": round(delta, 2), "balance": round(balance, 2),
                             "realized": round(realized, 2), "oid": None})
        if symbol and qty:
            row = self.by_symbol.setdefault(symbol, {"bought": 0, "sold": 0, "fees": 0.0, "realized": 0.0})
            row["bought" if qty > 0 else "sold"] += abs(qty)
            row["fees"] += fee
            row["realized"] += realized

    def sample(self, prof, close=False):
        if not close and self.eng.t < self.next_sample:
            return
        equity = prof.equity()
        adjusted = equity - self.net_subscriptions
        self.peak = max(self.peak, adjusted)
        self.max_drawdown = max(self.max_drawdown, (self.peak - adjusted) / max(1, self.peak))
        self.points.append(self._point(equity))
        self.next_sample = (int(self.eng.t // 300) + 1) * 300
        if close:
            self.next_sample = 0

    def _point(self, equity):
        return {"date": self.eng.date, "time": R.clock_str(self.eng.t), "equity": round(equity, 2),
                "pnl": round(self.profit(equity), 2)}

    def report(self, prof, section="all"):
        if section not in ("all", "ledger", "performance"):
            raise ValueError("未知的账户查询类型")
        result = {"role": prof.role_id, "owner": prof.owner, "date": self.eng.date, "opened": prof.opened_date,
                  "truncated": self.sequence > len(self.entries), "migrated": self.migrated}
        if section != "performance":
            result["entries"] = list(reversed(self.entries))
        if section == "ledger":
            return result
        eq = prof.equity()
        adjusted = eq - self.net_subscriptions
        pnl = adjusted - self.basis
        peak = max(self.peak, adjusted)
        points = list(self.points)
        now = self._point(eq)
        if not points or points[-1] != now:
            points.append(now)
        symbols = []
        for sym in sorted(set(self.by_symbol) | set(prof.account.holdings)):
            agg = self.by_symbol.get(sym, {})
            h = prof.account.holdings.get(sym)
            m = self.eng.markets.get(sym)
            if not agg and (not h or not h.total):
                continue
            floating = h.total * m.last_or_prev() / 100 * m.fx_rate - h.cost if m and h else 0.0
            realized = agg.get("realized", 0.0)
            symbols.append({"symbol": sym, "name": m.spec.name if m else sym,
                            "bought": agg.get("bought", 0), "sold": agg.get("sold", 0),
                            "held": h.total if h else 0, "fees": round(agg.get("fees", 0), 2),
                            "floating": round(floating, 2), "realized": round(realized, 2),
                            "pnl": round(realized + floating, 2)})
        return {**result, "basis": round(self.basis, 2),
                "equity": round(eq, 2), "pnl": round(pnl, 2), "return_pct": round(100 * pnl / max(1, self.basis), 3),
                "net_flow": round(self.net_subscriptions, 2), "fees": round(prof.account.fees_paid, 2),
                "drawdown_pct": round(100 * max(self.max_drawdown, (peak - adjusted) / max(1, peak)), 3),
                "realized": round(prof.account.realized_pnl, 2), "symbols": symbols, "points": points}
