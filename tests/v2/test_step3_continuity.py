"""Step 3 invariants across saves, settlement, compressed quotes and day boundaries."""
import json

import pytest

from simcore import api, evidence, rules as R, views
from simcore.book import BUY, SELL, Fill
from simcore.engine import SimEngine
from simcore.retail import RetailPopulation

A = "sz000001"
B = "sz000721"


def opened(path=None, whole=False):
    e = SimEngine(seed=3, symbols=[A, B, "sh600519"], whole_market=whole,
                  state_file=path, load_state=False)
    e.jump_to_open(6)
    return e


def create(e, kind="CONDITIONAL", **fields):
    return api.call(e, "algo", {"action": "create", "kind": kind, "symbol": A,
                                "side": "BUY", "qty": 1000, **fields})


def test_intraday_checkpoint_matches_uninterrupted_market(tmp_path):
    path = tmp_path / "intraday.json"
    e = opened(path, whole=True)
    e.paused = True
    e.speed = 20
    e.ensure_l1("sz002415")
    e.release_l1("sz002415")
    m = e.markets[A]
    assert e.place_order(A, "BUY", "LIMIT", m.book.best_ask() / 100, 1000)["ok"]
    assert e.user.h(A).new > 0
    resting = e.place_order(A, "BUY", "LIMIT", (m.book.best_bid() - 4) / 100, 1000)
    assert resting["ok"]
    oid = resting["order"]["oid"]
    create(e, trigger=999, days=3)
    api.call(e, "sandbox", {"action": "enable"})
    api.call(e, "sandbox", {"action": "start", "symbol": B})
    api.call(e, "radar", {"symbol": B})
    e.save()
    restored = SimEngine(state_file=path)
    assert restored.t == e.t and restored.paused and restored.speed == 20
    assert restored.user.h(A).new == e.user.h(A).new and restored.user.h(A).sellable == 0
    assert restored.user.frozen_cash == e.user.frozen_cash > 0
    assert restored.user.statement is restored.prof.statement
    assert restored.prof.view.user is restored.user
    assert restored.prof.algos.eng is restored
    assert restored._dormant["sz002415"].eng is restored
    book = restored.markets[A].book
    assert book.orders[oid] is restored.user_agents[A].live[oid]
    assert any(x is book.orders[oid] for x in book.levels[BUY][book.orders[oid].price])
    assert views.account(restored) == views.account(e)
    assert api.call(restored, "statement", {}) == api.call(e, "statement", {})
    for x in (e, restored):
        assert x.cancel_order(oid)["ok"]
        assert x.user.frozen_cash == pytest.approx(0)
        x.step(12)
    assert views.status(restored) == views.status(e)
    assert restored._oid == e._oid
    for s in e.markets:
        assert views.book_l2(e, s) == views.book_l2(restored, s)
        assert views.ticks(e, s) == views.ticks(restored, s)
        before = next(a for a in e.markets[s].agents if isinstance(a, RetailPopulation))
        after = next(a for a in restored.markets[s].agents if isinstance(a, RetailPopulation))
        assert before.cash == after.cash and before.debt == after.debt
        assert before.old == after.old and before.new == after.new
        assert before.react == after.react and before.rng.getstate() == after.rng.getstate()


def test_legacy_migrates_once_and_bad_state_is_not_overwritten(tmp_path):
    path = tmp_path / "state.json"
    legacy = {"version": 2, "date": "2030-01-07", "day_index": 10, "profiles": {
        "main_force": {"cash": 789000, "holdings": {A: {"old": 100, "cost": 1200}}}}}
    path.write_text(json.dumps(legacy), encoding="utf-8")
    e = SimEngine(state_file=path, whole_market=False, symbols=[A])
    assert e.day_index == 11 and e.user.h(A).sellable == 100
    assert api.call(e, "statement", {})["migrated"] and e.user.cash == 789000
    e.save()
    copy = SimEngine(state_file=path)
    assert copy.day_index == 11 and copy.date == e.date and copy.t == e.t
    for bad in ('{"version":77}', '{"version":3,'):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            SimEngine(state_file=path)
        assert path.read_text(encoding="utf-8") == bad


