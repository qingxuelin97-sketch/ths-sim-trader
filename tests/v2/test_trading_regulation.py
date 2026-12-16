"""User trading (T+1, order types) and the surveillance layer."""
from types import SimpleNamespace

import pytest

from simcore import evidence as ev
from simcore import rules as R
from simcore.agents import Agent, RetailPopulation
from simcore.book import BUY, SELL


def test_user_t_plus_one(engine_factory):
    eng = engine_factory(["sz000001"])
    eng.run_until(R.T_0930 + 600)
    m = eng.markets["sz000001"]
    ask = m.book.best_ask()
    r = eng.place_order("000001", "BUY", "LIMIT", ask / 100.0, 1000)
    assert r["ok"], r
    eng.run_until(eng.t + 120)
    h = eng.user.h("sz000001")
    assert h.total > 0 and h.sellable == 0                 # bought today → locked
    r = eng.place_order("000001", "SELL", "LIMIT", m.book.best_bid() / 100.0, 100)
    assert not r["ok"] and "可卖" in r["err"]
    eng.next_day()
    eng.run_until(R.T_0930 + 60)
    assert eng.user.h("sz000001").sellable == h.total       # T+1 unlocks
    r = eng.place_order("000001", "SELL", "LIMIT", m.book.best_bid() / 100.0, 100)
    assert r["ok"], r


