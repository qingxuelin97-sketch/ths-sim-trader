"""In-simulation alerts. No network delivery, no trading side effects."""
from __future__ import annotations

from . import rules as R
from .research import flag, number

RANGES = {
    "PRICE_GTE": (0.01, 1e8), "PRICE_LTE": (0.01, 1e8),
    "CHANGE_PCT_GTE": (-100, 10000), "CHANGE_PCT_LTE": (-100, 10000),
    "OBI_L5_GTE": (-1, 1), "OBI_L5_LTE": (-1, 1),
    "LIMIT_UP_SEAL": None, "LIMIT_DOWN_SEAL": None,
}


def _observe(eng, sym, metric):
    m = eng.markets.get(sym)
    if m is not None:
        if m.suspended or m._phase_accepts():
            return None
        if metric.startswith("OBI"):
            return m.imbalance(5, credible=False) if m.book.best_bid() or m.book.best_ask() else None
        if metric == "LIMIT_UP_SEAL":
            return int(m.sealed_up())
        if metric == "LIMIT_DOWN_SEAL":
            return int(m.sealed_dn())
        last, prev = m.last_or_prev() / 100, m.prev_close / 100
    else:
        wm = eng.l0
        if wm is None or sym not in wm.index or not wm.opened or metric.startswith("OBI"):
            return None
        i = wm.index[sym]
        if metric == "LIMIT_UP_SEAL":
            return int(wm.sealed[i] == 1)
        if metric == "LIMIT_DOWN_SEAL":
            return int(wm.sealed[i] == -1)
        last, prev = float(wm.last[i]), float(wm.pc[i])
    return last if metric.startswith("PRICE") else round((last / prev - 1) * 100, 6)


def evaluate(eng, prof):
    if R.phase(eng.t) != "CONTINUOUS":
        return
    clock = eng.day_index * R.DAY_END + eng.t
    for r in prof.alert_rules.values():
        if not r["active"] or clock < r["check_at"]:
            continue
        r["check_at"] = clock + 1
        obs = _observe(eng, r["symbol"], r["metric"])
        if obs is None:
            continue
        hit = obs <= r["threshold"] if r["metric"].endswith("LTE") else obs >= r["threshold"]
        if not hit:
            r["inside"] = False
            continue
        if r["inside"] or clock < r["next_allowed"]:
            continue
        r["inside"] = True
        r["next_allowed"] = clock + r["cooldown_sec"]
        r["active"] = not r["one_shot"]
        r["count"] += 1
        event = {"type": "market_alert", "id": r["id"], "date": eng.date, "time": R.clock_str(eng.t),
                 "metric": r["metric"], "symbol": r["symbol"], "name": _name(eng, r["symbol"]),
                 "threshold": r["threshold"],
                 "observed": round(obs, 6), "role": prof.role_id, "occurrence": r["count"]}
        prof.alert_history = ((prof.alert_history or []) + [event])[-200:]
        prof.events.append(event)


def public(r):
    return {k: v for k, v in r.items() if k not in ("inside", "check_at", "next_allowed")}


def _name(eng, sym):
    m = eng.markets.get(sym)
    if m is not None:
        return m.spec.name
    wm = eng.l0
    if wm is not None and sym in wm.index:
        return wm.names[wm.index[sym]]
    return sym


def _shown(eng, r):
    """Rule as listed: plus the stock name and the value the rule is watching now."""
    now = _observe(eng, r["symbol"], r["metric"])
    return dict(public(r), name=_name(eng, r["symbol"]), current=None if now is None else round(now, 4))


def _check_depth(eng, rules, sym):
    if sym not in eng.markets:
        raise ValueError("五档提醒需要已进入完整撮合的股票")
    tracked = {x["symbol"] for x in rules.values() if x["active"] and x["metric"].startswith("OBI")}
    if len(tracked | {sym}) > 8:
        raise ValueError("最多同时跟踪 8 只股票的五档盘口")


def query(eng, args):
    prof = eng.prof
    action = str(args.get("action", "list")).lower()
    rules = prof.alert_rules or {}
    if action in ("list", "status"):
        return {"role": prof.role_id, "metrics": list(RANGES), "rules": [_shown(eng, r) for r in rules.values()]}
    if action == "history":
        return {"role": prof.role_id, "events": list(reversed(prof.alert_history or []))}
    if action == "create":
        if len(rules) >= 100:
            raise ValueError("每个身份最多保留 100 条提醒")
        sym = R.normalize_symbol(str(args.get("symbol", "")))
        if not eng.in_market(sym):
            raise ValueError("标的不在模拟市场中")
        metric = str(args.get("metric", "")).upper()
        if metric not in RANGES:
            raise ValueError("未知的提醒条件")
        bounds = RANGES[metric]
        threshold = number(args, "threshold", None, *bounds) if bounds else 1
        once = flag(args, "one_shot", True)
        cooldown = number(args, "cooldown_sec", 60, 0, R.DAY_END, integer=True)
        if metric.endswith("SEAL") and R.is_us_symbol(sym):
            raise ValueError("封板提醒仅支持 A 股")
        if metric.startswith("OBI"):
            _check_depth(eng, rules, sym)
        prof.alert_seq += 1
        key = f"{prof.owner}-{prof.alert_seq}"
        rules[key] = {"id": key, "symbol": sym, "metric": metric, "threshold": threshold,
                      "one_shot": once, "cooldown_sec": cooldown, "active": True,
                      "count": 0, "inside": False, "next_allowed": 0, "check_at": 0}
        prof.alert_rules = rules
        return _shown(eng, rules[key])
    if action == "clear_triggered":
        prof.alert_rules = {k: r for k, r in rules.items() if r["active"]}
        return {"cleared": len(rules) - len(prof.alert_rules)}
    key = str(args.get("id", ""))
    if key not in rules:
        raise ValueError("提醒不存在或不属于当前身份")
    if action == "delete":
        del rules[key]
        return {"deleted": key}
    if action == "rearm":
        r = rules[key]
        if r["metric"].startswith("OBI"):
            _check_depth(eng, rules, r["symbol"])
        r.update(active=True, inside=False, next_allowed=0, check_at=0)
        return _shown(eng, r)
    raise ValueError("未知的提醒操作")