def test_statement_uses_actual_fill_fees_and_keeps_closed_positions():
    e = opened(whole=True)
    m = e.markets[A]
    # The opening book follows the simulated date, so wait (seconds) for a touch whose front order is
    # smaller than 1000 shares: a 1000-share buy then fills against at least two resting orders.
    for _ in range(300):
        ask = m.book.best_ask()
        front = m.book.levels[SELL][ask][0].rem if ask is not None else 10 ** 9
        if front < 1000 and m.book.depth_qty(SELL, 5) >= 1000:
            break
        e.step(1.0)
    limit = m.book.depth(SELL, 5)[-1][0]
    cash = e.user.cash
    order = e.place_order(A, "BUY", "LIMIT", limit / 100, 1000)["order"]
    fills = e.prof.fills
    assert len(fills) > 1 and order["filled"] == 1000
    statement = api.call(e, "statement", {})
    assert {r["oid"] for r in statement["entries"]} == {order["oid"]}
    assert [r["fee"] for r in reversed(statement["entries"])] == [f["fee"] for f in fills]
    assert sum(f["fee"] for f in fills) == pytest.approx(e.user.fees_paid)
    assert e.user.fees_paid < 6  # one minimum commission, plus transfer fees
    assert sum(r["net"] for r in statement["entries"]) == pytest.approx(e.user.cash - cash)
    assert views.account(e)["positions"][0]["today_pnl"] == statement["pnl"]
    e.user.roll_day()
    e.user.settle_sell(A, 1000, 12.50, 10)
    report = api.call(e, "statement", {"section": "performance"})
    assert "entries" not in report
    assert report["symbols"][0]["held"] == 0
    assert report["symbols"][0]["realized"] == report["pnl"] == round(e.user.cash - cash, 2)


def test_net_equity_debt_transfers_flows_and_role_isolation(tmp_path):
    e = opened(tmp_path / "roles.json")
    assert e.select_role("main_force", tier=1)["ok"]
    initial = e.prof.equity()
    assert initial < e.user.cash
    assert initial == views.account(e)["initial"]
    assert e.derivatives.borrow_margin(50_000)["ok"]
    assert e.derivatives.repay_margin(30_000)["ok"]
    assert e.derivatives.allocate_sleeve("repo", 75_000)["ok"]
    assert e.funding.borrow_peizi(90_000)["ok"]
    assert e.funding.repay_debt(50_000)["ok"]
    assert views.account(e)["total_pnl"] == e.prof.summary()["pnl"] == 0
    assert api.call(e, "statement", {})["drawdown_pct"] == 0
    assert e.select_role("public_fund", quick_deploy=True)["ok"]
    e.user.post_cash(500_000, "产品申购", flow=True)
    e.user.post_cash(-100_000, "产品赎回", flow=True)
    e.user.post_cash(-250, "利息")
    r = api.call(e, "statement", {})
    assert r["net_flow"] == 400_000 and r["pnl"] == -250
    assert views.account(e)["today_pnl"] == e.prof.summary()["pnl"] == -250
    assert not any(x["kind"] == "配资借入" for x in r["entries"])
    e.save()
    e2 = SimEngine(state_file=e.state_file)
    assert api.call(e2, "statement", {}) == r
    e2.select_role("main_force")
    ledger = api.call(e2, "statement", {"section": "ledger"})
    assert "points" not in ledger and len(ledger["entries"]) == 5
    assert e2.prof.equity() == pytest.approx(initial)


def test_tape_keeps_real_prices_volume_and_notional_separate():
    e = SimEngine(symbols=[A], whole_market=False, state_file=None)
    m = e.markets[A]
    assert m.print_rate == evidence.PRINTS_PER_MIN[A]
    for t, p, qty, side in [(R.T_0925, 1100, 100, 0), (R.T_0925, 1100, 200, 0),
                            (R.T_0930, 1102, 250, BUY), (R.T_0930 + 1, 1101, 100, SELL),
                            (R.T_0930 + 20, 1103, 100, SELL)]:
        m.t = t
        # Use the public recording path with no mock settlements.
        from simcore.book import Order
        buy = Order(1, "R1", "R", BUY, p, qty, t)
        sell = Order(2, "R2", "R", SELL, p, qty, t)
        m._record_trade(Fill(p, qty, buy, sell, side, t))
    rows = views.ticks(e, A)
    assert len(rows) == 3 and m.n_trades == 5
    assert rows[1]["price"] == 11.01 and rows[1]["dir"] == "B" and rows[1]["vol"] == 3.5
    assert rows[-1]["dir"] == "" and rows[-1]["vol"] == 3
    assert sum(x["amt"] for x in rows) == pytest.approx(m.amount)
    assert sum(x["vol"] * 100 for x in rows) == m.volume
    by_price = api.call(e, "price_volume", {"symbol": A})
    assert [x["p"] for x in by_price] == [11.03, 11.02, 11.01, 11.0]
    assert sum(x["v"] for x in by_price) * 100 == m.volume


