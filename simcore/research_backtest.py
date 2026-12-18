"""Historical daily-bar research. This module never submits to a live simulation."""
from __future__ import annotations

import math
import statistics as stats

from . import rules as R
from .accounts import Account
from .agents import round_lots
from .book import BUY, SELL
from .indicators import DEFAULT_STRATEGY_PARAMS, STRATEGY_NAMES, _compute_signals
from .research import Bar, _date, _history, _info, _returns, flag, number


def _settings(args):
    if args.get("period", "1d") not in ("day", "1d"):
        raise ValueError("回测只接受日线")
    name = str(args.get("strategy", "MA_CROSS")).upper()
    if name not in STRATEGY_NAMES:
        raise ValueError("未知回测策略")
    params = args.get("params", {})
    defaults = DEFAULT_STRATEGY_PARAMS[name]
    if not isinstance(params, dict) or set(params) - set(defaults):
        raise ValueError("策略参数名称无效")
    vals = {}
    for k, v in defaults.items():
        period = k in ("fast", "slow", "signal", "lookback", "period", "exit_lookback")
        vals[k] = number(params, k, v, 2 if period else 0, 500 if period else 200, integer=period)
    for a, b in (("fast", "slow"), ("oversold", "overbought"), ("buy_j", "sell_j")):
        if a in vals and vals[a] >= vals[b]:
            raise ValueError(f"{a} 必须小于 {b}")
    return {"strategy": name, "params": vals,
            "cash": number(args, "initial_cash", 1e6, 1e4, 1e8),
            "slip": number(args, "slippage_bps", 5, 0, 50),
            "stop": number(args, "stop_loss_pct", 0, 0, 50),
            "take": number(args, "take_profit_pct", 0, 0, 300),
            "allocation": number(args, "position_pct", 100, 0.1, 100) / 100,
            "impact": flag(args, "volume_impact_enabled"),
            "coefficient": number(args, "impact_coeff_bps", 120, 0, 500),
            "participation": number(args, "max_bar_participation_pct", 15, 1, 100) / 100}


def _summary(points, capital):
    values = [p["strategy_equity"] for p in points]
    changes = _returns([capital] + values)
    peak = capital
    dd = 0.0
    for value in values:
        peak = max(peak, value)
        dd = max(dd, 1 - value / peak)
    avg = stats.fmean(changes)
    sd = stats.stdev(changes) if len(changes) > 1 else 0
    downside = math.sqrt(stats.fmean(min(0, c)**2 for c in changes))
    annual = (values[-1] / capital)**(250 / len(values)) - 1
    return {"start": points[0]["date"], "as_of": points[-1]["date"], "bars_count": len(points),
            "initial_cash": round(capital, 2), "final_equity": values[-1],
            "return_pct": round((values[-1] / capital - 1) * 100, 4),
            "benchmark_pct": round((points[-1]["benchmark_equity"] / capital - 1) * 100, 4),
            "max_drawdown_pct": round(dd * 100, 4), "annualized_pct": round(annual * 100, 4),
            "sharpe": round(avg / sd * math.sqrt(250), 4) if sd > 1e-12 else None,
            "sortino": round(avg / downside * math.sqrt(250), 4) if downside > 1e-12 else None,
            "calmar": round(annual / dd, 4) if dd > 1e-12 else None}


def execution_block(board, prev_close, opening, volume, side):
    """Do not infer intraday fills when an opening auction is unavailable."""
    op = round(opening * 100)
    dn, up = R.price_limits(round(prev_close * 100), board)
    if volume <= 0 or op <= 0:
        return "无成交"
    if not dn <= op <= up:
        return "开盘价超出模拟涨跌幅"
    if (side == BUY and op == up) or (side == SELL and op == dn):
        return "开盘封板"
    return None


