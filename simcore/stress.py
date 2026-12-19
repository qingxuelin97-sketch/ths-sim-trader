"""Portfolio stress test (压力测试) for one account.

Read-only.  Uses the account's positions, the closed daily bars of each stock and of 沪深300, and
the live order book of each position for an immediate-sale estimate.  Scenario moves respect each
board's daily price limit: no stock can fall more than its limit in one day.
"""
from __future__ import annotations

import math
import statistics as st
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .book import BUY, SELL

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

BENCH = "sh000300"
LOOKBACK = 250
BETA_DAYS = 120


def _r(x: Optional[float], d: int = 2) -> Optional[float]:
    return None if x is None or not math.isfinite(x) else round(float(x), d)


def _closes(eng: "SimEngine", sym: str) -> dict[str, float]:
    from .research import _history
    try:
        rows = _history(eng, sym, eng.date)
    except ValueError:
        return {}
    return {b["date"]: b["close"] for b in rows if b.get("close")}


def _bench(eng: "SimEngine") -> dict[str, float]:
    from .research import _closed
    idx = next((i for i in eng.index_state if i["symbol"] == BENCH), None)
    if not idx:
        return {}
    return {b["date"]: b["close"] for b in _closed(eng, idx["history"], eng.date) if b.get("close")}


def _volumes(eng: "SimEngine", sym: str) -> list[float]:
    from .research import _history
    try:
        rows = _history(eng, sym, eng.date)
    except ValueError:
        return []
    return [float(b.get("volume") or 0) for b in rows[-20:]]


def exposures(eng: "SimEngine", prof: "Profile") -> list[dict[str, Any]]:
    """Long stock positions, plus short positions from the margin book when there is one."""
    out = []
    for sym, h in prof.account.holdings.items():
        if h.total <= 0:
            continue
        m = eng.markets.get(sym)
        if m is None:
            continue
        px = m.last_or_prev() / 100.0
        out.append({"symbol": sym, "name": m.spec.name, "board": m.spec.board, "industry": m.spec.sector,
                    "qty": h.total, "price": px, "value": h.total * px * m.fx_rate, "is_us": m.is_us})
    credit = getattr(prof, "credit", None)
    if credit is not None:
        for sym, qty in credit.short_qty().items():
            m = eng.markets.get(sym)
            if m is None or qty <= 0:
                continue
            px = m.last_or_prev() / 100.0
            out.append({"symbol": sym, "name": m.spec.name, "board": m.spec.board, "industry": m.spec.sector,
                        "qty": -qty, "price": px, "value": -qty * px * m.fx_rate, "is_us": m.is_us})
    return out


def _sale_estimate(eng: "SimEngine", p: dict, sigma: Optional[float], adv: Optional[float]) -> dict[str, Any]:
    """Sell (or buy back) the whole position now: walk the visible book, and the square-root law."""
    m = eng.markets[p["symbol"]]
    qty = abs(p["qty"])
    side = BUY if p["qty"] > 0 else SELL               # we hit the bids to sell a long
    levels = m.book.depth(side, 10)
    left, got = qty, 0.0
    for price, q, *_ in levels:
        take = min(left, q)
        got += take * price / 100.0
        left -= take
        if left <= 0:
            break
    bb, ba = m.book.best_bid(), m.book.best_ask()
    mid = ((bb + ba) / 2 if bb and ba else (bb or ba or m.last_or_prev())) / 100.0
    filled = qty - left
    book_slip = (abs(got / filled - mid) / mid * 1e4) if filled else None
    impact = (ev.SQRT_LAW_Y * sigma * math.sqrt(qty / adv) * 1e4) if sigma and adv else None
    return {"book_fill_pct": _r(100 * filled / qty, 1) if qty else None, "book_slip_bps": _r(book_slip, 1),
            "sqrt_impact_bps": _r(impact, 1)}


