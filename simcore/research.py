"""Read-only market research. No order entry, focus change or account mutation."""
from __future__ import annotations

import datetime
import math
import statistics as stats
from typing import NamedTuple

from . import rules as R
from .indicators import DEFAULT_STRATEGY_PARAMS, STRATEGY_NAMES, _quadrant, relative_rotation


class Bar(NamedTuple):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int

    @property
    def volume_lots(self):
        return self.volume / 100


def number(args, key, default, lo, hi, *, integer=False):
    value = args.get(key, default)
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        n = math.nan
    if isinstance(value, bool) or not lo <= n <= hi or (integer and not n.is_integer()):
        raise ValueError(f"{key} 应在 {lo} 至 {hi} 之间" + ("且为整数" if integer else ""))
    return int(n) if integer else n


def flag(args, key, default=False):
    v = str(args.get(key, default)).lower()
    if v not in ("true", "false", "1", "0"):
        raise ValueError(f"{key} 只能为 true 或 false")
    return v in ("true", "1")


def _date(args, key, default):
    raw = args.get(key)
    if raw in ("", None):
        return default
    try:
        return datetime.date.fromisoformat(str(raw)).isoformat()
    except ValueError:
        raise ValueError(f"{key} 日期无效，应为 YYYY-MM-DD") from None


def _symbol(eng, raw):
    sym = R.normalize_symbol(str(raw or ""))
    if not eng.in_market(sym) or R.is_us_symbol(sym):
        raise ValueError("研究范围为当前模拟市场内的沪深京 A 股")
    return sym


def _symbols(eng, args):
    raw = args.get("symbols")
    if raw is None:
        raw = [s for s in eng.watchlist if not R.is_us_symbol(s)][:8]
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError("请选择 1 至 12 只 A 股")
    return list(dict.fromkeys(_symbol(eng, s) for s in raw))


def _info(eng, sym):
    m = eng.markets.get(sym)
    if m:
        return m.spec.name, m.spec.board
    i = eng.l0.index[sym]
    return eng.l0.names[i], eng.l0.board[i]


def _closed(eng, bars, cutoff):
    """Only completed sessions. Ignore out-of-snapshot bars even if cached locally."""
    return [b for b in bars if not b.get("live") and b["date"] <= cutoff
            and (b["date"] < eng.date or (b["date"] == eng.date and eng.t >= R.DAY_END))
            and (b.get("sim") or b["date"] <= eng.last_real_date)]


def _history(eng, sym, cutoff):
    from .universe import _load_history
    m = eng.markets.get(sym)
    if m is not None:
        source = m.history
    else:
        # The backend never fetches synchronously over the public network for research.
        # Pyodide can still read the site's packaged daily shards.
        source = _load_history(sym, fetch_missing=False) + eng.l0.bar_history(sym)
    rows = _closed(eng, source, cutoff)
    unique = {b["date"]: b for b in rows if all(math.isfinite(b[k]) and b[k] > 0
                                               for k in ("open", "high", "low", "close"))}
    if not unique:
        raise ValueError(f"{sym} 缺少已完成日线，请更新日线缓存或更改截止日")
    return [unique[d] for d in sorted(unique)]


def aligned(histories, limit):
    maps = [{b["date"]: b["close"] for b in bars if b.get("close", 0) > 0 and math.isfinite(b["close"])}
            for bars in histories]
    common = sorted(set.intersection(*(set(m) for m in maps)))[-limit:]
    return common, [[m[day] for day in common] for m in maps]


def _returns(prices):
    return [y / x - 1 for x, y in zip(prices, prices[1:])]


def _corr(a, b):
    if len(a) < 2 or min(stats.pstdev(a), stats.pstdev(b)) < 1e-12:
        return None
    return round(max(-1.0, min(1.0, stats.correlation(a, b))), 6)


def _regress(x, y):
    mx, my = stats.fmean(x), stats.fmean(y)
    var = sum((t - mx)**2 for t in x)
    if var < 1e-12:
        return None, None
    slope = sum((u - mx) * (v - my) for u, v in zip(x, y)) / var
    return slope, my - slope * mx


