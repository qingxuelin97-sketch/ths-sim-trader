"""Shared method dispatcher for the newer endpoints.

The HTTP server exposes it as GET/POST /api/x/{method}; the browser build (Pyodide
worker) calls the same function, so every method works in both versions.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from . import rules as R

if TYPE_CHECKING:
    from .engine import SimEngine


def _sym(eng: "SimEngine", raw: Optional[str], promote: bool = True) -> Optional[str]:
    if not raw:
        return None
    s = R.normalize_symbol(str(raw))
    if s not in eng.markets and promote:
        if eng.ensure_l1(s) is None:
            raise ValueError("该股票不在模拟股票池中")
    return s


def profiles(eng: "SimEngine") -> dict[str, Any]:
    from .roles import ROLES
    opened = {rid: p.summary() for rid, p in eng.profiles.items()}
    catalog = []
    for rid, meta in ROLES.items():
        catalog.append({"role_id": rid, "name": meta["name"], "short": meta["short"], "badge": meta["badge"],
                        "accent": meta["accent"], "tiers": [{"tier": t["tier"], "name": t["name"], "label": t["label"],
                                                             "capital": t["capital"]} for t in meta["tiers"]],
                        "opened": opened.get(rid)})
    total = sum(p["equity"] for p in opened.values())
    return {"active": eng.active_role, "accounts": list(opened.values()), "catalog": catalog,
            "person_equity": round(total, 2)}


def disclosures(eng: "SimEngine") -> dict[str, Any]:
    reg = eng.regulator
    held: set[str] = set()
    for p in eng.profiles.values():
        for s, h in p.account.holdings.items():
            if h.total > 0 and not R.is_us_symbol(s):
                held.add(s)
    stakes = []
    for s in sorted(held):
        if s not in eng.markets:
            continue
        info = reg.stake_info(s)
        info.update({"symbol": s, "name": eng.markets[s].spec.name})
        stakes.append(info)
    stakes.sort(key=lambda x: -x["ratio_pct"])
    return {"items": list(reversed(reg.disclosures[-100:])), "stakes": stakes}


def announcements(eng: "SimEngine", symbol: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
    out = [a for a in eng.regulator.announcements if symbol is None or a.get("symbol") == symbol]
    return [{k: v for k, v in a.items() if not k.startswith("_")} for a in reversed(out[-limit:])]


def _account(eng: "SimEngine", a: dict[str, Any]):
    role = a.get("role")
    prof = eng.profiles.get(role) if role else eng.prof
    if prof is None:
        raise ValueError("该身份尚未开户")
    return prof


def call(eng: "SimEngine", method: str, a: dict[str, Any]) -> Any:
    if method == "arena":
        return eng.get_arena().command(eng, a)
    if method == "agent":
        from .model_tools import request
        return request(eng, a)
    if method == "risk":
        prof = _account(eng, a)
        g = prof.get_guard()
        action = str(a.get("action", "status"))
        if action == "config":
            return g.configure(a)
        if action == "stop":
            return g.emergency_stop()
        if action == "reset":
            return g.reset()
        return g.snapshot()
    if method == "stress":
        from .stress import run
        shocks = a.get("shocks")
        if isinstance(shocks, str):
            shocks = [float(x) / 100 for x in shocks.split(",") if x.strip()]
        elif isinstance(shocks, list):
            shocks = [float(x) / 100 for x in shocks]
        if shocks and not all(-0.5 <= x <= 0.5 for x in shocks):
            raise ValueError("冲击幅度应在 -50% 至 50% 之间")
        return run(eng, _account(eng, a), shocks or None)
    if method in ("journal", "tca", "compliance", "audit", "export"):
        from . import reports
        prof = _account(eng, a)
        if method == "journal":
            return reports.journal(eng, prof)
        if method == "tca":
            return reports.tca(eng, prof)
        if method == "compliance":
            return reports.compliance(eng, prof)
        if method == "audit":
            return reports.audit(prof, a.get("kind") or None, a.get("symbol") or None, int(a.get("limit", 500)))
        return reports.export(eng, prof, str(a.get("kind", "fills")))
    if method in ("trainer", "alerts"):
        if a.get("role") and a.get("role") != eng.active_role:
            raise ValueError("身份已切换，请刷新后再操作")
        if method == "trainer":
            from .training import query
        else:
            from .price_alerts import query
        return query(eng, a)
    if method in ("research", "backtest", "portfolio_backtest", "screener", "pairs", "correlation", "rrg"):
        from .research import query
        return query(eng, a.get("action", "catalog") if method == "research" else method, a)
    if method in ("order_preview", "signals"):
        from .execution import preview
        sym = _sym(eng, a.get("symbol"), promote=False)
        if sym not in eng.markets:
            raise ValueError("等待该标的盘口就绪")
        if method == "order_preview":
            return preview(eng, eng.markets[sym], a)
        return eng.quant_sys.decisions(sym, a.get("sid"))
    if method == "desk_list":
        from .execution import desk_list
        return desk_list(eng, a.get("board", "watch"), int(a.get("offset", 0)))
    if method == "career":
        # 董事会与考核：机构考核、季度目标、成就称号、随机事件（每个身份账户各一套）
        prof = eng.profiles.get(a["role"]) if a.get("role") else eng.prof
        if prof is None:
            raise ValueError("该身份尚未开户")
        c = prof.get_career()
        act = a.get("action", "status")
        if act == "pace":
            r = c.set_pace(str(a.get("pace", "")))
            if not r.get("ok"):
                raise ValueError(r["err"])
        elif act == "events":
            c.events_on = str(a.get("on", "1")).lower() not in ("0", "false", "off")
        elif act == "respond":
            r = c.respond(str(a.get("id", "")), str(a.get("choice", "")))
            if not r.get("ok"):
                raise ValueError(r["err"])
        elif act == "rehire":
            if c.status != "dismissed":
                raise ValueError("你仍在任，无需重新入职")
            r = eng.select_role(prof.role_id, tier=0, reset=True)
            if not r.get("ok"):
                raise ValueError(r.get("err", "重新入职失败"))
            c = eng.profiles[prof.role_id].get_career()
        elif act == "read":
            c.inbox = []
        elif act != "status":
            raise ValueError(f"未知操作 {act}")
        return c.snapshot()
    if method == "control":
        # 上市公司控制权：临时提案、请求/自行召集临时股东会、征集投票权、要约收购
        book = eng.get_control()
        act = a.get("action", "status")
        sym = _sym(eng, a.get("symbol"), promote=False) if a.get("symbol") else None
        if act == "status":
            if sym:
                book.company(sym)
            return book.snapshot(sym)
        if not sym:
            raise ValueError("请指定股票")
        seats = int(a.get("seats", 3) or 3)
        if act == "propose":
            r = book.propose(sym, str(a.get("meeting", "")), seats)
        elif act == "request_egm":
            r = book.request_egm(sym, seats)
        elif act == "self_convene":
            r = book.self_convene(sym, seats)
        elif act == "solicit":
            r = book.solicit(sym, str(a.get("meeting", "")))
        elif act == "tender":
            r = book.tender(sym, float(a.get("pct", 0.05)), float(a.get("price", 0)))
        else:
            raise ValueError(f"未知操作 {act}")
        if not r.get("ok"):
            raise ValueError(r["err"])
        return book.snapshot(sym)
    if method == "rulecard":
        from . import rulecards as RC
        return RC.build(eng, a.get("role") or None, _sym(eng, a.get("symbol")))
    if method == "statement":
        return eng.prof.statement.report(eng.prof, a.get("section", "all"))
    if method == "price_volume":
        sym = _sym(eng, a.get("symbol"))
        if not sym:
            raise ValueError("请填写证券代码")
        market = eng.markets[sym]
        unit = 1 if market.is_us else 100
        return [{"p": price / 100, "v": sum(row) / unit, "b": row[1] / unit, "s": row[-1] / unit}
                for price, row in sorted(market.price_volume.items(), reverse=True)]
    if method == "profiles":
        return profiles(eng)
    if method == "role_switch":
        tier = a.get("tier")
        r = eng.select_role(str(a.get("role_id", "")), None if tier in (None, "") else int(tier),
                            a.get("custom_cash"), bool(a.get("quick_deploy", False)), bool(a.get("reset", False)))
        if not r.get("ok"):
            raise ValueError(r.get("err", "切换身份失败"))
        return r
    if method == "lhb":
        return eng.regulator.lhb(a.get("date") or None)
    if method == "disclosures":
        return disclosures(eng)
    if method == "stake":
        s = _sym(eng, a.get("symbol"))
        return eng.regulator.stake_info(s) if s else None
    if method == "announcements":
        s = _sym(eng, a.get("symbol"), promote=False) if a.get("symbol") else None
        return announcements(eng, s, int(a.get("limit") or 100))
    if method == "orders_all":
        out = []
        for p in eng.profiles.values():
            for o in p.orders.values():
                if a.get("all") or o["date"] == eng.date:
                    out.append(dict(o, role=p.role_id))
        out.sort(key=lambda o: (o["date"], o["time"]), reverse=True)
        return out
    if method == "mainforce":
        mf = getattr(eng, "mainforce", None)
        if mf is None:
            raise ValueError("未知接口: mainforce")
        return mf.public_view(_sym(eng, a.get("symbol"), promote=False) if a.get("symbol") else None)
    if method == "sandbox":
        mf = getattr(eng, "mainforce", None)
        if mf is None:
            raise ValueError("未知接口: sandbox")
        return mf.sandbox(a)
    if method == "radar":
        from . import radar as RD
        s = _sym(eng, a.get("symbol"))
        if not s or R.is_us_symbol(s):
            raise ValueError("盘口雷达只支持 A 股")
        return RD.orderflow(eng, s)
    if method == "hunter":
        from . import radar as RD
        return RD.hunter(eng, int(a.get("limit") or 50))
    if method == "algo":
        from .algos import KINDS
        prof = eng.profiles.get(a["role"]) if a.get("role") else eng.prof
        if prof is None:
            raise ValueError("该身份尚未开户")
        book = prof.algos
        act = str(a.get("action", "list"))
        if act == "create":
            return book.create(str(a.get("kind", "")), a)
        if act == "cancel":
            return book.cancel(str(a.get("id", "")))
        return {"tasks": book.list(), "kinds": KINDS}
    if method == "smart_size":
        from .algos import smart_size
        return smart_size(eng, eng.prof, a)
    if method == "live":
        lv = getattr(eng, "live", None)
        if lv is None:
            raise ValueError("未知接口: live")
        return lv.call(a)
    raise ValueError(f"未知接口: {method}")
