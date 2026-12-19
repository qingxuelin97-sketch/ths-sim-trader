"""Account reports built from what the account actually did: round-trip journal, transaction
cost analysis, fee/tax and trading-conduct report, audit log and CSV export.

Everything here only reads the account's own orders, fills, ledger and audit log plus public
market data (prices, daily bars).  Nothing changes the account or the market.
"""
from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

# 融资融券委托标识：普通买卖之外的信用交易
SHORT_KINDS = ("融券卖出", "买券还券")


def _r(x: float, d: int = 2) -> float:
    return round(float(x), d)


def _fills(prof: "Profile") -> list[dict]:
    return sorted(prof.fills, key=lambda f: (f.get("day", 0), f.get("t", 0.0), f.get("sequence", 0)))


def _fx(eng: "SimEngine", sym: str) -> float:
    m = eng.markets.get(sym)
    return m.fx_rate if m is not None else 1.0


def _last(eng: "SimEngine", sym: str) -> Optional[float]:
    m = eng.markets.get(sym)
    if m is not None:
        return m.last_or_prev() / 100.0
    wm = eng.l0
    if wm is not None and sym in wm.index:
        return float(wm.last[wm.index[sym]])
    return None


def _sign(f: dict) -> int:
    return 1 if f["side"] == "买入" else -1


def _parts(eng: "SimEngine", f: dict) -> tuple[float, float, float]:
    """Commission, stamp duty and transfer fee of one fill.  Fills saved before the split was
    recorded are split again from the published rates."""
    if "commission" in f:
        return f["commission"], f.get("stamp", 0.0), f.get("transfer", 0.0)
    from .book import BUY, SELL
    m = eng.markets.get(f["symbol"])
    fx = m.fx_rate if m is not None else 1.0
    _c, stamp, transfer = R.Fees().calc(BUY if f["side"] == "买入" else SELL, f["qty"] * f["price"] * fx,
                                         is_us=bool(m is not None and m.is_us))
    return round(max(0.0, f.get("fee", 0.0) - stamp - transfer), 2), stamp, transfer


