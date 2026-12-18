"""Per-role blind K-line exercises with an account separate from the market."""
from __future__ import annotations

import random

from . import rules as R
from .accounts import Account
from .agents import round_lots
from .book import BUY, SELL
from .indicators import _score_window_pattern
from .research import Bar, _history, _info, _symbol, number
from .research_backtest import execution_block

FOCUS = ("ANY", "GOLDEN_PIT", "BREAKOUT_RETEST", "TREND_MARKUP", "HIGH_DISTRIBUTION")


def _start(eng, prof, args):
    if prof.exercise and not prof.exercise["finished"]:
        raise ValueError("当前练习尚未结束，请先完成本局")
    capital = number(args, "initial_cash", 1e6, 10000, 1e8)
    horizon = number(args, "steps", 20, 5, 100, integer=True)
    context = number(args, "context", 40, 25, 100, integer=True)
    focus = str(args.get("pattern_focus", "ANY")).upper()
    if focus not in FOCUS:
        raise ValueError("不支持的训练形态")
    seq = prof.exercise_seq + 1
    rng = random.Random(f"{eng.seed}/{prof.role_id}/{seq}")
    if args.get("symbol"):
        candidates = [_symbol(eng, args["symbol"])]
    else:
        # Draw from the whole A-share market, not only the few stocks in full simulation,
        # so the price level of a familiar stock does not give the chart away.
        pool = eng.l0.syms if eng.l0 is not None else list(eng.markets)
        candidates = sorted(s for s in pool if not R.is_us_symbol(s))
    rng.shuffle(candidates)
    for sym in candidates[:60]:     # each try reads one cached file (or one shard in the browser)
        try:
            rows = _history(eng, sym, eng.date)
        except ValueError:
            continue
        if len(rows) >= horizon + context:
            break
    else:
        raise ValueError("没有足够的历史数据，请缩短练习或选择其他股票")
    visible = [Bar(r["date"], r["open"], r["high"], r["low"], r["close"], int(r.get("volume", 0))) for r in rows]
    starts = range(context-1, len(rows)-horizon)
    # Rank candidate setups using only the window up to that point.
    if focus == "ANY":
        start = rng.choice(starts)
    else:
        start = max(starts, key=lambda i: (_score_window_pattern(visible, i, focus), rng.random()))
    sample = rows[start-context+1:start+horizon+1]
    name, board = _info(eng, sym)
    prof.exercise_seq = seq
    prof.exercise = {
        "session_id": f"{prof.owner}-{seq}", "symbol": sym, "name": name, "board": board,
        "capital": capital, "account": Account("practice", "U", capital), "pattern_focus": focus,
        "index": context-1, "start": context-1, "rows": sample, "finished": False,
        "actions": [], "curve": [capital],
    }


def _report(ex):
    acct = ex["account"]
    h = acct.holdings.get(ex["symbol"])
    qty = h.total if h else 0
    last = ex["rows"][ex["index"]]["close"]
    equity = acct.cash + last * qty
    ret = (equity / ex["capital"] - 1) * 100
    benchmark = (last / ex["rows"][ex["start"]]["close"] - 1) * 100
    peak = ex["capital"]
    dd = 0
    for value in ex["curve"]:
        peak = max(peak, value)
        dd = max(dd, 1 - value / peak)
    return {"session_id": ex["session_id"], "finished": ex["finished"], "step": ex["index"]-ex["start"],
            "pattern_focus": ex["pattern_focus"], "cash": round(acct.cash, 2), "position": qty,
            "equity": round(equity, 2), "fees": round(acct.fees_paid, 2), "return_pct": round(ret, 3),
            "benchmark_pct": round(benchmark, 3), "excess_pct": round(ret-benchmark, 3),
            "max_drawdown_pct": round(dd*100, 3)}


def _view(ex):
    if not ex:
        return {"session_id": None, "finished": False}
    out = _report(ex)
    out.update(remaining=len(ex["rows"])-1-ex["index"], board=ex["board"], actions=list(ex["actions"]))
    candles = []
    for i, row in enumerate(ex["rows"][:ex["index"]+1]):
        candle = {k: row[k] for k in ("open", "high", "low", "close", "volume")}
        candle["amount"] = round(float(row.get("amount") or 0.0), 2)
        candle["number"] = i+1
        if ex["finished"]:
            candle["date"] = row["date"]
        candles.append(candle)
    if ex["finished"]:
        out.update(symbol=ex["symbol"], name=ex["name"], curve=list(ex["curve"]))
    out["bars"] = candles
    return out


def _advance(ex, action, args):
    fraction = number(args, "fraction", 1.0, 0.01, 1.0)
    acct, sym = ex["account"], ex["symbol"]
    prev = ex["rows"][ex["index"]]
    bar = ex["rows"][ex["index"]+1]
    h = acct.h(sym)
    acct.roll_day()
    ex["index"] += 1
    px = round(bar["open"], 2)
    n, cost, reason = 0, 0.0, None
    if action != "hold":
        side = BUY if action == "buy" else SELL
        board = ex["board"]
        reason = execution_block(board, prev["close"], px, bar["volume"], side)
        if not reason:
            if side == BUY:
                want = max(0, acct.free_cash*fraction - R.Fees().commission_min) / (px*1.0005)
            else:
                want = h.sellable*fraction
            want = min(want, R.max_order_qty(board, sym[:2].upper(), False))
            n = h.sellable if side == SELL and want == h.sellable else round_lots(board, want)
            reason = R.validate_qty(board, sym[:2].upper(), side, n, h.sellable, False)
            if reason:
                n = 0
            else:
                cost = sum(R.Fees().calc(side, n * px))
                if side == BUY:
                    acct.settle_buy(sym, n, px, cost, 0)
                else:
                    acct.settle_sell(sym, n, px, cost)
    ex["curve"].append(round(acct.cash + h.total * bar["close"], 2))
    ex["actions"].append({"step": ex["index"]-ex["start"], "action": action, "qty": n,
                          "price": px if n else None, "fee": round(cost, 2), "blocked": reason})
    ex["finished"] = ex["index"] == len(ex["rows"])-1


def query(eng, args):
    prof = eng.prof
    action = str(args.get("action", "status")).lower()
    if action == "history":
        return {"role": prof.role_id, "history": list(reversed(prof.exercise_history or []))}
    if action == "start":
        _start(eng, prof, args)
        return _view(prof.exercise)
    ex = prof.exercise
    if action == "status":
        return _view(ex)
    if not ex or args.get("session_id") != ex["session_id"]:
        raise ValueError("练习不存在或身份已切换")
    if ex["finished"]:
        return _view(ex)
    if action == "finish":
        ex["finished"] = True
    elif action in ("buy", "sell", "hold"):
        step = number(args, "step", -1, 0, 100, integer=True)
        if step != ex["index"]-ex["start"]:
            raise ValueError("练习已推进，刷新后再操作")
        _advance(ex, action, args)
    else:
        raise ValueError("未知训练操作")
    if ex["finished"]:
        report = dict(_report(ex), symbol=ex["symbol"], name=ex["name"])
        prof.exercise_history = ((prof.exercise_history or []) + [report])[-100:]
    return _view(ex)
