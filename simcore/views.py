"""JSON views of the engine state (used by the HTTP/WebSocket API and tests)."""
from __future__ import annotations

import itertools
import math
from typing import Any, Optional

from . import rules as R
from .agents import HotMoney, Institution, QuantAlpha, QuantMM, RetailPopulation
from .book import BUY, SELL
from .engine import SimEngine
from .market import CLASS_CN, StockMarket


def _p(c: Optional[int]) -> Optional[float]:
    return None if c is None else round(c / 100.0, 2)


def status(eng: SimEngine) -> dict[str, Any]:
    ph = R.phase(eng.t)
    return {
        "date": eng.date, "day_index": eng.day_index, "time": R.clock_str(eng.t), "t": eng.t,
        "phase": ph, "phase_cn": R.PHASE_CN.get(ph, ph), "speed": eng.speed, "paused": eng.paused,
        "auto_next_day": eng.auto_next_day,
        "indices": [{"symbol": i["symbol"], "name": i["name"], "last": round(i["last"], 2),
                     "prev_close": round(i["prev_close"], 2), "change": round(i["last"] - i["prev_close"], 2),
                     "pct": round((i["last"] / i["prev_close"] - 1) * 100, 2)} for i in eng.index_state],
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
    bids = m.book.depth(BUY, levels)
    asks = m.book.depth(SELL, levels)
    sb = sum(q for _, q, _ in m.book.depth(BUY, 5))
    sa = sum(q for _, q, _ in m.book.depth(SELL, 5))
    last = m.last_or_prev()
    pc = m.prev_close
    ind_p, ind_v, ind_imb = m.auction_indicative
    auction = m.phase in ("OPEN_AUCTION", "OPEN_AUCTION_NC", "CLOSE_AUCTION")
    price = (ind_p if (auction and ind_p) else last)
    last_q = 0
    for rec in itertools.islice(reversed(m.tape), 1):
        last_q = rec[2]
    fs = m.spec.float_shares
    return {
        "symbol": sym, "code": m.spec.code, "name": m.spec.name, "board": m.spec.board,
        "board_cn": R.BOARD_CN[m.spec.board], "exchange": m.spec.exchange, "sector": m.spec.sector,
        "price": _p(price), "prev_close": _p(pc), "open": _p(m.open), "high": _p(m.high), "low": _p(m.low),
        "change": round((price - pc) / 100.0, 2), "pct": round((price / pc - 1) * 100, 2),
        "up_limit": _p(m.up), "dn_limit": _p(m.dn),
        "volume": m.volume // 100, "amount": round(m.amount, 2), "avg_price": round(m.vwap(), 3),
        "turnover": round(m.volume / fs * 100, 3) if fs else 0.0, "vol_ratio": _vol_ratio(m),
        "amplitude": round(((m.high or pc) - (m.low or pc)) / pc * 100, 2),
        "outer": m.outer // 100, "inner": m.inner // 100, "last_qty": last_q // 100,
        "weibi": round((sb - sa) / (sb + sa) * 100, 2) if sb + sa else 0.0, "weicha": (sb - sa) // 100,
        "bids": [{"price": _p(p), "vol": q // 100, "n": n} for p, q, n in bids],
        "asks": [{"price": _p(p), "vol": q // 100, "n": n} for p, q, n in asks],
        "float_cap": round(fs * last / 100.0, 0), "float_shares": fs,
        "phase": m.phase, "phase_cn": R.PHASE_CN.get(m.phase, m.phase), "time": R.clock_str(m.t),
        "suspended": m.suspended, "sealed_up": m.sealed_up(), "sealed_dn": m.sealed_dn(),
        "auction": {"price": _p(ind_p), "vol": ind_v // 100, "imbalance": ind_imb // 100} if auction else None,
        "opened_board": m.opened_board, "lot": 200 if m.spec.board == "STAR" else 100,
        "order_types": R.allowed_order_types(m.spec.exchange),
    }


def stock_list(eng: SimEngine) -> list[dict[str, Any]]:
    out = []
    for sym, m in eng.markets.items():
        q = quote(eng, sym, 1)
        out.append({k: q[k] for k in ("symbol", "code", "name", "price", "change", "pct", "volume", "amount",
                                       "turnover", "vol_ratio", "high", "low", "open", "prev_close", "board_cn",
                                       "sector", "amplitude", "suspended", "sealed_up", "sealed_dn")})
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
    queues = {}
    for side, key in ((BUY, "bid_queue"), (SELL, "ask_queue")):
        p = m.book.best(side)
        lst = []
        if p is not None:
            for o in itertools.islice(m.book.levels[side][p], 50):
                lst.append({"vol": max(1, o.rem // 100), "mine": o.owner == "U"})
        queues[key] = lst
    q.update(queues)
    return q


def ticks(eng: SimEngine, sym: str, n: int = 80) -> list[dict[str, Any]]:
    m = eng.markets[sym]
    out = []
    for rec in itertools.islice(reversed(m.tape), n):
        t, p, qty, side, cls = rec
        out.append({"time": R.clock_str(t), "price": _p(p), "vol": max(1, qty // 100),
                    "dir": "B" if side == BUY else ("S" if side == SELL else ""),
                    "cls": cls if cls in CLASS_CN else "", "amt": round(p / 100.0 * qty, 0)})
    return out


def minute(eng: SimEngine, sym: str) -> dict[str, Any]:
    m = eng.markets[sym]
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
                    "vol": (b["v"] // 100) if b else 0, "amt": round(b["a"], 0) if b else 0.0})
    return {"symbol": sym, "prev_close": _p(m.prev_close), "up_limit": _p(m.up), "dn_limit": _p(m.dn),
            "points": pts}


def kline(eng: SimEngine, sym: str, limit: int = 300) -> list[dict[str, Any]]:
    m = eng.markets[sym]
    bars = [dict(b) for b in m.history[-limit:]]
    if m.open is not None and m.phase != "CLOSED" or (m.phase == "CLOSED" and m.open is not None and
                                                         (not bars or bars[-1]["date"] != m.date)):
        c = m.last_or_prev()
        bars.append({"date": m.date, "open": m.open / 100.0, "high": (m.high or c) / 100.0,
                     "low": (m.low or c) / 100.0, "close": c / 100.0, "volume": m.volume,
                     "amount": round(m.amount, 2), "sim": True, "live": True})
    return bars


def flow(eng: SimEngine, sym: str) -> dict[str, Any]:
    """资金流向（按单笔主动成交金额分级）+ 参与者结构 + 对手盘容量."""
    m = eng.markets[sym]
    buckets = []
    names = {"super": "超大单", "large": "大单", "medium": "中单", "small": "小单"}
    for k in ("super", "large", "medium", "small"):
        b, s = m.flow[k]
        buckets.append({"key": k, "name": names[k], "buy": round(b, 0), "sell": round(s, 0), "net": round(b - s, 0)})
    shares = m.participant_shares()
    parts = []
    for c in ("R", "Q", "I", "H", "U"):
        parts.append({"cls": c, "name": CLASS_CN[c], "share": round(shares.get(c, 0.0) * 100, 1),
                      "amount": round(m.class_amt[c], 0)})
    return {"symbol": sym, "buckets": buckets, "participants": parts, "counterparties": counterparties(eng, sym),
            "targets": dict(zip("RQIH", [round(x * 100) for x in m.calib["shares_target"]]))}


def counterparties(eng: SimEngine, sym: str) -> list[dict[str, Any]]:
    m = eng.markets[sym]
    P = m.mid_c() / 100.0
    reg = eng.regulator
    out = []
    for a in m.agents:
        if isinstance(a, RetailPopulation):
            n = a.n
            holders = sum(1 for i in range(0, n, max(1, n // 2000)) if a.old[i] + a.new[i] > 0)
            sample = len(range(0, n, max(1, n // 2000)))
            old = sum(a.old)
            new = sum(a.new)
            cash = sum(a.cash)
            out.append({"id": "散户群体", "cls": "R", "accounts": n, "holders_pct": round(holders / sample * 100, 1),
                        "sellable_shares": old, "locked_today": new, "cash": round(cash, 0),
                        "note": f"今日买入 {new // 100} 手锁定（T+1），可卖 {old // 100} 手",
                        "activity": dict(a.activity_log)})
        elif isinstance(a, (QuantMM, QuantAlpha)):
            h = a.acct.h(sym)
            inv = h.old + h.new
            out.append({"id": f"量化{a.aid.split('.')[0]}", "cls": "Q", "role": "做市" if isinstance(a, QuantMM) else "短线",
                        "inventory_pct": round(inv / max(1, a.base_inv) * 100, 0),
                        "cash": round(a.acct.free_cash, 0), "level": reg.level_of(a.aid),
                        "restricted": a.restricted,
                        "note": f"底仓 {a.base_inv // 100} 手，当前 {inv // 100} 手，可卖 {h.sellable // 100} 手"})
        elif isinstance(a, Institution):
            p = a.parent
            out.append({"id": f"机构{a.aid.split('.')[0]}", "cls": "I", "cash": round(a.acct.free_cash, 0),
                        "holding": a.acct.h(sym).total,
                        "parent": None if p is None else {
                            "side": "买" if p["side"] == BUY else "卖", "qty": p["qty"] // 100,
                            "done": p["done"] // 100, "reason": p["reason"]},
                        "level": reg.level_of(a.aid), "restricted": a.restricted})
        elif isinstance(a, HotMoney):
            cap = a.acct.cash + a.acct.h(sym).total * P
            out.append({"id": f"游资{a.aid.split('.')[0]}", "cls": "H", "state": a.state, "cash": round(a.acct.free_cash, 0),
                        "capital": round(cap, 0), "holding": a.acct.h(sym).total,
                        "used_pct": round((1 - a.acct.free_cash / max(1.0, cap)) * 100, 0),
                        "level": reg.level_of(a.aid), "restricted": a.restricted, "caution": a.caution})
    return out


def account(eng: SimEngine) -> dict[str, Any]:
    u = eng.user
    prices = {s: m.last_or_prev() / 100.0 for s, m in eng.markets.items()}
    pos = []
    mv = 0.0
    for s, h in u.holdings.items():
        if h.total <= 0 and h.sold_today == 0:
            continue
        m = eng.markets.get(s)
        if m is None:
            continue
        p = prices[s]
        val = h.total * p
        mv += val
        cost = h.avg_cost()
        pos.append({"symbol": s, "name": m.spec.name, "total": h.total, "sellable": h.sellable,
                    "locked": h.new, "frozen": h.frozen, "cost": round(cost, 3), "price": p,
                    "value": round(val, 2), "pnl": round(val - h.cost, 2),
                    "pnl_pct": round((p / cost - 1) * 100, 2) if cost else 0.0,
                    "today_pnl": round(h.total * (p - m.prev_close / 100.0), 2)})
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
            o["queue_ahead"] = m.book.queue_ahead(o["oid"]) // 100
        else:
            o["queue_ahead"] = None
    return sorted(out, key=lambda x: x["oid"], reverse=True)


def regulation(eng: SimEngine) -> dict[str, Any]:
    reg = eng.regulator
    lvl = reg.level_of("U")
    restricted = [{"symbol": s, "name": eng.markets[s].spec.name if s in eng.markets else s, "until_day": d + 1}
                  for (o, s), d in reg.restrict.items() if o == "U" and d >= eng.day_index]
    names = {"Q": "量化", "H": "游资", "I": "机构", "U": "本账户"}
    market_cases = []
    for c in reg.cases[-120:]:
        if c["owner"] == "U":
            continue
        x = dict(c)
        x["owner"] = f"{names.get(c['owner_cls'], c['owner_cls'])}席位{c['owner'].split('.')[0][1:]}"
        market_cases.append(x)
    return {
        "user": {"level": lvl, "measure": None if lvl < 0 else ["口头警示", "书面警示", "列为重点监控账户", "限制账户交易"][lvl],
                 "cases": [c for c in reg.cases if c["owner"] == "U"][-50:], "restricted": restricted},
        "market_cases": list(reversed(market_cases))[:60],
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
        {"name": "个股异常波动", "rule": "3日收盘价偏离值累计±20%(主板/ST)/±30%(双创)公告；严重异常波动停牌核查"},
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