# ------------------------------------------------------------------ round-trip journal
def journal(eng: "SimEngine", prof: "Profile") -> dict[str, Any]:
    """FIFO round trips: a round opens when a position leaves zero and closes when it returns.

    Long and short books are kept apart (a margin account can hold collateral shares and a short in
    the same stock).  Sales the remaining fill history cannot match (older fills were trimmed) are
    counted as an opening position and left out of the statistics."""
    books: dict[tuple[str, str], dict] = {}
    rounds: list[dict] = []
    unmatched = 0
    for f in _fills(prof):
        sym = f["symbol"]
        book = "short" if f.get("credit") in SHORT_KINDS else "long"
        opens = (f["side"] == "买入") == (book == "long")      # long: buys open; short: sells open
        key = (sym, book)
        fx = _fx(eng, sym)
        amt = f["qty"] * f["price"] * fx
        b = books.get(key)
        if opens:
            if b is None:
                b = books[key] = {"symbol": sym, "name": f["name"], "book": book, "lots": [], "qty_in": 0,
                                  "cost_in": 0.0, "qty_out": 0, "value_out": 0.0, "fees": 0.0,
                                  "open_date": f["date"], "open_time": f["time"], "open_day": f.get("day", 0)}
            b["lots"].append([f["qty"], f["price"] * fx])
            b["qty_in"] += f["qty"]
            b["cost_in"] += amt
            b["fees"] += f.get("fee", 0.0)
            continue
        if b is None or not b["lots"]:
            unmatched += f["qty"]
            continue
        left = f["qty"]
        while left > 0 and b["lots"]:
            lot = b["lots"][0]
            take = min(left, lot[0])
            lot[0] -= take
            left -= take
            b["qty_out"] += take
            b["value_out"] += take * f["price"] * fx
            if lot[0] <= 0:
                b["lots"].pop(0)
        unmatched += left
        b["fees"] += f.get("fee", 0.0) * (f["qty"] - left) / f["qty"]
        if not b["lots"]:
            matched_cost = b["cost_in"] * (b["qty_out"] / b["qty_in"]) if b["qty_in"] else 0.0
            gross = (b["value_out"] - matched_cost) * (1 if book == "long" else -1)
            net = gross - b["fees"]
            rounds.append({
                "no": len(rounds) + 1, "symbol": sym, "name": b["name"], "book": "融券" if book == "short" else "多头",
                "qty": b["qty_out"], "entry_date": b["open_date"], "entry_time": b["open_time"],
                "exit_date": f["date"], "exit_time": f["time"],
                "days": max(0, f.get("day", 0) - b["open_day"]),
                "entry_price": _r(b["cost_in"] / max(1, b["qty_in"]) / fx, 4),
                "exit_price": _r(b["value_out"] / max(1, b["qty_out"]) / fx, 4),
                "gross": _r(gross), "fees": _r(b["fees"]), "net": _r(net),
                "ret_pct": _r(100 * net / max(1.0, matched_cost), 3),
                "outcome": "盈" if net > 0 else "亏" if net < 0 else "平",
            })
            del books[key]
    open_rounds = []
    for (sym, book), b in books.items():
        qty = sum(l[0] for l in b["lots"])
        if qty <= 0:
            continue
        cost = sum(l[0] * l[1] for l in b["lots"])
        px = _last(eng, sym)
        fx = _fx(eng, sym)
        value = qty * px * fx if px else cost
        floating = (value - cost) * (1 if book == "long" else -1)
        open_rounds.append({"symbol": sym, "name": b["name"], "book": "融券" if book == "short" else "多头", "qty": qty,
                            "entry_date": b["open_date"], "avg_price": _r(cost / qty / fx, 4),
                            "last": _r(px, 3) if px else None, "floating": _r(floating),
                            "days": max(0, eng.day_index - b["open_day"])})
    return {"role": prof.role_id, "rounds": list(reversed(rounds)), "open": open_rounds,
            "stats": _round_stats(rounds), "by_symbol": _by_symbol(rounds), "unmatched_qty": unmatched,
            "fills_kept": len(prof.fills)}


def _round_stats(rounds: list[dict]) -> dict[str, Any]:
    n = len(rounds)
    wins = [r["net"] for r in rounds if r["net"] > 0]
    losses = [r["net"] for r in rounds if r["net"] < 0]
    streak_w = streak_l = best_w = best_l = 0
    for r in rounds:
        if r["net"] > 0:
            streak_w, streak_l = streak_w + 1, 0
        elif r["net"] < 0:
            streak_w, streak_l = 0, streak_l + 1
        best_w, best_l = max(best_w, streak_w), max(best_l, streak_l)
    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = sum(losses) / len(losses) if losses else 0.0
    return {
        "rounds": n, "wins": len(wins), "losses": len(losses),
        "win_rate": _r(100 * len(wins) / n, 2) if n else None,
        "avg_win": _r(avg_w), "avg_loss": _r(avg_l),
        "payoff": _r(avg_w / abs(avg_l), 3) if wins and losses else None,
        "profit_factor": _r(sum(wins) / abs(sum(losses)), 3) if losses else None,
        "expectancy": _r(sum(r["net"] for r in rounds) / n) if n else None,
        "net_total": _r(sum(r["net"] for r in rounds)), "fees_total": _r(sum(r["fees"] for r in rounds)),
        "max_win_streak": best_w, "max_loss_streak": best_l,
        "avg_days": _r(sum(r["days"] for r in rounds) / n, 2) if n else None,
        "best": max(rounds, key=lambda r: r["net"]) if n else None,
        "worst": min(rounds, key=lambda r: r["net"]) if n else None,
    }