def test_order_type_rules(engine_factory):
    eng = engine_factory(["sz000001"], cash=5e8)
    # market orders are not accepted in the call auction
    r = eng.place_order("000001", "BUY", "CP_BEST", None, 100)
    assert not r["ok"] and "集合竞价" in r["err"]
    eng.run_until(R.T_0930 + 300)
    # FOK: all-or-nothing against what is available inside the protective cage (SZSE)
    m0 = eng.markets["sz000001"]
    _, hi = R.price_cage(BUY, m0.spec.board, m0.book.best_bid(), m0.book.best_ask(), m0.last, m0.prev_close)
    avail = m0.book.available_to(BUY, min(hi, m0.up))
    if avail < 900_000:
        r = eng.place_order("000001", "BUY", "FOK", None, (avail // 100 + 1) * 100)
        assert r["ok"] and r["order"]["filled"] == 0
    r = eng.place_order("000001", "BUY", "FOK", None, 1000)
    assert r["ok"] and r["order"]["filled"] == 1000
    # SSE-only order type rejected on SZSE
    r = eng.place_order("000001", "BUY", "B5_TL", None, 100)
    assert not r["ok"]
    # limit price outside the daily limits is rejected
    m = eng.markets["sz000001"]
    r = eng.place_order("000001", "BUY", "LIMIT", (m.up + 1) / 100.0, 100)
    assert not r["ok"] and "涨跌停" in r["err"]
    # SZSE: a buy limit above the 2% cage is held (暂存), not rejected; a deep bid is just passive
    hi_px = min(m.up, int(m.book.best_ask() * 1.05))
    r = eng.place_order("000001", "BUY", "LIMIT", hi_px / 100.0, 100)
    assert r["ok"] and r["order"]["status"] == "暂存"
    r = eng.place_order("000001", "BUY", "LIMIT", m.dn / 100.0, 100)
    assert r["ok"] and r["order"]["status"] == "已报"


def test_spoofing_is_flagged_and_escalates_to_restriction(engine_factory):
    eng = engine_factory(["sz000001"], cash=1.2e9)
    m = eng.markets["sz000001"]

    def burst():
        for _ in range(3):
            bid = m.book.best_bid()
            oids = []
            # enough 100万股 orders to hold ≥30% of the bid side's best 5 levels
            n = min(9, int(m.book.depth_qty(BUY, 5) * 0.5 / 1_000_000) + 1)
            for _ in range(n):
                r = eng.place_order("000001", "BUY", "LIMIT", bid / 100.0, 1_000_000)
                if not r["ok"]:
                    return r
                oids.append(r["order"]["oid"])
            eng.run_until(eng.t + 15)
            for oid in oids:
                eng.cancel_order(oid)
            eng.run_until(eng.t + 5)
        return None

    eng.run_until(R.T_0930 + 600)
    burst()
    cases = [c for c in eng.regulator.cases if c["owner"] == "U"]
    assert [c["kind"] for c in cases] == ["虚假申报"]          # one burst → one case (repeats folded in)
    assert cases[0]["measure"] == "口头警示"
    # repeated later the same day → escalation, eventually 限制账户交易
    for k in range(1, 4):
        eng.run_until(R.T_0930 + 600 + k * 1900)
        burst()
    levels = [c["level"] for c in eng.regulator.cases if c["owner"] == "U"]
    assert levels == [0, 1, 2, 3], levels
    r = eng.place_order("000001", "BUY", "LIMIT", m.book.best_bid() / 100.0, 100)
    assert not r["ok"] and "限制交易" in r["err"]


def test_pump_is_flagged(engine_factory):
    eng = engine_factory(["sz000721"], cash=5e8)
    eng.run_until(R.T_0930 + 1200)
    m = eng.markets["sz000721"]
    t_end = eng.t + 170
    while eng.t < t_end and not any(c["owner"] == "U" for c in eng.regulator.cases):
        ask = m.book.best_ask()
        if ask is None:
            break
        _, hi = R.price_cage(BUY, m.spec.board, m.book.best_bid(), ask, m.last, m.prev_close)
        eng.place_order("000721", "BUY", "LIMIT", min(hi, m.up) / 100.0, 200_000)
        eng.run_until(eng.t + 10)
    kinds = [c["kind"] for c in eng.regulator.cases if c["owner"] == "U"]
    assert "拉抬股价" in kinds, kinds


def test_st_daily_buy_cap():
    from simcore.regulation import Regulator
    eng = SimpleNamespace(day_index=0)
    reg = Regulator(eng)
    m = SimpleNamespace(sym="sz000000", spec=SimpleNamespace(board="ST"), phase="CONTINUOUS", t=1000.0)
    assert reg.pre_trade(m, "U", "U", BUY, 400_000) is None
    reg._m("U", m.sym).st_buy_today = 400_000
    assert "50万股" in reg.pre_trade(m, "U", "U", BUY, 200_000)


def test_abnormal_volatility_announcement():
    from simcore.regulation import Regulator
    eng = SimpleNamespace(day_index=0)
    reg = Regulator(eng)
    ann = None
    pc = 1000
    for d in range(3):
        last = int(pc * 1.08)
        m = SimpleNamespace(sym="sz000721", prev_close=pc, last_or_prev=lambda v=last: v,
                            spec=SimpleNamespace(board="MAIN", name="测试"), date=f"2026-12-{17 + d}")
        eng.day_index = d
        ann = reg.end_of_day(m, 0.0)
        pc = last
    assert ann is not None and ann["kind"] == "异常波动"


@pytest.mark.parametrize("sym", ["sz000001", "sh600797"])
def test_counterparties_are_finite_and_t1(engine_factory, sym):
    eng = engine_factory([sym], seed=11)
    m = eng.markets[sym]
    eng.run_until(R.T_1457 - 60)
    retail = next(a for a in m.agents if isinstance(a, RetailPopulation))
    # retail: only shares bought before today can be sold → nobody below zero, today's buys locked
    assert min(retail.old) >= 0 and min(retail.new) >= 0
    assert all(retail.frz[i] <= retail.old[i] for i in range(retail.n))
    assert min(retail.cash) > -1.0
    assert sum(retail.new) > 0                           # retail bought today and is now locked
    for a in m.agents:
        if type(a) is RetailPopulation or a.cls == "U":
            continue
        h = a.acct.h(sym)
        assert a.acct.cash > -1.0, a.aid
        assert h.old >= 0 and h.new >= 0 and h.frozen <= h.old, a.aid
    eng.run_until(R.DAY_END)
    assert sum(retail.new) == 0 and all(retail.frz[i] == 0 for i in range(0, retail.n, 97))


def test_api_smoke():
    from fastapi.testclient import TestClient
    from simcore.engine import SimEngine
    from simcore.server import create_app
    eng = SimEngine(state_file=None, load_state=False, symbols=["sz000001", "sh600519"], seed=3)
    eng.run_until(R.T_0930 + 120)
    app = create_app(eng, run_loop=False)
    with TestClient(app) as c:
        assert c.get("/api/status").json()["phase"] == "CONTINUOUS"
        rows = c.get("/api/stocks").json()
        assert {r["symbol"] for r in rows} == {"sz000001", "sh600519"}
        q = c.get("/api/book/sz000001").json()
        assert len(q["bids"]) == 10 and q["asks"][0]["price"] > q["bids"][0]["price"]
        mi = c.get("/api/minute/sz000001").json()
        assert mi["points"] and mi["points"][-1]["i"] >= 1
        assert c.get("/api/kline/sh600519").json()[-1]["live"]
        r = c.post("/api/order", json={"symbol": "000001", "side": "BUY", "type": "LIMIT",
                                       "price": q["bids"][2]["price"], "qty": 500})
        assert r.status_code == 200, r.json()
        oid = r.json()["order"]["oid"]
        assert any(o["oid"] == oid for o in c.get("/api/orders").json())
        assert c.post("/api/cancel", json={"oid": oid}).status_code == 200
        assert c.post("/api/order", json={"symbol": "000001", "side": "SELL", "type": "LIMIT",
                                          "price": 11.0, "qty": 100}).status_code == 400
        f = c.get("/api/flow/sz000001").json()
        assert len(f["buckets"]) == 4 and "main_net" in f
        # 没有上帝视角：接口里看不到对手方身份、资金、持仓或对手方监管案例
        assert "participants" not in f and "counterparties" not in f and "targets" not in f
        assert all("cls" not in t for t in c.get("/api/ticks/sz000001").json())
        reg = c.get("/api/regulation").json()
        assert reg["rules"] and "market_cases" not in reg
        ch = c.get("/api/chips/sz000001").json()
        assert 0 <= ch["profit_ratio"] <= 100 and ch["bins"] and ch["cost_90"][0] <= ch["avg_cost"] <= ch["cost_90"][1]
        assert c.get("/api/kline/sh600519?period=week").json()[-1]["live"]
        assert c.get("/api/kline/sh600519?period=month&limit=12").json()[-1]["live"]
        assert c.get("/api/minute5/sz000001").json()["days"][-1]["points"]
        assert c.get("/api/profile/sz000001").json()["name"] == "平安银行"
        with c.websocket_connect("/ws") as ws:
            ws.send_text('{"sub": "sh600519"}')
