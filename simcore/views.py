"""JSON views of the engine state (used by the HTTP/WebSocket API and tests)."""
from __future__ import annotations

import itertools
import math
from typing import Any, Optional

from . import rules as R
from . import chips as CH
from .book import BUY, SELL
from .engine import SimEngine
from .market import StockMarket


def _p(c: Optional[int]) -> Optional[float]:
    return None if c is None else round(c / 100.0, 2)


def status(eng: SimEngine) -> dict[str, Any]:
    ph = R.phase(eng.t)
    reg_key, reg_p = R.session_regime(eng.t)
    return {
        "date": eng.date, "day_index": eng.day_index, "time": R.clock_str(eng.t), "t": eng.t,
        "phase": ph, "phase_cn": R.PHASE_CN.get(ph, ph),
        "session_regime": reg_key, "session_regime_cn": reg_p["cn"], "watch_rate": reg_p["watch"],
        "speed": eng.speed, "paused": eng.paused,
        "auto_next_day": eng.auto_next_day,
        "fast_forward": None if getattr(eng, "ff_target", None) is None else {
            "target": R.clock_str(eng.ff_target), "then": eng.ff_then, "paused_stocks": len(eng._ff_released)},
        "usd_cny": R.USD_CNY_FX,
        "career": _career_brief(eng),
        "indices": [{"symbol": i["symbol"], "name": i["name"], "last": round(i["last"], 2),
                     "prev_close": round(i["prev_close"], 2), "change": round(i["last"] - i["prev_close"], 2),
                     "pct": round((i["last"] / i["prev_close"] - 1) * 100, 2),
                     "market": "US" if R.is_us_symbol(i["symbol"]) else "CN"} for i in eng.index_state],
    }


def _career_brief(eng: SimEngine) -> Optional[dict[str, Any]]:
    """Title, status and unread notices of the active role's career (menu-bar badge)."""
    try:
        c = eng.prof.get_career()
    except Exception:
        return None
    return {"title": c.title(), "status": c.status, "unread": len(c.inbox),
            "open_events": sum(1 for e in c.events if e["status"] == "open")}


def _vol_ratio(m: StockMarket) -> float:
    hist = [b for b in m.history[-5:] if b.get("volume")]
    if not hist or m.t <= R.T_0930:
        return 0.0
    avg_min = sum(b["volume"] for b in hist) / len(hist) / 240.0
    mins = max(1.0, (min(m.t, R.T_1457) - R.T_0930) / 60.0)
    return round(m.volume / mins / max(1.0, avg_min), 2)


def _total_cap(eng: SimEngine, sym: str, last_c: int) -> Optional[float]:
    wm = getattr(eng, "l0", None)
    if wm is not None and sym in wm.index:
        return round(float(wm.total_shares[wm.index[sym]]) * last_c / 100.0, 0)
    return None