def _by_symbol(rounds: list[dict]) -> list[dict]:
    agg: dict[str, dict] = {}
    for r in rounds:
        a = agg.setdefault(r["symbol"], {"symbol": r["symbol"], "name": r["name"], "rounds": 0, "wins": 0,
                                         "net": 0.0, "fees": 0.0})
        a["rounds"] += 1
        a["wins"] += r["net"] > 0
        a["net"] += r["net"]
        a["fees"] += r["fees"]
    out = sorted(agg.values(), key=lambda a: a["net"], reverse=True)
    for a in out:
        a["net"], a["fees"] = _r(a["net"]), _r(a["fees"])
        a["win_rate"] = _r(100 * a["wins"] / a["rounds"], 1)
    return out


# ------------------------------------------------------------------ transaction cost analysis
TIME_BUCKETS = (("开盘集合竞价", 0, R.T_0930), ("9:30-10:00", R.T_0930, R.T_0930 + 1800),
                ("10:00-11:30", R.T_0930 + 1800, R.T_1130), ("13:00-14:30", R.T_1300, R.T_1457 - 1620),
                ("14:30-14:57", R.T_1457 - 1620, R.T_1457), ("收盘集合竞价", R.T_1457, R.DAY_END + 1))


def _day_vwap(eng: "SimEngine", sym: str, date: str) -> Optional[float]:
    m = eng.markets.get(sym)
    if m is None:
        return None
    if date == eng.date:
        vol = getattr(m, "volume", 0) or 0
        amt = getattr(m, "amount", 0.0) or 0.0
        return amt / vol if vol > 0 else None
    for b in reversed(m.history):
        if b.get("date") == date:
            v = b.get("volume") or 0
            return (b.get("amount") or 0.0) / v if v > 0 else None
    return None


def _close_of(eng: "SimEngine", sym: str, date: str) -> Optional[float]:
    m = eng.markets.get(sym)
    if m is not None and date != eng.date:
        for b in reversed(m.history):
            if b.get("date") == date:
                return b.get("close")
    return _last(eng, sym)


