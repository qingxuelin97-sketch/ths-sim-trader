"""Regression cases for the workstation, liquidity and strategy attribution."""
import pytest

from simcore import api, views
from simcore.book import BUY, SELL, LimitOrderBook, Order
from simcore.engine import SimEngine

SYM = "sz000001"


def opened(path=None):
    e = SimEngine(seed=3, symbols=[SYM, "sz000721", "sh600519"], state_file=path, load_state=False)
    e.jump_to_open(6)
    return e


def test_estimate_matches_immediate_execution_and_is_read_only():
    e = opened()
    m = e.markets[SYM]
    px = m.book.best_ask() / 100
    snap = (e._oid, m.book.version, e.user.free_cash, len(e.user_orders), e.user.fees_paid)
    args = dict(symbol=SYM, side="BUY", qty=1000, price=px)
    est = api.call(e, "order_preview", args)
    assert snap == (e._oid, m.book.version, e.user.free_cash, len(e.user_orders), e.user.fees_paid)
    actual = e.place_order(SYM, "BUY", "LIMIT", px, 1000)["order"]
    assert actual["filled"] == est["available"] == 1000
    assert est["fees"] == pytest.approx(e.user.fees_paid)
    assert est["notional"] == actual["amount"]
    assert est["slippage"] == 0
    with pytest.raises(ValueError, match="可卖"):
        api.call(e, "order_preview", {**args, "side": "SELL"})
    with pytest.raises(ValueError):
        api.call(e, "order_preview", {**args, "price": "NaN"})


def test_multi_level_estimate_and_fok_exclude_own_orders():
    e = opened()
    m = e.markets[SYM]
    book = m.book = LimitOrderBook()
    px = m.last_or_prev()
    for i, (owner, price, qty) in enumerate(((e.user.aid, px, 800), ("R3", px, 100), ("R4", px+1, 200))):
        book.rest(Order(10+i, owner, "R", SELL, price, qty, m.t))
    assert book.available_to(BUY, px+1, exclude_owner=e.user.aid) == 300
    a = {"symbol":SYM, "side":"BUY", "price":(px+1)/100, "qty":400}
    est = api.call(e, "order_preview", a)
    assert est["available"] == 300 and est["levels"] == 2 and est["slippage"] > 0
    assert api.call(e, "order_preview", {**a, "type":"FOK"})["available"] == 0
    result = e.place_order(SYM, "BUY", "FOK", None, 400)
    assert result["ok"] and result["order"]["filled"] == 0
    assert book.qty_at(SELL, px) == 900 and book.qty_at(SELL, px+1) == 200
    assert e.user.frozen_cash == pytest.approx(0)


def test_running_strategy_cannot_exit_or_cancel_manual_orders():
    e = opened()
    m = e.markets[SYM]
    q = e.quant_sys
    st = next(iter(q.strategies.values()))
    p = (m.book.best_bid()-5)/100
    a = e.place_order(SYM, "BUY", "LIMIT", p, 100)["order"]
    b = e.place_order(SYM, "BUY", "LIMIT", p, 100, strategy=st.sid)["order"]
    assert b["filled"] == 0 and SYM not in st.entry_prices and st.trades == 0
    assert SYM in q._occupied()
    e.user.settle_buy(SYM, 1000, 1, 0, 0)
    e.user.roll_day()
    q.toggle(st.sid, True)
    q.step(1)
    assert not any(x["side"]=="卖出" for x in e.user_orders.values())
    assert not q.kill("invalid", flatten=True)["ok"]
    res = q.kill(st.sid, flatten=True)
    assert res["cancelled"] == 1 and res["flattened"] == 0
    assert b["status"] == "已撤" and a["status"] == "已报"


def test_fill_costs_strategy_stats_and_restart(tmp_path):
    e = opened(tmp_path / "sim.json")
    st = next(iter(e.quant_sys.strategies.values()))
    px = e.markets[SYM].book.best_ask()/100
    result = e.place_order(SYM, "BUY", "LIMIT", px, 1000, strategy=st.sid)
    assert result["ok"] and st.lots[SYM]["qty"] == 1000
    assert st.entry_prices[SYM] == pytest.approx(px+e.user.fees_paid/1000)
    assert st.trades == 0
    e.save()
    restored = SimEngine(state_file=e.state_file)
    q = restored.quant_sys
    st = q.strategies[st.sid]
    restored.user.roll_day()
    for n in (400,600):
        m = restored.markets[SYM]
        result = restored.place_order(SYM, "SELL", "LIMIT", (m.book.best_bid()-2)/100, n, strategy=st.sid)
        assert result["order"]["filled"] == n
        assert st.trades == (1 if n == 600 else 0)
    assert st.realized_pnl == pytest.approx(restored.user.realized_pnl)
    assert SYM not in st.lots
    assert st.wins == int(st.realized_pnl > 0)
    st.last_eval_t = 12000
    q.end_of_day()
    assert st.last_eval_t < 0


def test_monitor_has_no_trade_side_effects_and_parameter_updates_are_atomic():
    e = opened()
    q = e.quant_sys
    st = next(iter(q.strategies.values()))
    before = q.snapshot()
    before_active = set(e.markets)
    for _ in range(4):
        result = api.call(e, "signals", {"symbol": SYM})
        assert len(result["rows"]) == len(q.strategies)
        assert result["rows"][0]["score"] == round(q._score(st, q._factors(e.markets[SYM])),4)
        assert api.call(e, "desk_list", {"board":"all"})["total"] >= 5000
    assert set(e.markets) == before_active
    assert q.snapshot() == before and not e.user_orders
    budget = st.budget_pct
    assert not q.update_params(st.sid, {"budget_pct":5, "entry_threshold":float("nan")})["ok"]
    assert st.budget_pct == budget
    assert not e.quant_action("toggle", {"sid":st.sid,"role":"market_maker","run":True})["ok"]
    assert q.update_params(st.sid, {"budget_pct":6, "max_positions":4})["ok"]
    assert st.budget_pct == 6
