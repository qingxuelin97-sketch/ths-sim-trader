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
        "usd_cny": R.USD_CNY_FX,
        "indices": [{"symbol": i["symbol"], "name": i["name"], "last": round(i["last"], 2),
                     "prev_close": round(i["prev_close"], 2), "change": round(i["last"] - i["prev_close"], 2),
                     "pct": round((i["last"] / i["prev_close"] - 1) * 100, 2),
                     "market": "US" if R.is_us_symbol(i["symbol"]) else "CN"} for i in eng.index_state],
    }


def _vol_ratio(m: StockMarket) -> float:
    hist = [b for b in m.history[-5:] if b.get("volume")]
    if not hist or m.t <= R.T_0930:
        return 0.0
    avg_min = sum(b["volume"] for b in hist) / len(hist) / 240.0
    mins = max(1.0, (min(m.t, R.T_1457) - R.T_0930) / 60.0)
    return round(m.volume / mins / max(1.0, avg_min), 2)


def quote(eng: SimEngine, sym: str, levels: int = 5) -> dict[str, Any]:
    m = eng.markets[sym]
    last = m.last_or_prev()
    pc = m.prev_close
    ind_p, ind_v, ind_imb = m.auction_indicative
    auction = m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "CLOSE_AUCTION")
    price = (ind_p if (auction and ind_p) else last)
    last_q = 0
    for rec in itertools.islice(reversed(m.tape), 1):
        last_q = rec[2]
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
        "outer": m.outer // div, "inner": m.inner // div, "last_qty": last_q // div,
        "weibi": weibi, "weicha": weicha,
        "bids": bids_out,
        "asks": asks_out,
        "float_cap": round(fs * last / 100.0, 0), "float_shares": fs,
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


def kline(eng: SimEngine, sym: str, limit: int = 300, period: str = "day") -> list[dict[str, Any]]:
    m = eng.markets[sym]
    bars = [dict(b) for b in m.history[-(limit if period == "day" else 100000):]]
    if m.open is not None and m.phase != "CLOSED" or (m.phase == "CLOSED" and m.open is not None and
                                                         (not bars or bars[-1]["date"] != m.date)):
        c = m.last_or_prev()
        bars.append({"date": m.date, "open": m.open / 100.0, "high": (m.high or c) / 100.0,
                     "low": (m.low or c) / 100.0, "close": c / 100.0, "volume": m.volume,
                     "amount": round(m.amount, 2), "sim": True, "live": True})
    if period in ("week", "month"):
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
        k = (d.isocalendar()[0], d.isocalendar()[1]) if period == "week" else (d.year, d.month)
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
                    "today_pnl": round(h.total * (p_native - m.prev_close / 100.0) * m.fx_rate, 2)})
    equity = u.cash + mv
    return {"cash": round(u.cash, 2), "available": round(u.free_cash, 2), "frozen": round(u.frozen_cash, 2),
            "market_value": round(mv, 2), "equity": round(equity, 2), "initial": eng.user_initial,
            "total_pnl": round(equity - eng.user_initial, 2), "fees": round(u.fees_paid, 2), "positions": pos,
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
        {"name": "风险警示股票", "rule": "单账户当日累计买入不超过50万股"},
        {"name": "监管措施", "rule": "20个交易日内逐级：口头警示→书面警示→重点监控→限制账户交易(该股票3个交易日)"},
        {"name": "个股五级动态监管", "rule": "Lv.1 异动公告 → Lv.2 重点监控小黑屋(暂停融资/降阈值) → Lv.3 问询澄清 → Lv.4 强制停牌1~3日 → Lv.5 单户限买30万股"},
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