def tca(eng: "SimEngine", prof: "Profile") -> dict[str, Any]:
    """Implementation shortfall against the order's arrival mid, fees, and the day's market VWAP.

    Positive basis points are a cost: bought above (sold below) the benchmark."""
    rows = []
    tot = defaultdict(float)
    liq = defaultdict(float)
    by_sym: dict[str, dict] = {}
    by_strat: dict[str, dict] = {}
    by_bucket: dict[str, dict] = {}

    def add(d: dict, key: str, label: str, amt: float, slip: float, fee: float, vw: Optional[float]) -> None:
        a = d.setdefault(key, {"key": key, "label": label, "amount": 0.0, "fills": 0, "slip_cost": 0.0,
                               "fee": 0.0, "vwap_cost": 0.0, "vwap_amount": 0.0})
        a["amount"] += amt
        a["fills"] += 1
        a["slip_cost"] += slip
        a["fee"] += fee
        if vw is not None:
            a["vwap_cost"] += vw
            a["vwap_amount"] += amt

    for f in _fills(prof):
        sym = f["symbol"]
        fx = _fx(eng, sym)
        amt = f["qty"] * f["price"] * fx
        if amt <= 0:
            continue
        s = _sign(f)
        arrival = f.get("arrival")
        slip_cost = s * (f["price"] - arrival) * f["qty"] * fx if arrival else 0.0
        vwap = _day_vwap(eng, sym, f["date"])
        vw_cost = s * (f["price"] - vwap) * f["qty"] * fx if vwap else None
        fee = f.get("fee", 0.0)
        tot["amount"] += amt
        tot["slip"] += slip_cost
        tot["fee"] += fee
        if vw_cost is not None:
            tot["vwap"] += vw_cost
            tot["vwap_amount"] += amt
        liq[f.get("liq", "unknown")] += amt
        strat = f.get("strategy") or "手动下单"
        tt = f.get("t", 0.0)
        bucket = next((b for b, lo, hi in TIME_BUCKETS if lo <= tt < hi), "其他")
        add(by_sym, sym, f["name"], amt, slip_cost, fee, vw_cost)
        add(by_strat, strat, strat, amt, slip_cost, fee, vw_cost)
        add(by_bucket, bucket, bucket, amt, slip_cost, fee, vw_cost)
        rows.append({"date": f["date"], "time": f["time"], "symbol": sym, "name": f["name"], "side": f["side"],
                     "qty": f["qty"], "price": f["price"], "arrival": arrival, "vwap": _r(vwap, 4) if vwap else None,
                     "slip_bps": _r(1e4 * slip_cost / amt, 2) if arrival else None,
                     "fee_bps": _r(1e4 * fee / amt, 2),
                     "vwap_bps": _r(1e4 * vw_cost / amt, 2) if vw_cost is not None else None,
                     "liq": f.get("liq", "unknown"), "strategy": strat, "credit": f.get("credit")})

    def fin(d: dict) -> list[dict]:
        out = []
        for a in sorted(d.values(), key=lambda a: a["amount"], reverse=True):
            amt = a["amount"] or 1.0
            out.append({"key": a["key"], "label": a["label"], "amount": _r(a["amount"]), "fills": a["fills"],
                        "slip_bps": _r(1e4 * a["slip_cost"] / amt, 2), "fee_bps": _r(1e4 * a["fee"] / amt, 2),
                        "total_bps": _r(1e4 * (a["slip_cost"] + a["fee"]) / amt, 2),
                        "vwap_bps": _r(1e4 * a["vwap_cost"] / a["vwap_amount"], 2) if a["vwap_amount"] else None,
                        "cost": _r(a["slip_cost"] + a["fee"])})
        return out

    # order level: executed shortfall plus the opportunity cost of what never filled
    opp = 0.0
    intended = 0.0
    orders = []
    for rec in prof.orders.values():
        arrival = rec.get("arrival")
        if not arrival or rec.get("oid", 0) < 0:
            continue
        fx = _fx(eng, rec["symbol"])
        s = 1 if rec["side"] == "买入" else -1
        intended += rec["qty"] * arrival * fx
        unfilled = rec["qty"] - rec["filled"]
        done = rec["status"] not in ("已报", "部成", "暂存")
        o_cost = 0.0
        if unfilled > 0 and done:
            ref = _close_of(eng, rec["symbol"], rec.get("date", eng.date))
            if ref:
                o_cost = s * (ref - arrival) * unfilled * fx
                opp += o_cost
        exec_cost = s * (rec["avg_price"] - arrival) * rec["filled"] * fx if rec["filled"] else 0.0
        orders.append({"oid": rec["oid"], "date": rec.get("date"), "time": rec["time"], "symbol": rec["symbol"],
                       "name": rec["name"], "side": rec["side"], "qty": rec["qty"], "filled": rec["filled"],
                       "arrival": arrival, "avg_price": rec["avg_price"] or None, "status": rec["status"],
                       "exec_cost": _r(exec_cost), "opp_cost": _r(o_cost),
                       "strategy": rec.get("strategy") or "手动下单"})
    amt = tot["amount"] or 1.0
    liq_total = sum(liq.values()) or 1.0
    return {
        "role": prof.role_id, "fills": len(rows), "amount": _r(tot["amount"]),
        "slip_bps": _r(1e4 * tot["slip"] / amt, 2), "fee_bps": _r(1e4 * tot["fee"] / amt, 2),
        "total_bps": _r(1e4 * (tot["slip"] + tot["fee"]) / amt, 2),
        "vwap_bps": _r(1e4 * tot["vwap"] / tot["vwap_amount"], 2) if tot["vwap_amount"] else None,
        "slip_cost": _r(tot["slip"]), "fee_cost": _r(tot["fee"]), "opportunity_cost": _r(opp),
        "shortfall_bps": _r(1e4 * (tot["slip"] + tot["fee"] + opp) / intended, 2) if intended else None,
        "liquidity": {k: _r(100 * v / liq_total, 2) for k, v in liq.items()},
        "by_symbol": fin(by_sym), "by_strategy": fin(by_strat),
        "by_time": sorted(fin(by_bucket), key=lambda a: [b for b, _, _ in TIME_BUCKETS].index(a["key"])
                          if a["key"] in [b for b, _, _ in TIME_BUCKETS] else 99),
        "rows": list(reversed(rows))[:500], "orders": sorted(orders, key=lambda o: o["oid"], reverse=True)[:300],
    }


