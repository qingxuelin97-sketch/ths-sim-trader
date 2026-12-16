"""Offline diagnostics (god view) — for tools/ and tests only, never served by the API.

真实交易者看不到对手方的身份、资金和持仓，所以这些信息不通过接口暴露。
"""
from __future__ import annotations

from typing import Any

from .agents import HotMoney, Institution, QuantAlpha, QuantMM
from .retail import RetailPopulation
from .book import BUY
from .engine import SimEngine
from .market import CLASS_CN


def participant_shares(eng: SimEngine, sym: str) -> dict[str, Any]:
    m = eng.markets[sym]
    sh = m.participant_shares()
    return {CLASS_CN[c]: round(v * 100, 1) for c, v in sh.items()}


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