def _sleeve(sym, name, board, rows, settings, cash):
    if len(rows) < 25:
        raise ValueError(f"{sym} 历史样本不足 25 个交易日")
    bars = [Bar(b["date"], b["open"], b["high"], b["low"], b["close"], int(b.get("volume", 0)))
            for b in rows]
    signals, params = _compute_signals(bars, settings["strategy"], settings["params"])
    # Isolated account uses the same T+1, lot and cost rules as the simulation.
    acct = Account("research", "U", cash)
    h = acct.h(sym)
    fees = R.Fees()
    exchange = sym[:2].upper()
    trades, blocked, points = [], [], []
    pending = None
    for i, b in enumerate(bars):
        acct.roll_day()
        if pending:
            direction, reason, signal_day = pending
            side = BUY if direction == "BUY" else SELL
            previous = bars[i - 1]
            op = round(b.open * 100)
            dn, up = R.price_limits(round(previous.close * 100), board)
            issue = execution_block(board, previous.close, b.open, b.volume, side)
            if not issue:
                # Position size and impact may use prior volumes only, never today's full turnover.
                adv = stats.fmean(x.volume for x in bars[max(0, i-20):i])
                cap = R.max_order_qty(board, exchange, False)
                if settings["impact"]:
                    cap = min(cap, int(adv * settings["participation"]))
                if side == BUY:
                    budget = acct.free_cash * settings["allocation"]
                    desired = min(cap, int(budget * 100 / op))
                else:
                    desired = min(cap, h.sellable)
                extra = settings["coefficient"] * math.sqrt(desired / max(1, adv)) if settings["impact"] else 0
                px = min(up, max(dn, round(op * (1 + side * (settings["slip"] + extra) / 10000)))) / 100
                if side == BUY:
                    qty = round_lots(board, min(desired, max(0, budget - fees.commission_min) / (px * 1.0005)))
                else:
                    qty = desired if desired == h.sellable else round_lots(board, desired)
                issue = R.validate_qty(board, exchange, side, qty, h.sellable, False)
                if not issue:
                    fee = sum(fees.calc(side, qty * px))
                    pnl = None
                    if side == BUY:
                        acct.settle_buy(sym, qty, px, fee, 0)
                    else:
                        pnl = round(acct.settle_sell(sym, qty, px, fee), 2)
                    trades.append({"symbol": sym, "date": b.date, "signal_date": signal_day,
                                   "side": direction, "reason": reason, "price": px, "qty": qty,
                                   "fees": round(fee, 2), "realized": pnl,
                                   "slippage_bps": round(side * (px * 100 / op - 1) * 1e4, 2)})
            if issue:
                blocked.append({"date": b.date, "signal_date": signal_day, "side": direction, "reason": issue})
            # Unfilled entry signals expire. Continue working outstanding exits on later opens.
            if side == BUY or not h.total:
                pending = None

        signal, why = signals[i]
        if h.total:
            ret = (b.close / h.avg_cost() - 1) * 100
            if settings["stop"] and ret <= -settings["stop"]:
                signal, why = "SELL", "收盘止损"
            elif settings["take"] and ret >= settings["take"]:
                signal, why = "SELL", "收盘止盈"
        if not pending and ((signal == "BUY" and not h.total) or (signal == "SELL" and h.total)):
            pending = (signal, why, b.date)
        points.append({"date": b.date, "close": b.close, "signal": signal,
                       "strategy_equity": round(acct.cash + h.total*b.close, 2),
                       "benchmark_equity": round(cash*b.close/bars[0].close, 2)})
    return {**_summary(points, cash), "symbol": sym, "name": name, "board": board, "params_used": params,
            "trades": trades, "trade_count": len(trades), "blocked": blocked, "curve": points,
            "fees": round(acct.fees_paid, 2), "realized": round(acct.realized_pnl, 2),
            "open_qty": h.total, "ending_cash": round(acct.cash, 2),
            "simulated_bars": sum(bool(b.get("sim")) for b in rows),
            "pending": pending[0] if pending else None}


def run(eng, symbols, args, cutoff, days, *, portfolio):
    opts = _settings(args)
    start = _date(args, "start", "")
    if start > cutoff:
        raise ValueError("起始日不能晚于截止日")
    data = {s: [b for b in _history(eng, s, cutoff) if b["date"] >= start] for s in symbols}
    if portfolio:
        if len(symbols) < 2:
            raise ValueError("组合回测至少需要两只不同股票")
        common = sorted(set.intersection(*({b["date"] for b in bars} for bars in data.values())))
        if len(common) < 25:
            raise ValueError("组合共同交易日不足 25 天")
        # Keep the intermediate trading days of each stock; suspensions of another stock
        # must not erase executable sessions or propagate information backwards.
        first, last = common[-days:][0], common[-1]
        data = {s: [b for b in bars if first <= b["date"] <= last] for s, bars in data.items()}
    else:
        data = {s: bars[-days:] for s, bars in data.items()}
    capital = opts["cash"]
    sleeves = [_sleeve(s, *_info(eng, s), data[s], opts, capital/len(symbols)) for s in symbols]
    base = {"strategy": opts["strategy"], "strategy_name": STRATEGY_NAMES[opts["strategy"]],
            "execution": "next_open", "period": "1d", "slippage_bps": opts["slip"],
            "volume_impact_enabled": opts["impact"]}
    if not portfolio:
        return {**base, **sleeves[0]}
    maps = [{p["date"]: p for p in x["curve"]} for x in sleeves]
    dates = sorted(set.union(*(set(m) for m in maps)))
    points = []
    current = [m[dates[0]] for m in maps]
    for d in dates:
        current = [m.get(d, p) for m, p in zip(maps, current)]
        points.append({"date": d, **{k: round(sum(p[k] for p in current), 2)
                                     for k in ("strategy_equity", "benchmark_equity")}})
    return {**base, **_summary(points, capital), "symbols": symbols, "curve": points,
            "allocation": "equal_initial_capital", "fees": round(sum(x["fees"] for x in sleeves), 2),
            "trade_count": sum(x["trade_count"] for x in sleeves),
            "sleeves": [{k: v for k, v in x.items() if k != "curve"} for x in sleeves]}