# ------------------------------------------------------------------ fees, taxes and trading conduct
def compliance(eng: "SimEngine", prof: "Profile") -> dict[str, Any]:
    fills = _fills(prof)
    by_sym: dict[str, dict] = {}
    t = defaultdict(float)
    for f in fills:
        fx = _fx(eng, f["symbol"])
        amt = f["qty"] * f["price"] * fx
        t["buy" if f["side"] == "买入" else "sell"] += amt
        parts = dict(zip(("commission", "stamp", "transfer"), _parts(eng, f)))
        for k, v in parts.items():
            t[k] += v
        t["fee"] += f.get("fee", 0.0)
        a = by_sym.setdefault(f["symbol"], {"symbol": f["symbol"], "name": f["name"], "fills": 0, "turnover": 0.0,
                                            "commission": 0.0, "stamp": 0.0, "transfer": 0.0, "fee": 0.0})
        a["fills"] += 1
        a["turnover"] += amt
        for k, v in parts.items():
            a[k] += v
        a["fee"] += f.get("fee", 0.0)
    # ledger items that are not trades: dividends, dividend tax, margin interest …
    led = defaultdict(float)
    for e in prof.statement.entries:
        k = e["kind"]
        if k not in ("买入", "卖出"):
            led[k] += e["net"]
    orders = [o for o in prof.orders.values() if o.get("oid", 0) > 0]
    n = len(orders)
    filled_any = sum(1 for o in orders if o["filled"] > 0)
    cancelled = sum(1 for o in orders if o["status"] in ("已撤", "已撤(收盘)") and o["filled"] == 0)
    part_cancel = sum(1 for o in orders if o["status"] == "部撤")
    log = list(prof.audit_log or [])
    rejected = sum(1 for e in log if e["kind"] in ("拒单", "废单"))
    blocked = sum(1 for e in log if e["kind"] in ("风控拦截", "熔断"))
    # 申报 + 撤单 per second and per day, from the audit log (the regulator counts the same way)
    per_sec: dict[tuple, int] = defaultdict(int)
    per_day: dict[str, int] = defaultdict(int)
    for e in log:
        if e["kind"] in ("委托", "撤单"):
            per_sec[(e["date"], e["time"])] += 1
            per_day[e["date"]] += 1
    peak_sec = max(per_sec.values(), default=0)
    peak_day = max(per_day.values(), default=0)
    reg = eng.regulator
    cases = [c for c in reg.cases if c.get("owner") == "U"][-50:]
    hft = reg.is_hft(prof.owner)
    turnover = t["buy"] + t["sell"]
    notes = []
    status = "正常"
    if cases:
        status = "有监管措施"
        notes.append(f"本人（全部身份账户合并）累计 {len(cases)} 次被采取监管措施，最近一次：{cases[-1]['kind']}（{cases[-1]['measure']}）。")
    if hft:
        status = "高频交易认定"
        notes.append("已被认定为高频交易，适用差异化监管与差异化收费（程序化交易管理实施细则）。")
    if n >= 20 and cancelled / n >= 0.6:
        notes.append(f"撤单率 {100 * cancelled / n:.1f}%：频繁申报撤单属于交易所异常交易监控的重点。")
    if peak_sec >= ev.HFT_PER_SEC * 0.5 or peak_day >= ev.HFT_PER_DAY * 0.5:
        notes.append(f"申报+撤单峰值 {peak_sec} 笔/秒、{peak_day} 笔/日，已接近高频认定标准"
                     f"（{ev.HFT_PER_SEC} 笔/秒或 {ev.HFT_PER_DAY} 笔/日）。")
    if prof.role_id == "quant_manager" and not getattr(prof, "prog_reported", False):
        notes.append("量化身份尚未完成程序化交易报告：启动策略前须先报告。")
    if not notes:
        notes.append("税费与成交明细一致；申报、撤单频率在正常范围；没有监管措施。")
    sym_rows = []
    for a in sorted(by_sym.values(), key=lambda a: a["turnover"], reverse=True):
        sym_rows.append({k: (_r(v) if isinstance(v, float) else v) for k, v in a.items()})
    return {
        "role": prof.role_id, "date": eng.date, "status": status, "notes": notes,
        "turnover": _r(turnover), "buy": _r(t["buy"]), "sell": _r(t["sell"]),
        "commission": _r(t["commission"]), "stamp": _r(t["stamp"]), "transfer": _r(t["transfer"]), "fees": _r(t["fee"]),
        "fees_check": _r(t["fee"] - t["commission"] - t["stamp"] - t["transfer"]),
        "fee_bps": _r(1e4 * t["fee"] / turnover, 2) if turnover else None,
        "fee_drag_pct": _r(100 * t["fee"] / max(1.0, prof.statement.basis), 3),
        "other_items": {k: _r(v) for k, v in led.items()},
        "orders": n, "orders_filled": filled_any, "orders_cancelled": cancelled, "orders_part_cancelled": part_cancel,
        "rejected": rejected, "blocked": blocked, "fills": len(fills),
        "cancel_ratio_pct": _r(100 * cancelled / n, 2) if n else None,
        "order_to_trade": _r(n / max(1, filled_any), 2) if n else None,
        "peak_per_sec": peak_sec, "peak_per_day": peak_day,
        "hft_limits": {"per_sec": ev.HFT_PER_SEC, "per_day": ev.HFT_PER_DAY}, "hft": hft,
        "prog_reported": bool(getattr(prof, "prog_reported", False)),
        "cases": [{k: c.get(k) for k in ("date", "time", "name", "kind", "detail", "measure", "basis")}
                  for c in reversed(cases)],
        "by_symbol": sym_rows,
        "fee_rules": {"commission": f"佣金 {R.Fees.commission_rate * 1e4:.1f}‱，每笔委托最低 {R.Fees.commission_min:.0f} 元（券商约定）",
                      "stamp": f"印花税 卖出 {R.Fees.stamp_rate_sell * 1e3:.1f}‰（2023-08-28 起减半征收）",
                      "transfer": f"过户费 双向 {R.Fees.transfer_rate * 1e5:.0f}/100000"},
    }


