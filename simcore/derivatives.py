"""Multi-asset market instruments: Index Futures, Synthetic ETFs (IOPV/PCF), BS Options,
Margin/Short Selling, Repo/Bonds/Convertibles, Block Trades, and Securities Lending.

100% pure Python stdlib so it runs identically in FastAPI and in-browser Pyodide WASM.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .book import BUY, SELL

if TYPE_CHECKING:
    from .engine import SimEngine


# ---------------------------------------------------------------------------
# Pure-Python Black-Scholes (for protective puts / covered calls / call leverage)
# ---------------------------------------------------------------------------

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_option(spot: float, strike: float, t_years: float, sigma: float,
              kind: str = "PUT", r: float = 0.02) -> tuple[float, float]:
    """Return (price, delta) of a European CALL or PUT option."""
    if spot <= 0 or strike <= 0:
        return 0.0, 0.0
    if t_years <= 1e-6 or sigma <= 1e-6:
        if kind == "CALL":
            return max(0.0, spot - strike), (1.0 if spot > strike else 0.0)
        return max(0.0, strike - spot), (-1.0 if spot < strike else 0.0)
    sqt = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (r + 0.5 * sigma * sigma) * t_years) / (sigma * sqt)
    d2 = d1 - sigma * sqt
    disc = math.exp(-r * t_years)
    if kind == "CALL":
        px = spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2)
        delta = _norm_cdf(d1)
    else:
        px = strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
    return max(0.001, px), delta


# ---------------------------------------------------------------------------
# Contract specs & ETF baskets
# ---------------------------------------------------------------------------

# 中金所股指期货：IF 沪深300、IH 上证50 合约乘数 300 元/点，IC 中证500、IM 中证1000 为 200 元/点；
# 每日涨跌停板 ±10%（上一交易日结算价），T+0。保证金为期货公司常见收取水平（示例，交易所最低标准以中金所通知为准）。
FUTURE_SPECS = {
    "IF": {"name": "沪深300股指期货", "index": "sh000300", "mult": 300.0, "margin": 0.12, "currency": "CNY", "fx": 1.0},
    "IH": {"name": "上证50股指期货", "index": "sh000016", "mult": 300.0, "margin": 0.12, "currency": "CNY", "fx": 1.0},
    "IC": {"name": "中证500股指期货", "index": "sh000905", "mult": 200.0, "margin": 0.14, "currency": "CNY", "fx": 1.0},
    "IM": {"name": "中证1000股指期货", "index": "sh000852", "mult": 200.0, "margin": 0.15, "currency": "CNY", "fx": 1.0},
    "ES": {"name": "标普500迷你期货", "index": "usSPX",    "mult": 50.0,  "margin": 0.10, "currency": "USD", "fx": R.USD_CNY_FX},
}
FUTURE_LIMIT_PCT = 0.10

ETF_BASKETS = {
    "ETF_HS300": {
        "name": "沪深300ETF (模拟宽基)",
        "benchmark": "sh000300",
        "te_yellow": 0.20, "te_red": 0.35, "ann_te_red": 2.0,
        "weights": {
            "sh600519": 0.16, "sh600036": 0.12, "sh601398": 0.10, "sz000001": 0.08,
            "sz000858": 0.09, "sz002594": 0.10, "sz002475": 0.08, "sz300750": 0.12,
            "sz300059": 0.08, "sh688981": 0.07,
        },
    },
    "ETF_TECH": {
        "name": "硬科技AI芯片ETF",
        "benchmark": "sh000688",
        "te_yellow": 0.25, "te_red": 0.45, "ann_te_red": 2.5,
        "weights": {
            "sh688981": 0.22, "sh688256": 0.18, "sh688027": 0.10, "sz002230": 0.15,
            "sh600588": 0.10, "sz002475": 0.12, "sh601127": 0.08, "bj920799": 0.05,
        },
    },
    "ETF_US": {
        "name": "纳指跨境科技ETF",
        "benchmark": "usNDX",
        "te_yellow": 0.25, "te_red": 0.45, "ann_te_red": 2.5,
        "weights": {
            "usNVDA": 0.28, "usAAPL": 0.22, "usMSFT": 0.22, "usTSLA": 0.13, "usQQQ": 0.15,
        },
    },
}


@dataclass
class FuturePos:
    code: str
    qty: int = 0          # >0 long, <0 short
    avg_price: float = 0.0
    margin_locked: float = 0.0


@dataclass
class OptionPos:
    oid: int
    underlying: str       # index or stock symbol
    kind: str             # CALL / PUT
    strike: float
    qty: int              # >0 long (buy insurance/call), <0 short (covered call)
    entry_px: float
    expiry_day: int
    mult: float = 100.0
    margin_locked: float = 0.0


@dataclass
class ShortPos:
    symbol: str
    qty: int = 0
    avg_price: float = 0.0   # native price
    proceeds_cny: float = 0.0
    margin_locked: float = 0.0


class DerivativesDesk:
    """Manages all non-spot instruments for the user account (amplification & volatility reduction)."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self._opt_seq = 0
        self.futures: dict[str, FuturePos] = {}
        self.options: dict[int, OptionPos] = {}
        self.shorts: dict[str, ShortPos] = {}
        self.margin_loan: float = 0.0          # 融资余额 (CNY)
        self.repo_balance: float = 0.0         # 国债逆回购 (CNY, 日息 2.4% 年化)
        self.bond_balance: float = 0.0         # 债券底仓 (CNY, 年化 3.8%, 低波)
        self.cb_balance: float = 0.0           # 可转债仓位 (CNY, 债底+股性)
        self.cb_entry_idx: float = 1.0
        self.lent_shares: dict[str, int] = {}  # 转融通出借股数
        self.interest_paid: float = 0.0
        self.yield_earned: float = 0.0
        self.pcf_cash_sub: bool = True         # ETF PCF 现金替代开关
        self.active_etf: str = "ETF_HS300"
        self.etf_dev_history: list[float] = []  # daily tracking deviations (%)
        self.etf_warn_count: int = 0
        self.etf_nav_prev: float = 1.0
        self.etf_bench_prev: float = 1.0
        self.log: list[dict[str, Any]] = []

    # ------------------------------------------------------------ helpers
    def _index_price(self, idx_sym: str) -> float:
        for i in self.eng.index_state:
            if i["symbol"] == idx_sym:
                return float(i["last"])
        return 3500.0

    def future_price(self, code: str) -> float:
        spec = FUTURE_SPECS[code]
        spot = self._index_price(spec["index"])
        return round(spot * (1.0 + self.basis_pct.get(code, 0.0)), 2)

    def _log(self, kind: str, detail: str) -> None:
        self.log.append({"date": self.eng.date, "time": R.clock_str(self.eng.t), "kind": kind, "detail": detail})
        if len(self.log) > 120:
            del self.log[0]

    # ------------------------------------------------------------ step / EOD
    @property
    def basis_pct(self) -> dict[str, float]:
        """Futures basis is a market quantity shared by every account (stepped once by the engine)."""
        return self.eng.fut_basis

    def step(self, dt: float) -> None:
        pass


    def end_of_day(self) -> dict[str, Any]:
        """Settle daily carry: repo/bond/CB/lending yields, margin/short interest, option expiry, ETF tracking."""
        u = self.eng.user
        # 1) Repo / Bond / Lending daily yields (250 trading days/yr)
        repo_y = self.repo_balance * (0.024 / 250.0)
        bond_y = self.bond_balance * (0.038 / 250.0)
        lend_val = sum(
            q * (self.eng.markets[s].last_or_prev() / 100.0 * self.eng.markets[s].fx_rate)
            for s, q in self.lent_shares.items() if s in self.eng.markets
        )
        lend_y = lend_val * (0.028 / 250.0)
        tot_yield = repo_y + bond_y + lend_y
        if tot_yield > 0:
            u.post_cash(tot_yield, "固收收益")
            self.yield_earned += tot_yield

        # 2) Convertible bond mark-to-market (convex: floor at 0.94, upside 0.65 * market move)
        if self.cb_balance > 0:
            idx_ret = math.exp(self.eng.M) - 1.0
            cb_ret = max(-0.015, idx_ret * 0.65) + 0.015 / 250.0
            self.cb_balance = max(0.0, self.cb_balance * (1.0 + cb_ret))

        # 3) Margin loan & short borrow interest
        margin_int = self.margin_loan * (0.068 / 250.0)
        short_int = 0.0
        for s, sp in self.shorts.items():
            m = self.eng.markets.get(s)
            if m and sp.qty > 0:
                val = sp.qty * (m.last_or_prev() / 100.0) * m.fx_rate
                rate = 0.015 if m.is_us else 0.045
                short_int += val * (rate / 250.0)
        tot_int = margin_int + short_int
        if tot_int > 0:
            u.post_cash(-tot_int, "两融利息")
            self.interest_paid += tot_int

        # 4) Expire matured options
        for oid, op in list(self.options.items()):
            if self.eng.day_index >= op.expiry_day:
                spot = self._underlying_spot(op.underlying)
                intrinsic = max(0.0, spot - op.strike) if op.kind == "CALL" else max(0.0, op.strike - spot)
                fx = R.USD_CNY_FX if R.is_us_symbol(op.underlying) else 1.0
                payoff = intrinsic * op.qty * op.mult * fx
                u.release_buy(op.margin_locked)
                u.post_cash(payoff, "期权到期结算", op.underlying)
                self._log("期权到期结算", f"{op.underlying} {op.kind} K={op.strike:.2f} 结算 {payoff:+.2f}元")
                del self.options[oid]

        # 5) Check ETF daily tracking deviation
        etf_snap = self.etf_metrics()
        if etf_snap:
            dev = etf_snap["daily_dev_pct"]
            self.etf_dev_history.append(dev)
            if len(self.etf_dev_history) > 60:
                del self.etf_dev_history[0]
            if etf_snap["alarm_level"] >= 2:
                self.etf_warn_count += 1
        return {"yield": round(tot_yield, 2), "interest": round(tot_int, 2)}

    # ------------------------------------------------------------ Futures
    def trade_future(self, code: str, side: str, qty: int) -> dict[str, Any]:
        code = code.upper()
        if code not in FUTURE_SPECS:
            return {"ok": False, "err": f"未知期货合约: {code}"}
        if qty <= 0:
            return {"ok": False, "err": "合约手数必须大于0"}
        spec = FUTURE_SPECS[code]
        px = self.future_price(code)
        sd = 1 if side.upper() in ("BUY", "LONG", "买入", "做多") else -1
        pos = self.futures.setdefault(code, FuturePos(code))
        u = self.eng.user
        delta = sd * qty
        contract_notional = px * spec["mult"] * spec["fx"]
        req_margin_per = contract_notional * spec["margin"]

        # Closing/reducing existing opposite position vs opening/adding
        closing = 0
        if pos.qty != 0 and (pos.qty > 0) != (delta > 0):
            closing = min(abs(pos.qty), abs(delta))
            pnl = (px - pos.avg_price) * (1 if pos.qty > 0 else -1) * closing * spec["mult"] * spec["fx"]
            rel_margin = pos.margin_locked * (closing / abs(pos.qty))
            pos.margin_locked -= rel_margin
            u.release_buy(rel_margin)
            u.post_cash(pnl, "期货平仓", code, realized=pnl)
            u.realized_pnl += pnl
            pos.qty += (closing if pos.qty < 0 else -closing)
            if pos.qty == 0:
                pos.avg_price = 0.0
                pos.margin_locked = 0.0

        opening = abs(delta) - closing
        if opening > 0:
            need = opening * req_margin_per
            if not u.reserve_buy(need):
                return {"ok": False, "err": f"期货保证金不足（需 {need:,.0f} 元，可用 {u.free_cash:,.0f} 元）"}
            old_abs = abs(pos.qty)
            new_abs = old_abs + opening
            pos.avg_price = (pos.avg_price * old_abs + px * opening) / new_abs
            pos.qty += sd * opening
            pos.margin_locked += need
        fee = abs(delta) * contract_notional * 0.000023
        u.post_cash(-fee, "期货手续费", code, fee=fee)
        u.fees_paid += fee
        self._log("股指期货", f"{'做多' if sd > 0 else '做空'} {code} {qty}手 @ {px:.2f}")
        return {"ok": True, "code": code, "price": px, "qty": pos.qty, "margin_locked": round(pos.margin_locked, 2)}

    def futures_unrealized_pnl(self) -> float:
        tot = 0.0
        for code, pos in self.futures.items():
            if pos.qty == 0:
                continue
            spec = FUTURE_SPECS[code]
            px = self.future_price(code)
            tot += (px - pos.avg_price) * pos.qty * spec["mult"] * spec["fx"]
        return tot

    def futures_notional_cny(self) -> float:
        tot = 0.0
        for code, pos in self.futures.items():
            if pos.qty == 0:
                continue
            spec = FUTURE_SPECS[code]
            tot += self.future_price(code) * pos.qty * spec["mult"] * spec["fx"]
        return tot

    # ------------------------------------------------------------ Options
    def _underlying_spot(self, sym: str) -> float:
        if sym in self.eng.markets:
            return self.eng.markets[sym].last_or_prev() / 100.0
        return self._index_price(sym)

    def _underlying_sigma(self, sym: str) -> float:
        if sym in self.eng.markets:
            return self.eng.markets[sym].sigma * math.sqrt(250.0)
        return self.eng.sigma_market * math.sqrt(250.0)

    def trade_option(self, underlying: str, kind: str, strike_ratio: float, qty: int,
                     days: int = 20) -> dict[str, Any]:
        kind = kind.upper()
        if kind not in ("CALL", "PUT"):
            return {"ok": False, "err": "期权类型须为 CALL 或 PUT"}
        if qty == 0:
            return {"ok": False, "err": "张数不能为0"}
        spot = self._underlying_spot(underlying)
        strike = round(spot * max(0.75, min(1.25, strike_ratio)), 2)
        sigma = self._underlying_sigma(underlying)
        px, delta = bs_option(spot, strike, days / 250.0, sigma, kind)
        mult = 100.0 if underlying in self.eng.markets else 100.0
        fx = R.USD_CNY_FX if R.is_us_symbol(underlying) else 1.0
        premium = px * abs(qty) * mult * fx
        u = self.eng.user
        if qty > 0:
            if u.free_cash < premium:
                return {"ok": False, "err": f"权利金不足（需 {premium:,.0f} 元）"}
            u.post_cash(-premium, "买入期权", underlying)
        else:
            # Selling covered call / short put requires 20% collateral reserve
            margin = spot * abs(qty) * mult * fx * 0.20
            if not u.reserve_buy(margin):
                return {"ok": False, "err": f"卖方期权保证金不足（需 {margin:,.0f} 元）"}
            u.post_cash(premium, "卖出期权", underlying)
        self._opt_seq += 1
        op = OptionPos(self._opt_seq, underlying, kind, strike, qty, px, self.eng.day_index + days, mult)
        if qty < 0:
            op.margin_locked = margin
        self.options[op.oid] = op
        act = "买入" if qty > 0 else "卖出开仓"
        self._log("期权交易", f"{act} {underlying} {kind} 行权价{strike:.2f} {abs(qty)}张 权利金{premium:,.0f}元")
        return {"ok": True, "oid": op.oid, "price": round(px, 4), "delta": round(delta, 3), "premium": round(premium, 2)}

    def options_market_value(self) -> float:
        tot = 0.0
        for op in self.options.values():
            spot = self._underlying_spot(op.underlying)
            rem_days = max(1, op.expiry_day - self.eng.day_index)
            px, _ = bs_option(spot, op.strike, rem_days / 250.0, self._underlying_sigma(op.underlying), op.kind)
            fx = R.USD_CNY_FX if R.is_us_symbol(op.underlying) else 1.0
            tot += px * op.qty * op.mult * fx
        return tot

    # ------------------------------------------------------------ Margin & Short Selling
    def borrow_margin(self, amount: float) -> dict[str, Any]:
        if amount <= 0:
            return {"ok": False, "err": "融资金额须大于0"}
        eq = self.total_net_equity()
        max_loan = max(0.0, eq * 1.0 - self.margin_loan)   # up to 2x gross leverage
        if amount > max_loan + 1.0:
            return {"ok": False, "err": f"超出可用融资授信额度（最多还可融 {max_loan:,.0f} 元）"}
        self.margin_loan += amount
        self.eng.user.post_cash(amount, "融资借入")
        self._log("融资融入", f"融资借入 {amount:,.0f} 元（年化 6.8%，130% 维保强平线）")
        return {"ok": True, "margin_loan": round(self.margin_loan, 2)}

    def repay_margin(self, amount: float) -> dict[str, Any]:
        if amount <= 0:
            return {"ok": False, "err": "还款金额须大于0"}
        pay = min(amount, self.margin_loan)
        if pay <= 0:
            return {"ok": False, "err": "当前无融资负债"}
        if self.eng.user.free_cash < pay:
            return {"ok": False, "err": "可用现金不足以归还融资"}
        self.eng.user.post_cash(-pay, "归还融资")
        self.margin_loan -= pay
        self._log("融资归还", f"归还融资 {pay:,.0f} 元，剩余负债 {self.margin_loan:,.0f} 元")
        return {"ok": True, "margin_loan": round(self.margin_loan, 2)}

    def short_sell(self, symbol: str, qty: int) -> dict[str, Any]:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        m = self.eng.markets.get(sym)
        if m is None:
            return {"ok": False, "err": "标的不在市场池中"}
        if m.suspended:
            return {"ok": False, "err": "停牌期间不可融券卖出"}
        if qty <= 0 or (not m.is_us and qty % 100 != 0):
            return {"ok": False, "err": "A股融券数量须为100股整数倍，美股1股起"}
        px_native = (m.book.best_bid() or m.last_or_prev()) / 100.0
        val_cny = px_native * qty * m.fx_rate
        margin_need = val_cny * (0.50 if m.is_us else 0.65)
        u = self.eng.user
        if not u.reserve_buy(margin_need):
            return {"ok": False, "err": f"融券保证金不足（需 {margin_need:,.0f} 元）"}
        sp = self.shorts.setdefault(sym, ShortPos(sym))
        sp.avg_price = (sp.avg_price * sp.qty + px_native * qty) / (sp.qty + qty)
        sp.qty += qty
        sp.proceeds_cny += val_cny
        sp.margin_locked += margin_need
        # Market impact from real short selling pressure
        m.S -= qty * 0.5
        self._log("融券做空", f"融券卖出 {m.spec.name} {qty}股 @ {px_native:.2f}（保证金 {margin_need:,.0f}元）")
        return {"ok": True, "symbol": sym, "qty": sp.qty, "price": px_native}

    def cover_short(self, symbol: str, qty: int) -> dict[str, Any]:
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        sp = self.shorts.get(sym)
        if not sp or sp.qty <= 0:
            return {"ok": False, "err": "当前无该股融券空头仓位"}
        m = self.eng.markets[sym]
        if m.suspended:
            return {"ok": False, "err": "停牌期间无法买券还券"}
        if qty <= 0:
            return {"ok": False, "err": "还券数量必须大于零"}
        q = min(qty, sp.qty)
        px_native = (m.book.best_ask() or m.last_or_prev()) / 100.0
        cost_cny = px_native * q * m.fx_rate
        entry_cny = sp.proceeds_cny * (q / sp.qty)
        rel_margin = sp.margin_locked * (q / sp.qty)
        pnl = entry_cny - cost_cny
        u = self.eng.user
        u.release_buy(rel_margin)
        u.post_cash(pnl, "买券还券", sym, realized=pnl)
        u.realized_pnl += pnl
        sp.qty -= q
        sp.proceeds_cny -= entry_cny
        sp.margin_locked -= rel_margin
        if sp.qty <= 0:
            del self.shorts[sym]
        m.S += q * 0.5
        self._log("买券还券", f"平仓 {m.spec.name} {q}股 @ {px_native:.2f}，盈亏 {pnl:+,.0f}元")
        return {"ok": True, "symbol": sym, "covered": q, "pnl": round(pnl, 2)}

    def shorts_unrealized_pnl(self) -> float:
        tot = 0.0
        for sym, sp in self.shorts.items():
            m = self.eng.markets.get(sym)
            if m and sp.qty > 0:
                cur_cny = (m.last_or_prev() / 100.0) * sp.qty * m.fx_rate
                tot += sp.proceeds_cny - cur_cny
        return tot

    def shorts_notional_cny(self) -> float:
        tot = 0.0
        for sym, sp in self.shorts.items():
            m = self.eng.markets.get(sym)
            if m and sp.qty > 0:
                tot += (m.last_or_prev() / 100.0) * sp.qty * m.fx_rate
        return tot

    # ------------------------------------------------------------ Cash / Fixed-Income / CB / Block / Lending
    def allocate_sleeve(self, sleeve: str, delta: float) -> dict[str, Any]:
        """Move cash into/out of repo (逆回购), bond (债券底仓), or cb (可转债)."""
        u = self.eng.user
        attr = {"repo": "repo_balance", "bond": "bond_balance", "cb": "cb_balance"}.get(sleeve)
        cn = {"repo": "国债逆回购", "bond": "高评级债券仓", "cb": "可转债仓位"}.get(sleeve)
        if not attr:
            return {"ok": False, "err": "未知配置工具（可选 repo / bond / cb）"}
        cur = getattr(self, attr)
        if delta > 0:
            if u.free_cash < delta:
                return {"ok": False, "err": f"可用资金不足（可用 {u.free_cash:,.0f} 元）"}
            u.post_cash(-delta, cn + "转入")
            setattr(self, attr, cur + delta)
            self._log(cn, f"申购/划入 {delta:,.0f} 元")
        elif delta < 0:
            out = min(cur, -delta)
            if out <= 0:
                return {"ok": False, "err": f"当前{cn}余额为0"}
            setattr(self, attr, cur - out)
            u.post_cash(out, cn + "转出")
            self._log(cn, f"赎回/转出 {out:,.0f} 元")
        return {"ok": True, "sleeve": sleeve, "balance": round(getattr(self, attr), 2)}

    def block_trade(self, symbol: str, side: str, qty: int) -> dict[str, Any]:
        """大宗交易通道：折价 3%-5% 成交大额筹码，不冲击二级市场盘口。"""
        try:
            sym = R.normalize_symbol(symbol)
        except ValueError as e:
            return {"ok": False, "err": str(e)}
        m = self.eng.markets.get(sym)
        if m is None or m.suspended:
            return {"ok": False, "err": "标的不可交易或停牌"}
        px_ref = m.last_or_prev() / 100.0
        notional_cny = px_ref * qty * m.fx_rate
        if notional_cny < 2_000_000:
            return {"ok": False, "err": "大宗交易单笔成交金额须不低于 200 万元"}
        u = self.eng.user
        disc = 0.965 if side.upper() in ("BUY", "买入") else 0.955
        px_exec = round(px_ref * disc, 2)
        px_cny = px_exec * m.fx_rate
        amt_cny = px_cny * qty
        fee = round(amt_cny * 0.00025, 2)
        if side.upper() in ("BUY", "买入"):
            if u.free_cash < amt_cny + fee:
                return {"ok": False, "err": f"可用资金不足（需 {amt_cny + fee:,.0f} 元）"}
            u.reserve_buy(amt_cny + fee)
            u.settle_buy(sym, qty, px_cny, fee, amt_cny + fee)
            self._log("大宗买入", f"折价{(1 - disc) * 100:.1f}% 接盘 {m.spec.name} {qty}股 @ {px_exec:.2f}")
        else:
            h = u.h(sym)
            if h.sellable < qty:
                return {"ok": False, "err": f"可卖持仓不足（可卖 {h.sellable} 股）"}
            u.reserve_sell(sym, qty)
            u.settle_sell(sym, qty, px_cny, fee)
            self._log("大宗卖出", f"折价{(1 - disc) * 100:.1f}% 减持 {m.spec.name} {qty}股 @ {px_exec:.2f}")
        return {"ok": True, "symbol": sym, "price": px_exec, "qty": qty, "amount": round(amt_cny, 2)}

    def lend_shares(self, symbol: str, qty: int) -> dict[str, Any]:
        """转融通出借：把持有的可卖股份出借赚取 2.8% 年化息差（可随时召回）。"""
        sym = R.normalize_symbol(symbol)
        h = self.eng.user.h(sym)
        if qty > 0:
            avail = h.sellable - self.lent_shares.get(sym, 0)
            if qty > avail:
                return {"ok": False, "err": f"可出借股份不足（最多 {max(0, avail)} 股）"}
            self.lent_shares[sym] = self.lent_shares.get(sym, 0) + qty
            self._log("转融通出借", f"出借 {sym} {qty}股，年化券息 2.8%")
        elif qty < 0:
            cur = self.lent_shares.get(sym, 0)
            back = min(cur, -qty)
            self.lent_shares[sym] = cur - back
            if self.lent_shares[sym] <= 0:
                self.lent_shares.pop(sym, None)
            self._log("转融通召回", f"召回 {sym} {back}股")
        return {"ok": True, "lent": self.lent_shares.get(sym, 0)}

    # ------------------------------------------------------------ ETF Basket & Tracking Error
    def etf_metrics(self) -> dict[str, Any]:
        b = ETF_BASKETS.get(self.active_etf)
        if not b:
            return {}
        weights = b["weights"]
        # Calculate synthetic IOPV & benchmark daily return from live constituents
        iopv_ret = 0.0
        w_sum = 0.0
        blocked_syms = []
        for s, w in weights.items():
            m = self.eng.markets.get(s)
            if not m:
                continue
            r = m.last_or_prev() / m.prev_close - 1.0
            iopv_ret += w * r
            w_sum += w
            if m.suspended or m.sealed_up():
                blocked_syms.append({"symbol": s, "name": m.spec.name, "reason": "停牌" if m.suspended else "一字涨停买不进"})
        if w_sum > 0:
            iopv_ret /= w_sum

        # User portfolio return (stock basket + futures substitute) vs IOPV
        eq = max(1.0, self.total_net_equity())
        port_ret_num = 0.0
        covered_w = 0.0
        for s, w in weights.items():
            m = self.eng.markets.get(s)
            if not m:
                continue
            h = self.eng.user.h(s)
            val = h.total * (m.last_or_prev() / 100.0) * m.fx_rate
            actual_w = val / eq
            covered_w += min(w, actual_w)
            port_ret_num += actual_w * (m.last_or_prev() / m.prev_close - 1.0)
        # Long index futures substitute reduces cash drag!
        fut_sub = max(0.0, self.futures_notional_cny()) / eq
        port_ret = port_ret_num + fut_sub * iopv_ret
        daily_dev = (port_ret - iopv_ret) * 100.0
        # Add weight-drift penalty if portfolio is heavily under-invested in the basket
        cash_drag = max(0.0, 1.0 - covered_w - fut_sub)
        est_te = math.sqrt(sum(x * x for x in (self.etf_dev_history[-20:] + [daily_dev])) / max(1, len(self.etf_dev_history[-20:]) + 1)) * math.sqrt(250.0)
        abs_dev = abs(daily_dev) + cash_drag * abs(iopv_ret) * 100.0 * 0.5
        alarm = 0
        alarm_cn = "绿区 · 跟踪精准"
        if abs_dev >= b["te_red"] or est_te >= b["ann_te_red"]:
            alarm = 2
            alarm_cn = "红线警告 · 跟踪偏离超标"
        elif abs_dev >= b["te_yellow"] or cash_drag > 0.15:
            alarm = 1
            alarm_cn = "黄线预警 · 存在现金拖累/权重漂移"
        return {
            "code": self.active_etf, "name": b["name"], "benchmark": b["benchmark"],
            "iopv_ret_pct": round(iopv_ret * 100.0, 3),
            "port_ret_pct": round(port_ret * 100.0, 3),
            "daily_dev_pct": round(daily_dev, 3),
            "ann_te_pct": round(est_te, 2),
            "covered_pct": round(min(100.0, (covered_w + fut_sub) * 100.0), 1),
            "cash_drag_pct": round(cash_drag * 100.0, 1),
            "alarm_level": alarm, "alarm_cn": alarm_cn,
            "te_yellow": b["te_yellow"], "te_red": b["te_red"], "ann_te_red": b["ann_te_red"],
            "blocked": blocked_syms, "pcf_cash_sub": self.pcf_cash_sub,
            "warn_count": self.etf_warn_count,
            "weights": weights,
        }

    def rebalance_etf_basket(self, etf_code: Optional[str] = None, target_invest: float = 0.95) -> dict[str, Any]:
        """One-click basket rebalance matching constituent weights; substitutes blocked stocks via index futures."""
        if etf_code and etf_code in ETF_BASKETS:
            self.active_etf = etf_code
        b = ETF_BASKETS[self.active_etf]
        eq = self.total_net_equity()
        budget = eq * max(0.2, min(0.99, target_invest))
        filled_n = 0
        blocked_amt = 0.0
        for s, w in b["weights"].items():
            m = self.eng.markets.get(s)
            if not m:
                continue
            tgt_val = budget * w
            cur_val = self.eng.user.h(s).total * (m.last_or_prev() / 100.0) * m.fx_rate
            diff = tgt_val - cur_val
            if abs(diff) < max(5000.0, eq * 0.005):
                continue
            if m.suspended or (diff > 0 and m.sealed_up()):
                if diff > 0:
                    blocked_amt += diff
                continue
            px_native = (m.book.best_ask() if diff > 0 else m.book.best_bid()) or m.last_or_prev()
            px_cny = (px_native / 100.0) * m.fx_rate
            raw_q = abs(diff) / max(0.01, px_cny)
            q = int(raw_q) if m.is_us else int(raw_q // 100) * 100
            if m.spec.board == "STAR" and 0 < q < 200:
                q = 200
            if q <= 0:
                continue
            max_slice = 100_000 if m.spec.board == "STAR" else (500_000 if m.is_us else 900_000)
            if diff > 0:
                rem = q
                while rem > 0:
                    sq = min(rem, max_slice)
                    if not m.is_us:
                        sq = (sq // 100) * 100
                        if m.spec.board == "STAR" and 0 < sq < 200:
                            break
                    if sq <= 0:
                        break
                    buy_c = min(m.up, max(px_native + 2, int(round(px_native * 1.012))))
                    r = self.eng.place_order(s, "BUY", "LIMIT", buy_c / 100.0, sq)
                    if not r.get("ok"):
                        break
                    filled_n += 1
                    rem -= sq
            else:
                rem = min(q, self.eng.user.h(s).sellable)
                while rem > 0:
                    sq = min(rem, max_slice)
                    sell_c = max(m.dn, min(px_native - 2, int(round(px_native * 0.988))))
                    r = self.eng.place_order(s, "SELL", "LIMIT", sell_c / 100.0, sq)
                    if not r.get("ok"):
                        break
                    filled_n += 1
                    rem -= sq
        # If constituents were blocked (limit-up / suspended) and PCF cash-sub is on, hedge gap via futures
        fut_msg = ""
        if blocked_amt > 200_000 and self.pcf_cash_sub:
            fcode = "ES" if self.active_etf == "ETF_US" else ("IM" if self.active_etf == "ETF_TECH" else "IF")
            spec = FUTURE_SPECS[fcode]
            c_val = self.future_price(fcode) * spec["mult"] * spec["fx"]
            lots = max(1, int(round(blocked_amt / max(1.0, c_val))))
            fr = self.trade_future(fcode, "BUY", lots)
            if fr.get("ok"):
                fut_msg = f"；{len(self.etf_metrics().get('blocked', []))}只受阻成分股已用 {lots}手 {fcode} 期货多头补齐敞口"
        self._log("ETF篮子再平衡", f"执行 {b['name']} 一键配仓，成交/报送 {filled_n} 笔{fut_msg}")
        return {"ok": True, "orders": filled_n, "blocked_amt": round(blocked_amt, 0), "msg": f"篮子配仓已提交 {filled_n} 笔{fut_msg}"}

    # ------------------------------------------------------------ Portfolio Totals & Snapshot
    def locked_margin(self) -> float:
        return sum(pos.margin_locked for desk in (self.futures, self.options, self.shorts)
                   for pos in desk.values())

    def total_net_equity(self) -> float:
        u = self.eng.user
        mv = sum(
            h.total * (self.eng.markets[s].last_or_prev() / 100.0) * self.eng.markets[s].fx_rate
            for s, h in u.holdings.items() if h.total > 0 and s in self.eng.markets
        )
        return (u.cash + mv + self.repo_balance + self.bond_balance + self.cb_balance
                + self.futures_unrealized_pnl() + self.options_market_value()
                + self.shorts_unrealized_pnl() - self.margin_loan)

    def maintenance_ratio(self) -> Optional[float]:
        if self.margin_loan <= 1.0:
            return None
        assets = self.total_net_equity() + self.margin_loan
        return round(assets / self.margin_loan * 100.0, 1)

    def snapshot(self) -> dict[str, Any]:
        eq = max(1.0, self.total_net_equity())
        stock_mv = sum(
            h.total * (self.eng.markets[s].last_or_prev() / 100.0) * self.eng.markets[s].fx_rate
            for s, h in self.eng.user.holdings.items() if h.total > 0 and s in self.eng.markets
        )
        fut_net = self.futures_notional_cny()
        short_mv = self.shorts_notional_cny()
        net_exposure = (stock_mv + fut_net - short_mv) / eq * 100.0
        fut_list = []
        for code, spec in FUTURE_SPECS.items():
            px = self.future_price(code)
            pos = self.futures.get(code)
            q = pos.qty if pos else 0
            upnl = ((px - pos.avg_price) * q * spec["mult"] * spec["fx"]) if (pos and q != 0) else 0.0
            fut_list.append({
                "code": code, "name": spec["name"], "price": px,
                "basis_pct": round(self.basis_pct.get(code, 0.0) * 100.0, 2),
                "mult": spec["mult"], "margin_rate": spec["margin"],
                "qty": q, "avg_price": round(pos.avg_price, 2) if pos else 0.0,
                "unrealized_pnl": round(upnl, 2),
                "notional": round(px * q * spec["mult"] * spec["fx"], 0),
            })
        opt_list = []
        for op in self.options.values():
            spot = self._underlying_spot(op.underlying)
            rem = max(1, op.expiry_day - self.eng.day_index)
            px, delta = bs_option(spot, op.strike, rem / 250.0, self._underlying_sigma(op.underlying), op.kind)
            fx = R.USD_CNY_FX if R.is_us_symbol(op.underlying) else 1.0
            opt_list.append({
                "oid": op.oid, "underlying": op.underlying, "kind": op.kind, "strike": op.strike,
                "qty": op.qty, "entry_px": round(op.entry_px, 3), "cur_px": round(px, 3),
                "delta": round(delta, 3), "rem_days": rem,
                "pnl": round((px - op.entry_px) * op.qty * op.mult * fx, 2),
            })
        short_list = []
        for sym, sp in self.shorts.items():
            m = self.eng.markets.get(sym)
            if not m:
                continue
            cur = m.last_or_prev() / 100.0
            pnl = sp.proceeds_cny - cur * sp.qty * m.fx_rate
            short_list.append({
                "symbol": sym, "name": m.spec.name, "qty": sp.qty, "avg_price": round(sp.avg_price, 2),
                "cur_price": cur, "pnl": round(pnl, 2), "margin": round(sp.margin_locked, 2),
            })
        return {
            "net_equity": round(eq, 2),
            "stock_ratio_pct": round(stock_mv / eq * 100.0, 1),
            "net_exposure_pct": round(net_exposure, 1),
            "hedge_ratio_pct": round(max(0.0, -fut_net + short_mv) / max(1.0, stock_mv) * 100.0, 1) if stock_mv > 0 else 0.0,
            "futures": fut_list,
            "options": opt_list,
            "shorts": short_list,
            "margin_loan": round(self.margin_loan, 2),
            "maintenance_ratio": self.maintenance_ratio(),
            "repo_balance": round(self.repo_balance, 2),
            "bond_balance": round(self.bond_balance, 2),
            "cb_balance": round(self.cb_balance, 2),
            "lent_shares": dict(self.lent_shares),
            "yield_earned": round(self.yield_earned, 2),
            "interest_paid": round(self.interest_paid, 2),
            "etf": self.etf_metrics(),
            "log": list(reversed(self.log[-20:])),
        }


def step_futures_basis(eng: "SimEngine", dt: float) -> None:
    """Evolve the shared futures basis (OU mean reversion; discounts widen in market dips)."""
    a = math.exp(-dt / 1800.0)
    mkt_dip = min(0.0, eng.M)
    b = eng.fut_basis
    for code, target in (("IF", -0.0035), ("IH", -0.002), ("IC", -0.0075), ("IM", -0.0105), ("ES", 0.001)):
        tgt = target + 0.25 * mkt_dip
        cur = b.get(code, target)
        noise = eng.rng.gauss(0.0, 0.00025 * math.sqrt(max(0.0, dt / 60.0)))
        b[code] = max(-0.04, min(0.02, cur * a + tgt * (1.0 - a) + noise))