def pairs(eng, args, cutoff, days):
    a = _symbol(eng, args.get("symbol_a", args.get("symbol")))
    b = _symbol(eng, args.get("symbol_b"))
    if a == b:
        raise ValueError("配对需要两只不同股票")
    dates, (pa, pb) = aligned([_history(eng, s, cutoff) for s in (a, b)], days)
    if len(dates) < 20:
        raise ValueError("共同交易日不足 20 天")
    xs, ys = list(map(math.log, pb)), list(map(math.log, pa))
    beta, alpha = _regress(xs, ys)
    if beta is None:
        raise ValueError("第二只股票价格没有足够的变化")
    residual = [y - alpha - beta * x for x, y in zip(xs, ys)]
    sd = stats.stdev(residual)
    phi, _ = _regress(residual[:-1], residual[1:])
    half = -math.log(2) / math.log(phi) if phi is not None and 0 < phi < 1 else None
    z = [round(v / sd, 5) if sd > 1e-10 else None for v in residual]
    log_corr = _corr(xs, ys)
    return {"symbol_a": a, "symbol_b": b, "name_a": _info(eng, a)[0], "name_b": _info(eng, b)[0],
            "observations": len(dates), "as_of": dates[-1],
            "beta": round(beta, 6), "alpha": round(alpha, 6),
            "r_squared": round(log_corr**2, 6) if log_corr is not None else None,
            "return_correlation": _corr(_returns(pa), _returns(pb)),
            "half_life_days": round(half, 3) if half is not None else None,
            "z_score": z[-1], "series": [{"date": d, "spread": round(r, 7), "z": v}
                                       for d, r, v in zip(dates, residual, z)]}


def correlation(eng, args, cutoff, days):
    syms = _symbols(eng, args)
    if len(syms) < 2:
        raise ValueError("相关矩阵至少需要两只股票")
    dates, closes = aligned([_history(eng, sym, cutoff) for sym in syms], days + 1)
    if len(dates) < 21:
        raise ValueError("至少需要 21 个共同收盘价")
    ret = [_returns(c) for c in closes]
    return {"symbols": syms, "names": [_info(eng, s)[0] for s in syms],
            "observations": len(dates)-1, "from": dates[0], "as_of": dates[-1],
            "matrix": [[_corr(a, b) for a in ret] for b in ret],
            "annualized_vol_pct": [round(stats.stdev(r) * math.sqrt(250) * 100, 4) for r in ret]}


def rotation(eng, args, cutoff, days):
    benchmark = str(args.get("benchmark", "sh000300")).lower()
    index = next((i for i in eng.index_state if i["symbol"] == benchmark), None)
    if not index:
        raise ValueError("基准指数不存在，默认使用 sh000300")
    bench = _closed(eng, index["history"], cutoff)
    n = number(args, "tail_length", 6, 2, 30, integer=True)
    items, skipped = [], []
    for sym in _symbols(eng, args):
        try:
            stock = _history(eng, sym, cutoff)
        except ValueError as exc:
            skipped.append({"symbol": sym, "reason": str(exc)})
            continue
        dates, (prices, idx) = aligned([stock, bench], days)
        if len(dates) < 20:
            skipped.append({"symbol": sym, "reason": "共同交易日不足 20 天"})
            continue
        ratio, momentum = relative_rotation([100 * x / y for x, y in zip(prices, idx)])
        tail = [{"date": d, "rs_ratio": round(r, 2), "rs_momentum": round(m, 2)}
                for d, r, m in zip(dates, ratio, momentum)][-n:]
        code, label = _quadrant(tail[-1]["rs_ratio"], tail[-1]["rs_momentum"])
        items.append({"symbol": sym, "name": _info(eng, sym)[0], "as_of": dates[-1],
                      "observations": len(dates), "quadrant": code, "quadrant_cn": label, "tail": tail})
    if not items:
        raise ValueError("没有与基准指数对齐的足量样本")
    return {"benchmark": benchmark, "items": items, "skipped": skipped}