def run(eng: "SimEngine", prof: "Profile", shocks: Optional[list[float]] = None) -> dict[str, Any]:
    shocks = shocks or [-0.03, -0.05, -0.08, -0.10]
    pos = exposures(eng, prof)
    equity = float(prof.equity())
    gross = sum(abs(p["value"]) for p in pos) or 1.0
    bench = _bench(eng)
    bdates = sorted(bench)
    rows = []
    pnl_series: dict[str, float] = {}
    var_lines = []
    for p in pos:
        closes = _closes(eng, p["symbol"])
        dates = sorted(set(closes) & set(bench))[-(LOOKBACK + 1):]
        rets = [closes[b] / closes[a] - 1 for a, b in zip(dates, dates[1:])]
        mret = [bench[b] / bench[a] - 1 for a, b in zip(dates, dates[1:])]
        beta = None
        if len(rets) >= 20:
            rb, mb = rets[-BETA_DAYS:], mret[-BETA_DAYS:]
            vm = st.pvariance(mb)
            if vm > 1e-12:
                mu_r, mu_m = st.fmean(rb), st.fmean(mb)
                beta = sum((x - mu_r) * (y - mu_m) for x, y in zip(rb, mb)) / len(rb) / vm
        sigma = st.pstdev(rets[-60:]) if len(rets) >= 10 else None
        for d, r in zip(dates[1:], rets):
            pnl_series[d] = pnl_series.get(d, 0.0) + p["value"] * r
        vols = _volumes(eng, p["symbol"])
        adv = st.fmean(vols) if vols and st.fmean(vols) > 0 else None
        days_out = abs(p["qty"]) / (0.1 * adv) if adv else None
        limit = R.LIMIT_PCT.get(p["board"], 0.10) if not p["is_us"] else None
        row = {**{k: p[k] for k in ("symbol", "name", "board", "industry", "qty", "price")},
               "value": _r(p["value"]), "weight_pct": _r(100 * p["value"] / max(1.0, equity), 2),
               "beta": _r(beta, 2), "vol_daily_pct": _r(100 * sigma, 2) if sigma else None,
               "adv": _r(adv, 0), "days_to_exit": _r(days_out, 2), "limit_pct": _r(100 * limit, 0) if limit else None,
               "history_days": len(rets), **_sale_estimate(eng, p, sigma, adv)}
        rows.append(row)
        var_lines.append(len(rets))
    # historical simulation on today's positions
    series = [pnl_series[d] for d in sorted(pnl_series)]
    var = {}
    if len(series) >= 30:
        srt = sorted(series)
        for q in (95, 99):
            k = max(0, int(math.floor(len(srt) * (1 - q / 100))) - 1)
            v = -srt[k]
            tail = [x for x in srt if x <= srt[k]]
            sd = st.pstdev(series)
            z = 1.645 if q == 95 else 2.326
            var[str(q)] = {"hist": _r(v), "hist_pct": _r(100 * v / max(1.0, equity), 2),
                           "cvar": _r(-st.fmean(tail)), "param": _r(z * sd), "param_pct": _r(100 * z * sd / max(1.0, equity), 2)}
    worst = min(zip(series, sorted(pnl_series)), default=None)
    worst5 = None
    if len(series) >= 5:
        sums = [(sum(series[i:i + 5]), sorted(pnl_series)[i]) for i in range(len(series) - 4)]
        worst5 = min(sums)
    # concentration
    weights = [abs(p["value"]) / gross for p in pos]
    hhi = sum(w * w for w in weights)
    by_ind: dict[str, float] = {}
    for p in pos:
        by_ind[p["industry"]] = by_ind.get(p["industry"], 0.0) + abs(p["value"])
    industries = sorted(({"industry": k, "weight_pct": _r(100 * v / gross, 2)} for k, v in by_ind.items()),
                        key=lambda x: -x["weight_pct"])
    port_beta = sum((r["beta"] or 1.0) * r["value"] for r in rows) / max(1.0, equity) if rows else 0.0
    # scenarios: index moves scaled by each stock's beta and capped at its daily limit
    credit = getattr(prof, "credit", None)
    scenarios = []

    def scenario(name: str, moves: dict[str, float]) -> None:
        pnl = sum(r["value"] * moves.get(r["symbol"], 0.0) for r in rows)
        after = equity + pnl
        item = {"name": name, "pnl": _r(pnl), "pnl_pct": _r(100 * pnl / max(1.0, equity), 2), "equity_after": _r(after)}
        if credit is not None and credit.debt() > 0:
            item["maintenance_after"] = _r(credit.maintenance_ratio(shift=moves), 1)
        fund = prof.funding
        if fund.peizi_principal > 0 and fund.own_equity_init > 0:
            own_after = (fund.main_force_own_equity() + pnl) / fund.own_equity_init
            item["peizi_nav_after"] = _r(own_after, 3)
            item["peizi_status"] = ("跌破平仓线" if own_after < fund.peizi_liq_ratio else
                                    "跌破预警线" if own_after < fund.peizi_warn_ratio else "安全")
        if prof.role_id in ("private_hedge", "quant_manager"):
            nav_after = fund.current_nav() * after / max(1.0, equity)
            item["nav_after"] = _r(nav_after, 4)
            item["nav_status"] = "跌破清盘线 0.75" if nav_after < 0.75 else "跌破预警线 0.85" if nav_after < 0.85 else "安全"
        g = prof.get_guard()
        if g.enabled and g.daily_loss_pct > 0:
            item["breaker"] = "会触发日亏损熔断" if -pnl >= g.daily_loss_pct / 100 * max(1.0, equity) else "不触发"
        scenarios.append(item)

    for s in shocks:
        moves = {}
        for r in rows:
            lim = (r["limit_pct"] or 1000) / 100
            moves[r["symbol"]] = max(-lim, min(lim, (r["beta"] if r["beta"] is not None else 1.0) * s))
        scenario(f"沪深300 {s * 100:+.0f}%（按贝塔，受涨跌停限制）", moves)
    scenario("所有持仓同跌 10%（不看贝塔，受涨跌停限制）",
             {r["symbol"]: -min(0.10, (r["limit_pct"] or 10) / 100) for r in rows})
    scenario("所有持仓跌停一天", {r["symbol"]: -(r["limit_pct"] or 10) / 100 for r in rows})
    if worst:
        scenarios.append({"name": f"样本内最差一天（{worst[1]}）", "pnl": _r(worst[0]),
                          "pnl_pct": _r(100 * worst[0] / max(1.0, equity), 2), "equity_after": _r(equity + worst[0])})
    if worst5:
        scenarios.append({"name": f"样本内最差连续 5 天（自 {worst5[1]}）", "pnl": _r(worst5[0]),
                          "pnl_pct": _r(100 * worst5[0] / max(1.0, equity), 2), "equity_after": _r(equity + worst5[0])})
    long_v = sum(r["value"] for r in rows if r["value"] > 0)
    short_v = -sum(r["value"] for r in rows if r["value"] < 0)
    return {
        "role": prof.role_id, "date": eng.date, "equity": _r(equity), "positions": rows,
        "long": _r(long_v), "short": _r(short_v), "net_exposure_pct": _r(100 * (long_v - short_v) / max(1.0, equity), 2),
        "gross_exposure_pct": _r(100 * (long_v + short_v) / max(1.0, equity), 2),
        "beta": _r(port_beta, 3), "var": var, "sample_days": len(series),
        "hhi": _r(hhi, 4), "effective_n": _r(1 / hhi, 2) if hhi > 0 else None,
        "top1_pct": _r(100 * max(weights), 2) if weights else None,
        "top3_pct": _r(100 * sum(sorted(weights, reverse=True)[:3]), 2) if weights else None,
        "industries": industries, "scenarios": scenarios,
        "notes": ["风险价值（VaR）用当前持仓乘以过去最多 250 个交易日的真实及模拟日收益（历史模拟法），参数法假设正态分布；"
                  "贝塔用近 120 个交易日相对沪深300 计算；贝塔为负说明这段时间该股与沪深300 走势相反，"
                  "按贝塔的情景里它会抵消一部分损失，所以另给一个不看贝塔、所有持仓同跌的情景。",
                  "情景冲击：每只股票按贝塔放大指数跌幅，但单日跌幅不超过所在板块的涨跌幅限制（主板 10%、创业板/科创板 20%、北交所 30%）。",
                  "立即变现：按当前可见十档盘口能卖掉的比例和均价，以及平方根冲击估计（冲击 ≈ 0.75 × 日波动率 × √(数量 ÷ 日均成交量)，[TOTH-2011]）。"
                  "变现天数按每天成交不超过 20 日均量的 10% 计。"],
    }