def test_forced_sale_never_forgives_debt_or_spends_frozen_cash():
    e = opened()
    r = next(a for a in e.markets[A].agents if isinstance(a, RetailPopulation))
    r.old[0], r.new[0] = 100, 0
    r.debt[0], r.cash[0], r.fcash[0], r.margin[0] = 2000, 600, 500, 1
    r.settle_sell("R0", A, 100, 10, 5)
    assert r.cash[0] == 500 and r.debt[0] == 905 and r.margin[0]
    assert r.cash[0] - r.debt[0] == 600 - 2000 + 995


def test_multi_day_algos_remain_live_after_fast_forward_and_new_clock(tmp_path):
    e = opened(tmp_path / "algos.json", whole=True)
    create(e, "PAIRS", symbol_b=B, entry=99, days=2)
    timed = create(e, at="9:31", days=2)
    e._focus.clear()
    e.start_fast_forward(e.t + 1)
    assert {A, B} <= e.markets.keys() and "sh600519" in e._dormant
    e.save()
    restored = SimEngine(state_file=e.state_file)
    restored.cancel_fast_forward()
    assert "sh600519" in restored.markets
    book = restored.prof.algos
    book._last_eval = R.DAY_END - 1
    book.end_of_day()
    restored.day_index += 1
    restored.run_until(R.T_0930 + 63)
    task = book.tasks[timed["id"]]
    assert task["status"] == "已完成" and len(task["children"]) == 1
    assert task["params"]["at"] == "09:31"


def test_invalid_triggers_do_not_create_tasks():
    e = opened()
    for fields in ({"at": "12:30"}, {"at": "25:00"}, {"trigger": 0}, {"trigger": "nan"},
                   {"trigger": 10, "pct": 1}, {"pct": 1, "op": "??"}, {"at": "14:57"}):
        with pytest.raises(ValueError):
            create(e, **fields)
    with pytest.raises(ValueError):
        create(e, "TWAP", slices=0)
    assert not e.prof.algos.tasks


def test_day_end_releases_orders_but_keeps_margin_and_t1(tmp_path):
    e = opened(tmp_path / "overnight.json")
    desk = e.derivatives
    assert desk.trade_future("IF", "BUY", 1)["ok"]
    assert desk.trade_option(A, "PUT", 1, -1, days=2)["ok"]
    assert desk.short_sell(B, 100)["ok"]
    locked = desk.locked_margin()
    assert locked > 0
    e.user.settle_buy(A, 100, 10, 5, 0)
    e.t = R.DAY_END
    e._end_day()
    resumed = SimEngine(state_file=e.state_file)
    assert resumed.user.frozen_cash == pytest.approx(locked)
    assert resumed.user.h(A).sellable == 100
    resumed.next_day()
    assert resumed.user.frozen_cash == pytest.approx(locked)
    assert not resumed.derivatives.cover_short(B, -1)["ok"]
    assert resumed.derivatives.cover_short(B, 100)["ok"]
    assert resumed.user.frozen_cash == pytest.approx(resumed.derivatives.locked_margin())


def test_oco_rechecks_when_t1_lifts_and_invalid_parameters_are_rejected():
    e = opened()
    m = e.markets[A]
    e.user.settle_buy(A, 1000, 10, 5, 0)
    t = create(e, "OCO", take=10, stop=9, days=3)
    e.prof.algos.step()
    task = e.prof.algos.tasks[t["id"]]
    assert task["status"] == "等待触发" and not task["children"]
    e.prof.algos.end_of_day()
    e.user.roll_day()
    e.day_index += 1
    e.prof.algos.step()
    assert len(task["children"]) == 1
    assert m.book.best_bid()
    for kind, fields in (("GRID", {"anchor": 100, "lower": 110}), ("POV", {"rate": 80}),
                         ("ICEBERG", {"price": 10, "display": 10}), ("TWAP", {"minutes": -2}),
                         ("CONDITIONAL", {"trigger": 1, "side": "oops"})):
        with pytest.raises(ValueError):
            create(e, kind, **fields)


def test_http_statement_and_explicit_save(tmp_path):
    from fastapi.testclient import TestClient
    from simcore.server import create_app

    path = tmp_path / "http.json"
    e = opened(path)
    e.derivatives.borrow_margin(1250)
    with TestClient(create_app(e, run_loop=False)) as c:
        r = c.get("/api/x/statement?section=ledger").json()
        assert r["entries"][0]["net"] == 1250 and "points" not in r
        assert c.get("/api/x/statement?section=bad").status_code == 400
        assert c.get("/api/x/algo?role=missing").status_code == 400
        assert c.post("/api/control", json={"action": "save"}).json()["t"] == e.t
        assert SimEngine(state_file=path).derivatives.margin_loan == 1250