# ------------------------------------------------------------------ audit log
def audit(prof: "Profile", kind: Optional[str] = None, symbol: Optional[str] = None, limit: int = 500) -> dict:
    log = list(prof.audit_log or [])
    kinds = sorted({e["kind"] for e in log})
    if kind:
        log = [e for e in log if e["kind"] == kind]
    if symbol:
        log = [e for e in log if e["symbol"] == symbol]
    limit = max(1, min(int(limit), 5000))
    return {"role": prof.role_id, "total": len(log), "kinds": kinds, "events": list(reversed(log))[:limit]}


# ------------------------------------------------------------------ CSV export (Excel-friendly UTF-8 BOM)
EXPORTS = {"fills": "成交明细", "orders": "委托记录", "journal": "交易日志", "ledger": "资金流水", "audit": "审计日志",
           "tca": "成本分析"}


def export(eng: "SimEngine", prof: "Profile", kind: str) -> dict[str, str]:
    if kind not in EXPORTS:
        raise ValueError("未知的导出类型")
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    if kind == "fills":
        w.writerow(["日期", "时间", "委托编号", "代码", "名称", "方向", "信用类型", "成交价", "成交数量", "成交金额",
                    "佣金", "印花税", "过户费", "费用合计", "成交方式", "下单时中间价", "策略"])
        for f in _fills(prof):
            comm, stamp, transfer = _parts(eng, f)
            w.writerow([f["date"], f["time"], f["oid"], f["symbol"], f["name"], f["side"], f.get("credit") or "",
                        f["price"], f["qty"], f["amount"], comm, stamp, transfer, f["fee"],
                        {"auction": "集合竞价", "taker": "主动", "maker": "被动"}.get(f.get("liq", ""), ""),
                        f.get("arrival", ""), f.get("strategy", "")])
    elif kind == "orders":
        w.writerow(["日期", "时间", "委托编号", "代码", "名称", "方向", "类型", "委托价", "委托数量", "成交数量",
                    "成交均价", "状态", "下单时中间价", "策略", "说明"])
        for o in sorted(prof.orders.values(), key=lambda o: (o.get("date", ""), o["time"], o["oid"])):
            w.writerow([o.get("date", ""), o["time"], o["oid"], o["symbol"], o["name"], o["side"], o["otype_cn"],
                        o["price"] if o["price"] is not None else "", o["qty"], o["filled"], o["avg_price"] or "",
                        o["status"], o.get("arrival", ""), o.get("strategy", ""), o.get("msg", "")])
    elif kind == "journal":
        j = journal(eng, prof)
        w.writerow(["序号", "代码", "名称", "方向", "数量", "建仓日期", "建仓时间", "平仓日期", "平仓时间", "持有交易日",
                    "建仓均价", "平仓均价", "毛盈亏", "费用", "净盈亏", "净收益率%", "结果"])
        for r in reversed(j["rounds"]):
            w.writerow([r["no"], r["symbol"], r["name"], r["book"], r["qty"], r["entry_date"], r["entry_time"],
                        r["exit_date"], r["exit_time"], r["days"], r["entry_price"], r["exit_price"], r["gross"],
                        r["fees"], r["net"], r["ret_pct"], r["outcome"]])
    elif kind == "ledger":
        w.writerow(["流水号", "日期", "时间", "摘要", "代码", "数量", "费用", "发生金额", "余额", "已实现盈亏", "委托编号"])
        for e in prof.statement.entries:
            w.writerow([e["id"], e["date"], e["time"], e["kind"], e["symbol"], e["qty"], e["fee"], e["net"],
                        e["balance"], e["realized"], e.get("oid") or ""])
    elif kind == "audit":
        w.writerow(["编号", "日期", "时间", "级别", "类型", "代码", "委托编号", "内容"])
        for e in prof.audit_log or []:
            w.writerow([e["id"], e["date"], e["time"], e["level"], e["kind"], e["symbol"], e.get("oid") or "",
                        e["summary"]])
    elif kind == "tca":
        rep = tca(eng, prof)
        w.writerow(["日期", "时间", "代码", "名称", "方向", "数量", "成交价", "下单时中间价", "当日均价", "执行落差(基点)",
                    "费用(基点)", "相对当日均价(基点)", "成交方式", "策略"])
        for r in reversed(rep["rows"]):
            w.writerow([r["date"], r["time"], r["symbol"], r["name"], r["side"], r["qty"], r["price"],
                        r["arrival"] or "", r["vwap"] or "", "" if r["slip_bps"] is None else r["slip_bps"],
                        r["fee_bps"], "" if r["vwap_bps"] is None else r["vwap_bps"],
                        {"auction": "集合竞价", "taker": "主动", "maker": "被动"}.get(r["liq"], ""), r["strategy"]])
    stamp = eng.date.replace("-", "")
    return {"filename": f"{EXPORTS[kind]}_{prof.role_id}_{stamp}.csv", "csv": buf.getvalue()}