def quote(eng: SimEngine, sym: str, levels: int = 5) -> dict[str, Any]:
    m = eng.markets[sym]
    last = m.last_or_prev()
    pc = m.prev_close
    ind_p, ind_v, ind_imb = m.auction_indicative
    auction = m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "CLOSE_AUCTION")
    price = (ind_p if (auction and ind_p) else last)
    last_q = (m.tape[-1][2] if m.tape else 0) if m.is_us else (m.prints[-1][3] if m.prints else 0)
    fs = m.spec.float_shares
    div = 1 if m.is_us else 100
    radar = eng.regulator.deviation_radar(m)

    if auction:
        # 真实交易所集合竞价揭示规则：只揭示虚拟参考价与匹配量(买一/卖一)及未匹配剩余量(买二或卖二)，绝不揭示交叉盘口(买1>卖1)
        bids_out: list[dict[str, Any]] = []
        asks_out: list[dict[str, Any]] = []
        if ind_p is not None and ind_v > 0:
            v_match = max(1, ind_v // div)
            bids_out.append({"price": _p(ind_p), "vol": v_match, "n": 1})
            asks_out.append({"price": _p(ind_p), "vol": v_match, "n": 1})
            if ind_imb > 0:
                bids_out.append({"price": _p(ind_p), "vol": max(1, ind_imb // div), "n": 1})
            elif ind_imb < 0:
                asks_out.append({"price": _p(ind_p), "vol": max(1, (-ind_imb) // div), "n": 1})
            weibi = round(ind_imb / max(1, ind_v + abs(ind_imb)) * 100.0, 2)
            weicha = ind_imb // div
        else:
            weibi = 0.0
            weicha = 0
    else:
        bids = m.book.depth(BUY, levels)
        asks = m.book.depth(SELL, levels)
        sb = sum(q for _, q, _ in m.book.depth(BUY, 5))
        sa = sum(q for _, q, _ in m.book.depth(SELL, 5))
        bids_out = [{"price": _p(p), "vol": max(1, q // div) if q else 0, "n": n} for p, q, n in bids]
        asks_out = [{"price": _p(p), "vol": max(1, q // div) if q else 0, "n": n} for p, q, n in asks]
        weibi = round((sb - sa) / (sb + sa) * 100, 2) if sb + sa else 0.0
        weicha = (sb - sa) // div

    return {
        "symbol": sym, "code": m.spec.code, "name": m.spec.name, "board": m.spec.board,
        "board_cn": R.BOARD_CN[m.spec.board], "exchange": m.spec.exchange, "sector": m.spec.sector,
        "currency": m.spec.currency, "fx_rate": m.fx_rate, "t0": m.is_us,
        "price": _p(price), "prev_close": _p(pc), "open": _p(m.open), "high": _p(m.high), "low": _p(m.low),
        "change": round((price - pc) / 100.0, 2), "pct": round((price / pc - 1) * 100, 2),
        "up_limit": _p(m.up), "dn_limit": _p(m.dn),
        "volume": m.volume // div, "amount": round(m.amount, 2), "avg_price": round(m.vwap(), 3),
        "turnover": round(m.volume / fs * 100, 3) if fs else 0.0, "vol_ratio": _vol_ratio(m),
        "amplitude": round(((m.high or pc) - (m.low or pc)) / pc * 100, 2),
        "outer": m.outer // div, "inner": m.inner // div, "last_qty": last_q / div,
        "weibi": weibi, "weicha": weicha,
        "bids": bids_out,
        "asks": asks_out,
        "float_cap": round(fs * last / 100.0, 0), "float_shares": fs,
        "total_cap": _total_cap(eng, sym, last),
        "phase": m.phase, "phase_cn": R.PHASE_CN.get(m.phase, m.phase), "time": R.clock_str(m.t),
        "suspended": m.suspended, "sealed_up": m.sealed_up(), "sealed_dn": m.sealed_dn(),
        "auction": {"price": _p(ind_p), "vol": ind_v // div, "imbalance": ind_imb // div} if auction else None,
        "opened_board": m.opened_board, "lot": 1 if m.is_us else (200 if m.spec.board == "STAR" else 100),
        "order_types": R.allowed_order_types(m.spec.exchange),
        "surveillance": radar["tier"],
        "radar": radar,
    }


def stock_list(eng: SimEngine) -> list[dict[str, Any]]:
    out = []
    for sym, m in eng.markets.items():
        q = quote(eng, sym, 1)
        out.append({k: q[k] for k in ("symbol", "code", "name", "price", "change", "pct", "volume", "amount",
                                       "turnover", "vol_ratio", "high", "low", "open", "prev_close", "board", "board_cn",
                                       "exchange", "currency", "fx_rate", "t0",
                                       "sector", "amplitude", "suspended", "sealed_up", "sealed_dn")})
        out[-1]["surv_level"] = q["surveillance"]["level"]
        if q["auction"]:
            px_a = q["auction"]["price"] or q["price"]
            out[-1]["bid1"] = px_a
            out[-1]["ask1"] = px_a
        else:
            b, a = m.book.best_bid(), m.book.best_ask()
            out[-1]["bid1"] = _p(b)
            out[-1]["ask1"] = _p(a)
        r5 = m.ret_over(300.0)
        out[-1]["speed5"] = round(r5 * 100, 2)
    return out


def book_l2(eng: SimEngine, sym: str) -> dict[str, Any]:
    """十档 + 买一/卖一委托队列 (Level-2 style)."""
    m = eng.markets[sym]
    q = quote(eng, sym, 10)
    if q["auction"]:
        q["bid_queue"] = []
        q["ask_queue"] = []
        return q
    div = 1 if m.is_us else 100
    queues = {}
    for side, key in ((BUY, "bid_queue"), (SELL, "ask_queue")):
        p = m.book.best(side)
        lst = []
        if p is not None:
            for o in itertools.islice(m.book.levels[side][p], 50):
                lst.append({"vol": max(1, o.rem // div), "mine": o.owner == "U"})
        queues[key] = lst
    q.update(queues)
    return q


def ticks(eng: SimEngine, sym: str, n: int = 80) -> list[dict[str, Any]]:
    m = eng.markets[sym]
    if not m.is_us:
        return [{"time": R.clock_str(t), "price": _p(p), "vol": qty / 100,
                 "dir": "B" if net > 0 else ("S" if net < 0 else ""), "amt": cents / 100, "slot": slot}
                for slot, t, p, qty, net, cents in itertools.islice(reversed(m.prints), n)]
    div = 1 if m.is_us else 100
    out = []
    for rec in itertools.islice(reversed(m.tape), n):
        t, p, qty, side, _cls = rec
        out.append({"time": R.clock_str(t), "price": _p(p), "vol": max(1, qty // div),
                    "dir": "B" if side == BUY else ("S" if side == SELL else ""),
                    "amt": round(p / 100.0 * qty, 0)})
    return out


def minute(eng: SimEngine, sym: str) -> dict[str, Any]:
    m = eng.markets[sym]
    div = 1 if m.is_us else 100
    pts = []
    cum_v = 0
    cum_a = 0.0
    last = None
    upto = R.minute_index(m.t) if m.t >= R.T_0930 else (0 if m.open is not None else -1)
    if m.phase == "CLOSED":
        upto = 240
    for i in range(0, upto + 1):
        b = m.bars[i]
        if b is not None:
            cum_v += b["v"]
            cum_a += b["a"]
            last = b["c"]
        if last is None:
            continue
        pts.append({"i": i, "price": round(last / 100.0, 2),
                    "avg": round(cum_a / cum_v, 3) if cum_v else round(last / 100.0, 2),
                    "vol": (b["v"] // div) if b else 0, "amt": round(b["a"], 0) if b else 0.0})
    return {"symbol": sym, "prev_close": _p(m.prev_close), "up_limit": _p(m.up), "dn_limit": _p(m.dn),
            "points": pts}


MINUTE_PERIODS = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60}


def _minute_kline(eng: SimEngine, sym: str, step: int, limit: int) -> list[dict[str, Any]]:
    """Minute K lines from the simulated minute bars (past days: 1-minute closes; today: full OHLC)."""
    m = eng.markets[sym]
    out: list[dict[str, Any]] = []

    def labels(k: int) -> str:
        t = R.T_0930 + (k - 1) * 60 if k >= 1 else R.T_0930
        return R.clock_str(min(t + 60 * step - 60, R.DAY_END))[:5]

    def emit(date: str, pts: list[tuple[int, float, float, float, float, float, float]]) -> None:
        cur = None
        for k, o, h, l, c, v, a in pts:
            g = 0 if k == 0 else (k - 1) // step
            if cur is None or cur["_g"] != g:
                if cur is not None:
                    out.append(cur)
                cur = {"_g": g, "date": f"{date} {labels(min(240, (g + 1) * step))}", "open": o, "high": h,
                       "low": l, "close": c, "volume": v, "amount": a, "sim": True}
            else:
                cur["high"] = max(cur["high"], h)
                cur["low"] = min(cur["low"], l)
                cur["close"] = c
                cur["volume"] += v
                cur["amount"] += a
        if cur is not None:
            out.append(cur)
    for day in list(m.minute_hist):
        pts, prev = [], None
        for p in day["points"]:
            c = p["price"]
            o = prev if prev is not None else c
            pts.append((p["i"], o, max(o, c), min(o, c), c, p["vol"] * 100, p["amt"]))
            prev = c
        emit(day["date"], pts)
    pts = []
    for k, b in enumerate(m.bars):
        if b is not None:
            pts.append((k, b["o"] / 100, b["h"] / 100, b["l"] / 100, b["c"] / 100, b["v"], b["a"]))
    emit(m.date, pts)
    for b in out:
        b.pop("_g", None)
        for f in ("open", "high", "low", "close"):
            b[f] = round(b[f], 2)
        b["amount"] = round(b["amount"], 2)
    return out[-limit:]


def kline(eng: SimEngine, sym: str, limit: int = 300, period: str = "day") -> list[dict[str, Any]]:
    if period in MINUTE_PERIODS:
        return _minute_kline(eng, sym, MINUTE_PERIODS[period], limit)
    m = eng.markets[sym]
    bars = [dict(b) for b in m.history[-(limit if period == "day" else 100000):]]
    if m.open is not None and m.phase != "CLOSED" or (m.phase == "CLOSED" and m.open is not None and
                                                         (not bars or bars[-1]["date"] != m.date)):
        c = m.last_or_prev()
        bars.append({"date": m.date, "open": m.open / 100.0, "high": (m.high or c) / 100.0,
                     "low": (m.low or c) / 100.0, "close": c / 100.0, "volume": m.volume,
                     "amount": round(m.amount, 2), "sim": True, "live": True})
    if period in ("week", "month", "quarter", "year"):
        bars = _agg_bars(bars, period)[-limit:]
    return bars


def flow(eng: SimEngine, sym: str) -> dict[str, Any]:
    """资金流向：按单笔主动成交金额分级（超大单≥100万、大单20-100万、中单4-20万、小单<4万）.

    只用逐笔成交的金额和主动方向统计，和行情软件的口径一样，不包含任何账户身份。
    """
    m = eng.markets[sym]
    buckets = []
    names = {"super": "超大单", "large": "大单", "medium": "中单", "small": "小单"}
    for k in ("super", "large", "medium", "small"):
        b, s = m.flow[k]
        buckets.append({"key": k, "name": names[k], "buy": round(b, 0), "sell": round(s, 0), "net": round(b - s, 0)})
    main_net = buckets[0]["net"] + buckets[1]["net"]
    hist = [{"date": b["date"], "main_net": b.get("main_net", 0.0)} for b in m.history if b.get("sim")][-20:]
    return {"symbol": sym, "buckets": buckets, "main_net": main_net, "history": hist}


def chips(eng: SimEngine, sym: str) -> dict[str, Any]:
    """筹码分布：只用日K的量价与流通股本按换手衰减算法估算（见 chips.py），不读取真实持仓."""
    m = eng.markets[sym]
    bars = [b for b in m.history]
    if m.open is not None and (not bars or bars[-1]["date"] != m.date):
        c = m.last_or_prev()
        bars.append({"date": m.date, "open": m.open / 100.0, "high": (m.high or c) / 100.0,
                     "low": (m.low or c) / 100.0, "close": c / 100.0, "volume": m.volume, "amount": m.amount})
    key = (len(bars), bars[-1]["date"] if bars else "", round(bars[-1]["close"], 2) if bars else 0.0,
           bars[-1].get("volume", 0) if bars else 0)
    cache = eng.__dict__.setdefault("_chips_cache", {})
    hit = cache.get(sym)
    if hit is None or hit[0] != key:
        d = CH.build(bars, m.spec.float_shares, m.spec.board)
        cache[sym] = (key, d)
    else:
        d = hit[1]
    price = m.last_or_prev() / 100.0
    out = d.summary(price)
    out.update({"symbol": sym, "date": m.date, "price": round(price, 2)})
    return out


def profile(eng: SimEngine, sym: str) -> dict[str, Any]:
    """简况：公司与股东信息（公开信息口径）."""
    m = eng.markets[sym]
    sp = m.spec
    hp = sp.holders or getattr(eng, "holder_profiles", {}).get(sym) or {}
    if not hp and sp.board != "US":
        from .universe import load_f10
        hp = load_f10(sym)
        if hp:
            sp.holders = hp
    if eng.l0 is not None and sym in eng.l0.index and not hp.get("total_shares"):
        hp = dict(hp, total_shares=float(eng.l0.total_shares[eng.l0.index[sym]]))
    plans = [a for a in m.announcements if a.get("kind") in ("减持计划", "减持进展", "减持完成", "解禁")]
    return {
        "symbol": sym, "code": sp.code, "name": sp.name, "sector": sp.sector, "board_cn": R.BOARD_CN[sp.board],
        "exchange": sp.exchange, "float_shares": sp.float_shares,
        "total_shares": hp.get("total_shares"), "listing_date": hp.get("listing_date"),
        "ipo_price": hp.get("ipo_price"), "bps": hp.get("bps"), "eps": hp.get("eps"),
        "controller": hp.get("controller"), "holders_count": hp.get("holders_count"),
        "holders_count_date": hp.get("holders_count_date"),
        "top_float_holders": hp.get("top_float_holders", [])[:10],
        "source": hp.get("source"), "plans": list(reversed(plans))[:20],
    }


def minute5(eng: SimEngine, sym: str) -> dict[str, Any]:
    """五日分时：最近 4 个已收盘交易日 + 今日."""
    m = eng.markets[sym]
    days = [dict(d) for d in m.minute_hist][-4:]
    today = minute(eng, sym)
    days.append({"date": m.date, "prev_close": today["prev_close"], "points": today["points"]})
    return {"symbol": sym, "days": days}


def _agg_bars(bars: list[dict[str, Any]], period: str) -> list[dict[str, Any]]:
    import datetime as _dt
    out: list[dict[str, Any]] = []
    cur_key = None
    for b in bars:
        d = _dt.date.fromisoformat(b["date"])
        if period == "week":
            k = (d.isocalendar()[0], d.isocalendar()[1])
        elif period == "quarter":
            k = (d.year, (d.month - 1) // 3)
        elif period == "year":
            k = (d.year, 0)
        else:
            k = (d.year, d.month)
        if k != cur_key:
            out.append(dict(b))
            cur_key = k
        else:
            a = out[-1]
            a["high"] = max(a["high"], b["high"])
            a["low"] = min(a["low"], b["low"])
            a["close"] = b["close"]
            a["volume"] = a.get("volume", 0) + b.get("volume", 0)
            a["amount"] = a.get("amount", 0.0) + b.get("amount", 0.0)
            a["date"] = b["date"]
            a["sim"] = a.get("sim", False) or b.get("sim", False)
            a["live"] = b.get("live", False)
    return out


def account(eng: SimEngine) -> dict[str, Any]:
    u = eng.user
    prices_cny = {s: m.last_or_prev() / 100.0 * m.fx_rate for s, m in eng.markets.items()}
    pos = []
    mv = 0.0
    for s, h in u.holdings.items():
        if h.total <= 0 and h.sold_today == 0:
            continue
        m = eng.markets.get(s)
        if m is None:
            continue
        p_native = m.last_or_prev() / 100.0
        p_cny = prices_cny[s]
        val = h.total * p_cny
        mv += val
        cost_cny = h.avg_cost()
        cost_native = cost_cny / m.fx_rate if m.fx_rate else cost_cny
        pos.append({"symbol": s, "name": m.spec.name, "board": m.spec.board, "currency": m.spec.currency,
                    "fx_rate": m.fx_rate, "t0": m.is_us,
                    "total": h.total, "sellable": h.sellable,
                    "locked": h.new, "frozen": h.frozen, "cost": round(cost_native, 3), "price": p_native,
                    "value": round(val, 2), "pnl": round(val - h.cost, 2),
                    "pnl_pct": round((p_cny / cost_cny - 1) * 100, 2) if cost_cny else 0.0,
                    "today_pnl": round(val + h.net_cash_today - (h.total - h.bought_today + h.sold_today)
                                       * m.prev_close / 100.0 * m.fx_rate, 2)})
    equity = eng.prof.equity()
    stmt = eng.prof.statement
    return {"cash": round(u.cash, 2), "available": round(u.free_cash, 2), "frozen": round(u.frozen_cash, 2),
            "market_value": round(mv, 2), "equity": round(equity, 2), "initial": stmt.basis,
            "role": eng.active_role, "sequence": stmt.sequence,
            "today_pnl": round(equity - stmt.net_subscriptions - stmt.day_start, 2),
            "total_pnl": round(stmt.profit(equity), 2), "fees": round(u.fees_paid, 2), "positions": pos,
            "reg_level": eng.regulator.level_of("U")}


def orders(eng: SimEngine, today_only: bool = True) -> list[dict[str, Any]]:
    out = [o for o in eng.user_orders.values() if (not today_only or o["date"] == eng.date)]
    for o in out:
        m = eng.markets.get(o["symbol"])
        if m is not None and o["status"] in ("已报", "部成") and o["oid"] in m.book.orders:
            div = 1 if m.is_us else 100
            o["queue_ahead"] = m.book.queue_ahead(o["oid"]) // div
        else:
            o["queue_ahead"] = None
    return sorted(out, key=lambda x: x["oid"], reverse=True)


def regulation(eng: SimEngine) -> dict[str, Any]:
    reg = eng.regulator
    lvl = reg.level_of("U")
    restricted = [{"symbol": s, "name": eng.markets[s].spec.name if s in eng.markets else s, "until_day": d + 1}
                  for (o, s), d in reg.restrict.items() if o == "U" and d >= eng.day_index]
    return {
        "user": {"level": lvl, "measure": None if lvl < 0 else ["口头警示", "书面警示", "列为重点监控账户", "限制账户交易"][lvl],
                 "cases": [c for c in reg.cases if c["owner"] == "U"][-50:], "restricted": restricted},
        "announcements": list(reversed(reg.announcements))[:40],
        "alerts": list(reversed(list(reg.alerts)))[:60],
        "rules": rule_summary(),
    }


def rule_summary() -> list[dict[str, str]]:
    return [
        {"name": "虚假申报", "rule": "连续竞价多次在最优5档申报、剩余申报巨大(≥100万股或1000万元)且占同向5档≥30%，累计撤单≥50%"},
        {"name": "涨跌停价虚假申报", "rule": "涨跌停状态下以涨跌停价大额申报≥2次且撤单占比≥50%"},
        {"name": "拉抬打压", "rule": "任意3分钟主动成交呈趋势、成交≥30万股或300万元、占期间成交≥30%、股价涨跌≥2%(主板)/4%(双创)"},
        {"name": "维持涨跌停", "rule": "涨跌停价剩余申报巨大且占该价位≥30%，持续10分钟以上"},
        {"name": "集合竞价异常", "rule": "开盘/收盘集合竞价成交较大、占比≥30%且价格变动超阈值"},
        {"name": "程序化交易", "rule": "单账户每秒申报+撤单≥300笔或全日≥20000笔认定为高频交易"},
        {"name": "风险警示股票", "rule": "同一投资者当日累计买入单只风险警示股票不超过50万股（本人全部身份账户合并；只对ST股）"},
        {"name": "监管措施", "rule": "口头警示→书面警示→重点监控→限制账户交易（该股票3个交易日）；20个交易日内逐级升级为模拟设定"},
        {"name": "异常波动", "rule": "连续3个交易日收盘价涨跌幅偏离值累计达到±20%（主板）/±30%（创业板、科创板）/±12%（风险警示）：公司公告，交易所公布3日龙虎榜"},
        {"name": "严重异常波动", "rule": "10个交易日偏离值累计+100%/−50%、30个交易日+200%/−70%（主板另含10日内3次同向异常波动）：公司披露核查公告，无法披露的停牌核查"},
        {"name": "持股5%举牌", "rule": "本人全部账户合计持股达到总股本5%：3日内报告并公告，期间不得买卖；之后每触及5%刻度同样处理，每触及1%刻度次日公告（证券法第六十三条）"},
        {"name": "短线交易", "rule": "持股5%以上股东6个月内买入后卖出、卖出后买入，所得收益归公司（证券法第四十四条）"},
        {"name": "龙虎榜", "rule": "主板日收盘价偏离值±7%、振幅15%、换手率20%的前五只；创业板、科创板涨跌幅±15%、振幅30%、换手率30%的前五只：公布买卖金额最大的前五名席位"},
        {"name": "融资监控", "rule": "单只股票融资余额达到流通市值25%时次一交易日暂停融资买入，降至20%以下恢复"},
    ]


def news(eng: SimEngine, sym: Optional[str] = None) -> list[dict[str, Any]]:
    out = []
    for s, m in eng.markets.items():
        if sym and s != sym:
            continue
        for n in m.news:
            out.append({"symbol": s, "name": m.spec.name, "time": n["time"], "title": n["title"],
                        "impact": "利好" if n["jump"] > 0 else "利空", "date": m.date})
        for a in m.announcements:
            out.append({"symbol": s, "name": m.spec.name, "time": "盘前", "title": f"{a['kind']}公告：{a['detail']}",
                        "impact": "公告", "date": a.get("date", "")})
    return list(reversed(out))[:80]


def workbench(eng: SimEngine, active_symbol: Optional[str] = None) -> dict[str, Any]:
    return eng.role_mgr.workbench_snapshot(active_symbol)



# ---------------------------------------------------------------------------- whole market (v4)

SORT_KEYS = {"pct", "price", "change", "volume", "amount", "turnover", "vol_ratio", "amplitude", "speed",
             "float_cap", "total_cap", "code", "order"}


def _board_ok(row: dict[str, Any], board: str, eng: SimEngine) -> bool:
    b, ex = row.get("board"), row.get("exchange")
    if board in ("all", "", None):
        return b != "US"
    return {"sh": ex == "SH", "sz": ex == "SZ", "bj": b == "BSE", "cyb": b == "CHINEXT", "kcb": b == "STAR",
            "st": "ST" in str(row.get("name", "")).upper(), "us": b == "US",
            "watch": row["symbol"] in eng.watchlist,
            "hold": eng.user.holdings.get(row["symbol"]) is not None and eng.user.holdings[row["symbol"]].total > 0,
            }.get(board, True)


def _l1_row(eng: SimEngine, sym: str) -> dict[str, Any]:
    m = eng.markets[sym]
    row = next(r for r in stock_list_rows(eng, [sym]))
    row.update({"industry": m.spec.sector, "float_cap": round(m.spec.float_shares * m.last_or_prev() / 100.0, 0),
                "total_cap": None, "l1": True, "py": ""})
    wm = eng.l0
    if wm is not None and sym in wm.index:
        i = wm.index[sym]
        row["total_cap"] = round(float(wm.total_shares[i]) * m.last_or_prev() / 100.0, 0)
        row["py"] = wm.py[i]
        row["industry"] = wm.industries[int(wm.ind[i])]
    return row


def stock_list_rows(eng: SimEngine, syms: list[str]) -> list[dict[str, Any]]:
    out = []
    for sym in syms:
        m = eng.markets.get(sym)
        if m is None:
            continue
        q = quote(eng, sym, 1)
        r = {k: q[k] for k in ("symbol", "code", "name", "price", "change", "pct", "volume", "amount",
                               "turnover", "vol_ratio", "high", "low", "open", "prev_close", "board", "board_cn",
                               "exchange", "currency", "fx_rate", "t0", "sector", "amplitude", "suspended",
                               "sealed_up", "sealed_dn")}
        r["surv_level"] = q["surveillance"]["level"]
        if q["auction"]:
            px = q["auction"]["price"] or q["price"]
            r["bid1"] = r["ask1"] = px
        else:
            r["bid1"] = _p(m.book.best_bid())
            r["ask1"] = _p(m.book.best_ask())
        r["speed5"] = round(m.ret_over(300.0) * 100, 2)
        r["last_qty"] = q["last_qty"]
        out.append(r)
    return out


def _l0_rows(eng: SimEngine, idx: list[int], cols: dict[str, Any]) -> list[dict[str, Any]]:
    wm = eng.l0
    out = []
    auction = eng.t < R.T_0930
    for i in idx:
        sym = wm.syms[i]
        if sym in eng.markets:
            out.append(_l1_row(eng, sym))
            continue
        pc = float(wm.pc[i])
        last = float(wm.last[i])
        traded = wm.opened
        o, h, l = (None if (v != v) else round(float(v), 2) for v in (wm.open[i], wm.high[i], wm.low[i]))
        sealed = int(wm.sealed[i])
        board = wm.board[i]
        bid1 = round(last, 2)
        ask1 = None if sealed == 1 else round(last + 0.01, 2)
        if sealed == -1:
            bid1 = None
            ask1 = round(last, 2)
        out.append({
            "symbol": sym, "code": wm.codes[i], "name": wm.names[i],
            "price": round(last, 2), "change": round(last - pc, 2) if traded or auction else 0.0,
            "pct": round((last / pc - 1.0) * 100, 2),
            "volume": int(wm.vol[i] // 100), "amount": round(float(wm.amt[i]), 2),
            "turnover": round(float(cols["turnover"][i]), 3), "vol_ratio": round(float(cols["vol_ratio"][i]), 2),
            "high": h, "low": l, "open": o, "prev_close": round(pc, 2),
            "board": board, "board_cn": R.BOARD_CN.get(board, board), "exchange": wm.exchange[i],
            "currency": "CNY", "fx_rate": 1.0, "t0": False, "sector": wm.industries[int(wm.ind[i])],
            "amplitude": round(float(cols["amplitude"][i]), 2), "suspended": False,
            "sealed_up": sealed == 1, "sealed_dn": sealed == -1, "surv_level": 0,
            "bid1": bid1, "ask1": ask1, "speed5": round(float(cols["speed"][i]), 2),
            "industry": wm.industries[int(wm.ind[i])], "float_cap": round(float(cols["float_cap"][i]), 0),
            "total_cap": round(float(cols["total_cap"][i]), 0), "l1": False, "py": wm.py[i],
            "last_qty": int(wm.last_qty[i]),
        })
    return out


def market_table(eng: SimEngine, board: str = "all", sort: str = "pct", desc: bool = True,
                 offset: int = 0, limit: int = 100) -> dict[str, Any]:
    """报价表：全市场（沪深京 A 股）任意板块、任意列排序、分页."""
    import numpy as np
    wm = eng.l0
    sort = sort if sort in SORT_KEYS else "pct"
    limit = max(1, min(500, int(limit)))
    offset = max(0, int(offset))
    extra: list[str] = []
    if wm is None:
        rows = [r for r in stock_list_rows(eng, list(eng.markets)) if _board_ok(r, board, eng)]
        if sort == "order" and board == "watch":
            pos = {s: k for k, s in enumerate(eng.watchlist)}
            rows.sort(key=lambda r: pos.get(r["symbol"], 1e9))
        elif sort in ("order", "code"):
            rows.sort(key=lambda r: r["code"], reverse=desc and sort == "code")
        else:
            rows.sort(key=lambda r: (r.get(sort) or 0), reverse=desc)
        return {"total": len(rows), "offset": offset, "rows": rows[offset:offset + limit], "board": board,
                "sort": sort, "desc": desc}
    t = eng.t
    mi = R.minute_index(t) if t >= R.T_0930 else 0
    elapsed = max(0.0, (min(t, R.T_1500) - R.T_0930) / 60.0)
    cols = wm.columns(mi, elapsed)
    if board == "watch":
        idx = np.array([wm.index[s] for s in eng.watchlist if s in wm.index], dtype=int)
        extra = [s for s in eng.watchlist if s not in wm.index and s in eng.markets]
    elif board == "hold":
        held = [s for s, h in eng.user.holdings.items() if h.total > 0]
        idx = np.array([wm.index[s] for s in held if s in wm.index], dtype=int)
        extra = [s for s in held if s not in wm.index and s in eng.markets]
    elif board == "us":
        idx = np.array([], dtype=int)
        extra = [s for s, m in eng.markets.items() if m.is_us]
    else:
        idx = np.where(wm.board_mask(board))[0]
    if sort == "order" and board in ("watch", "hold"):
        order = idx                                  # the user's own order (自选股 / 持仓股)
    else:
        if sort in ("code", "order"):
            key = np.array([int(wm.codes[i]) if wm.codes[i].isdigit() else 0 for i in idx])
            desc = desc and sort == "code"
        else:
            key = np.nan_to_num(np.asarray(cols[sort], dtype=float)[idx], nan=-1e18)
        o = np.argsort(key, kind="stable")
        order = idx[o[::-1]] if desc else idx[o]
    total = int(len(order)) + len(extra)
    page = [int(i) for i in order[offset:offset + limit]]
    rows = _l0_rows(eng, page, cols)
    if extra and offset + limit > len(order):
        rows += [_l1_row(eng, s) for s in extra][max(0, offset - len(order)):offset + limit - len(order)]
    return {"total": total, "offset": offset, "rows": rows, "board": board, "sort": sort, "desc": desc}


def search(eng: SimEngine, q: str, limit: int = 10) -> list[dict[str, Any]]:
    """键盘精灵：代码 / 名称 / 拼音首字母."""
    q = (q or "").strip()
    if not q:
        return []
    qu = q.upper()
    hits: list[tuple[int, str, str, str, str, str]] = []
    wm = eng.l0
    seen = set()
    if wm is not None:
        for i, sym in enumerate(wm.syms):
            code, name, py = wm.codes[i], wm.names[i], wm.py[i]
            if code == q:
                r = 0
            elif code.startswith(q):
                r = 1
            elif py.startswith(qu):
                r = 2
            elif q in name:
                r = 3
            elif qu in py:
                r = 4
            else:
                continue
            hits.append((r, code, sym, code, name, py))
            seen.add(sym)
    for sym, m in eng.markets.items():
        if sym in seen:
            continue
        code, name = m.spec.code, m.spec.name
        if code.upper().startswith(qu) or q in name or sym.upper().endswith(qu):
            hits.append((1 if code.upper().startswith(qu) else 3, code, sym, code, name, ""))
    hits.sort(key=lambda h: (h[0], h[1]))
    out = []
    for r, _, sym, code, name, py in hits[:limit]:
        board = wm.board[wm.index[sym]] if (wm is not None and sym in wm.index) else eng.markets[sym].spec.board
        out.append({"symbol": sym, "code": code, "name": name, "py": py, "board_cn": R.BOARD_CN.get(board, board)})
    return out


def breadth(eng: SimEngine) -> dict[str, Any]:
    if eng.l0 is None:
        rows = stock_list(eng)
        up = sum(1 for r in rows if r["pct"] > 0)
        dn = sum(1 for r in rows if r["pct"] < 0)
        return {"up": up, "down": dn, "flat": len(rows) - up - dn, "limit_up": sum(r["sealed_up"] for r in rows),
                "limit_down": sum(r["sealed_dn"] for r in rows), "amount": sum(r["amount"] for r in rows),
                "total": len(rows)}
    return eng.l0.breadth()