def screen(eng, args):
    """Rank the whole tape first. Do not promote stocks or read counterparty accounts."""
    from .views import _l0_rows, stock_list_rows
    wm = eng.l0
    board = str(args.get("board", "all")).lower()
    boards = {"main": {"MAIN", "ST"}, "cyb": {"CHINEXT"}, "kcb": {"STAR"}, "bj": {"BSE"}, "st": {"ST"}}
    if board not in ("all", "sh", "sz", "watch", "hold") and board not in boards:
        raise ValueError("未知板块")
    keys = ("price", "pct", "turnover", "vol_ratio", "amplitude", "amount", "float_cap", "speed")
    sort = args.get("sort", "pct")
    if sort not in keys:
        raise ValueError("未知排序字段")
    bounds = {}
    for k in keys:
        low = number(args, "min_" + k, -1e20, -1e20, 1e20)
        high = number(args, "max_" + k, 1e20, -1e20, 1e20)
        if low > high:
            raise ValueError("筛选下限超过上限")
        if low > -1e20 or high < 1e20:
            bounds[k] = (low, high)
    offset = number(args, "offset", 0, 0, 100000, integer=True)
    limit = number(args, "limit", 30, 1, 200, integer=True)
    desc = flag(args, "desc", True)
    exclude_st = flag(args, "exclude_st", False)
    industry = args.get("industry")
    if board == "watch":
        allowed = set(eng.watchlist)
    elif board == "hold":
        allowed = {s for s, h in eng.user.holdings.items() if h.total}
    else:
        allowed = None
    if wm is not None:
        import numpy as np
        idx = R.minute_index(eng.t) if eng.t >= R.T_0930 else 0
        elapsed = max(0, (min(eng.t, R.T_1500)-R.T_0930) / 60)
        # L0 ticks every three seconds, L1 can advance between ticks. Work on
        # copies so sorting uses the same fresh quotes we return, without writing
        # a half-tick back into the whole-market layer.
        cols = {k: v.copy() for k, v in wm.columns(idx, elapsed).items()}
        for row in stock_list_rows(eng, [s for s in eng.markets if s in wm.index]):
            i = wm.index[row["symbol"]]
            for key in ("price", "pct", "turnover", "vol_ratio", "amplitude", "amount"):
                cols[key][i] = row[key]
            cols["speed"][i] = row["speed5"]
            cols["float_cap"][i] = row["price"] * eng.markets[row["symbol"]].spec.float_shares
        mask = wm.board_mask(board)
        if allowed is not None:
            mask &= np.array([s in allowed for s in wm.syms])
        if exclude_st:
            mask &= ~wm.board_mask("st")
        if industry:
            if industry not in wm.industries:
                raise ValueError("未知行业")
            mask &= wm.ind == wm.industries.index(industry)
        for k, (lo, hi) in bounds.items():
            mask &= (cols[k] >= lo) & (cols[k] <= hi)
        matches = np.flatnonzero(mask)
        scores = cols[sort][matches]
        indices = matches[np.argsort(-scores if desc else scores, kind="stable")]
        total = len(indices)
        rows = _l0_rows(eng, indices[offset:offset+limit].tolist(), cols)
    else:
        rows = []
        for r in stock_list_rows(eng, [s for s in eng.markets if not R.is_us_symbol(s)]):
            if ((allowed is not None and r["symbol"] not in allowed) or
                (board in boards and r["board"] not in boards[board]) or
                (board in ("sh", "sz") and not r["symbol"].startswith(board)) or
                (exclude_st and "ST" in r["name"].upper()) or
                (industry and r["sector"] != industry)):
                continue
            r["speed"] = r["speed5"]
            r["float_cap"] = r["price"] * eng.markets[r["symbol"]].spec.float_shares
            if all(lo <= r[k] <= hi for k, (lo, hi) in bounds.items()):
                rows.append(r)
        rows.sort(key=lambda r: r[sort], reverse=desc)
        total = len(rows)
        rows = rows[offset:offset+limit]
    return {"date": eng.date, "time": R.clock_str(eng.t), "total": total, "offset": offset, "rows": rows}


def query(eng, action, args):
    if action == "catalog":
        wm = eng.l0
        industries = (list(wm.industries) if wm is not None
                      else sorted({m.spec.sector for m in eng.markets.values() if not m.is_us}))
        return {"strategies": dict(STRATEGY_NAMES), "defaults": {k: dict(v) for k, v in DEFAULT_STRATEGY_PARAMS.items()},
                "actions": ["screener", "backtest", "portfolio_backtest", "pairs", "correlation", "rrg"],
                "period": "1d", "max_symbols": 12, "session": eng.date, "industries": industries,
                "benchmarks": [{"symbol": i["symbol"], "name": i["name"]} for i in eng.index_state
                               if not R.is_us_symbol(i["symbol"])]}
    if action == "screener":
        return screen(eng, args)
    days = number(args, "lookback_days", 160 if action in ("backtest", "portfolio_backtest") else 80,
                  20, 500, integer=True)
    cutoff = _date(args, "as_of", eng.date)
    if action == "pairs":
        return pairs(eng, args, cutoff, days)
    if action == "correlation":
        return correlation(eng, args, cutoff, days)
    if action == "rrg":
        return rotation(eng, args, cutoff, days)
    if action in ("backtest", "portfolio_backtest"):
        from .research_backtest import run
        syms = _symbols(eng, args) if action == "portfolio_backtest" else [_symbol(eng, args.get("symbol"))]
        return run(eng, syms, args, cutoff, days, portfolio=action == "portfolio_backtest")
    raise ValueError("未知研究操作")
