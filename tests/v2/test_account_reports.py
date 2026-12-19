"""Account reports: fill details, round-trip journal, cost analysis, conduct report, audit log, CSV."""
import json

from simcore import api, rules as R
from simcore.engine import SimEngine

A = "sz000001"


def engine(path=None):
    e = SimEngine(state_file=path, load_state=False, seed=11, symbols=[A, "sh600519"], whole_market=False)
    e.game_events = False
    return e


def test_fill_details_auction_taker_and_fee_parts():
    e = engine()
    m = e.markets[A]
    assert R.phase(e.t) == "OPEN_AUCTION"
    r = e.place_order(A, "BUY", "LIMIT", m.up / 100, 200)            # crosses in the opening auction
    assert r["ok"] and r["order"]["arrival"] > 0
    e.jump_to_open(3)
    auction = [f for f in e.prof.fills if f["oid"] == r["order"]["oid"]]
    assert auction and all(f["liq"] == "auction" for f in auction)
    ask = m.book.best_ask() / 100
    r2 = e.place_order(A, "BUY", "LIMIT", ask, 300)
    taker = [f for f in e.prof.fills if f["oid"] == r2["order"]["oid"]]
    assert taker and taker[0]["liq"] == "taker"
    for f in e.prof.fills:
        assert abs(f["commission"] + f["stamp"] + f["transfer"] - f["fee"]) < 0.011
        assert f["stamp"] == 0.0                                       # stamp duty is on sales only


def test_journal_tca_compliance_audit_and_export():
    e = engine()
    e.jump_to_open(5)
    m = e.markets[A]
    buy = e.place_order(A, "BUY", "LIMIT", m.book.best_ask() / 100, 1000)
    assert buy["ok"]
    rest = e.place_order(A, "BUY", "LIMIT", round(m.book.best_bid() / 100 - 0.1, 2), 500)
    e.cancel_order(rest["order"]["oid"])
    bad = e.place_order(A, "SELL", "LIMIT", m.book.best_bid() / 100, 1000)    # T+1: rejected
    assert not bad["ok"]
    e.step(2)
    e.next_day()
    e.jump_to_open(5)
    sold = e.place_order(A, "SELL", "LIMIT", e.markets[A].book.best_bid() / 100, 1000)
    assert sold["ok"]
    e.step(5)
    j = api.call(e, "journal", {})
    assert j["stats"]["rounds"] == 1 and j["rounds"][0]["qty"] == 1000 and j["rounds"][0]["days"] == 1
    assert abs(j["rounds"][0]["gross"] - j["rounds"][0]["fees"] - j["rounds"][0]["net"]) < 0.02
    t = api.call(e, "tca", {})
    assert t["fills"] >= 2 and t["slip_bps"] is not None and t["opportunity_cost"] != 0
    c = api.call(e, "compliance", {})
    assert c["orders_cancelled"] == 1 and c["rejected"] == 1 and abs(c["fees_check"]) < 0.05
    assert c["stamp"] > 0 and c["status"] == "正常"
    a = api.call(e, "audit", {})
    assert {"委托", "成交", "撤单", "拒单"} <= set(a["kinds"])
    assert any("T+1" in ev["summary"] or "次日" in ev["summary"] for ev in a["events"] if ev["kind"] == "拒单")
    for kind in ("fills", "orders", "journal", "ledger", "audit", "tca"):
        x = api.call(e, "export", {"kind": kind})
        assert x["csv"].startswith("\ufeff") and x["filename"].endswith(".csv") and x["csv"].count("\n") >= 2
    json.dumps([j, t, c, a], allow_nan=False)


def test_audit_log_survives_checkpoint(tmp_path):
    path = tmp_path / "state.json"
    e = engine(path)
    e.jump_to_open(3)
    e.place_order(A, "BUY", "LIMIT", e.markets[A].book.best_ask() / 100, 100)
    n = len(e.prof.audit_log)
    e.save()
    r = SimEngine(state_file=path)
    assert len(r.prof.audit_log) == n and r.prof.audit_seq == e.prof.audit_seq


def test_circuit_breaker_cancels_and_allows_only_reducing_orders():
    e = engine()
    e.jump_to_open(3)
    m = e.markets[A]
    assert e.place_order(A, "BUY", "LIMIT", m.book.best_ask() / 100, 2000)["ok"]
    rest = e.place_order(A, "BUY", "LIMIT", round(m.book.best_bid() / 100 - 0.2, 2), 500)
    g = e.prof.get_guard()
    api.call(e, "risk", {"action": "config", "daily_loss_pct": 0.00001})
    for _ in range(12):
        e.step(1.0)
    assert g.tripped and g.tripped["kind"] == "日亏损"
    assert e.prof.orders[rest["order"]["oid"]]["status"] == "已撤"
    blocked = e.place_order(A, "BUY", "LIMIT", m.book.best_ask() / 100, 100)
    assert not blocked["ok"] and "熔断" in blocked["err"]
    assert any(x["kind"] == "熔断" for x in e.prof.audit_log)
    e.next_day()
    assert api.call(e, "risk", {})["tripped"] is None              # daily-loss stop lifts the next day
    api.call(e, "risk", {"action": "stop"})
    assert not e.place_order(A, "BUY", "LIMIT", 10.0, 100)["ok"]
    assert api.call(e, "risk", {"action": "reset"})["ok"] and not g.kill


def test_order_rate_limit():
    e = engine()
    e.jump_to_open(3)
    api.call(e, "risk", {"action": "config", "max_orders_per_min": 3})
    px = round(e.markets[A].book.best_bid() / 100 - 0.3, 2)
    oks = [e.place_order(A, "BUY", "LIMIT", px, 100)["ok"] for _ in range(5)]
    assert oks == [True, True, True, False, False]


def test_stress_test_limits_and_scenarios():
    e = engine()
    e.jump_to_open(3)
    for s, q in ((A, 3000), ("sh600519", 100)):
        assert e.place_order(s, "BUY", "LIMIT", e.markets[s].book.best_ask() / 100, q)["ok"]
    r = api.call(e, "stress", {"shocks": "-5,-30"})
    json.dumps(r, allow_nan=False)
    assert r["var"]["95"]["hist"] > 0 and r["sample_days"] >= 100
    held = {p["symbol"]: p for p in r["positions"]}
    crash = next(s for s in r["scenarios"] if s["name"].startswith("沪深300 -30%"))
    floor = -sum(p["value"] * p["limit_pct"] / 100 for p in held.values())
    assert crash["pnl"] >= floor - 0.01                                 # no stock falls past its limit
    limit_down = next(s for s in r["scenarios"] if s["name"] == "所有持仓跌停一天")
    assert abs(limit_down["pnl"] - floor) < 0.05
