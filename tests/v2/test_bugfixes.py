"""Regression tests for the 8 core simcore bug fixes."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from simcore import chips as CH
from simcore import evidence as ev
from simcore import rules as R
from simcore import views as V
from simcore.book import BUY, SELL, LimitOrderBook, Order
from simcore.engine import SimEngine
from simcore.holders import InsiderHolder
from simcore.regulation import Regulator


def test_profile_view_returns_real_f10_holders(engine_factory):
    eng = engine_factory(["sz000001"])
    pf = V.profile(eng, "sz000001")
    assert pf["name"] == "平安银行"
    assert pf["total_shares"] and pf["total_shares"] > 0
    assert pf["bps"] is not None
    assert len(pf["top_float_holders"]) >= 5
    assert pf["source"]


def test_sustain_limit_up_timer_not_wiped_by_limit_down_check(engine_factory):
    eng = engine_factory(["sz000721"], cash=2e9)
    eng.run_until(R.T_0930 + 60)
    m = eng.markets["sz000721"]
    # Clear book and move last price to limit-up so the buy order passes the 2% price cage and seals the board
    for o in list(m.book.orders.values()):
        m.cancel(o.oid, force=True)
    m.last = m.up
    r = eng.place_order("000721", "BUY", "LIMIT", m.up / 100.0, 1_000_000)
    assert r["ok"], r
    if 1_000_000 * m.up / 100.0 < ev.HUGE_AMT:
        eng.place_order("000721", "BUY", "LIMIT", m.up / 100.0, 500_000)
    assert m.sealed_up()
    m.t = R.T_0930 + 100
    eng.regulator.on_step(m)
    mon = eng.regulator._m("U", m.sym)
    assert mon.sustain_up_since == m.t
    # Advance past 10 minutes without wiping sustain_up_since
    m.t += ev.SUSTAIN_LIMIT_SEC + 5
    eng.regulator.on_step(m)
    kinds = [c["kind"] for c in eng.regulator.cases if c["owner"] == "U"]
    assert "维持涨跌幅限制价格" in kinds


def test_partial_fill_charges_min_commission_once_per_order(engine_factory):
    eng = engine_factory(["sz000001"], cash=100_000.0)
    eng.run_until(R.T_0930 + 60)
    m = eng.markets["sz000001"]
    # Clear book and put 5 small resting sells of 100 shares each at 10.00
    for o in list(m.book.orders.values()):
        m.cancel(o.oid, force=True)
    seller = next(a for a in m.agents if a.cls == "I")
    px = max(m.dn, min(m.up, m.prev_close))
    for _ in range(5):
        seller.limit(m, SELL, px, 100, "split")
    fees_before = eng.user.fees_paid
    r = eng.place_order("000001", "BUY", "LIMIT", px / 100.0, 500)
    assert r["ok"] and r["order"]["filled"] == 500
    fee_paid = eng.user.fees_paid - fees_before
    # 5 partial fills totaling ~6000 RMB should pay 5 RMB min commission ONCE (~5.06), NOT 5 * 5 = 25 RMB!
    assert fee_paid < 10.0, f"expected single min commission, got {fee_paid}"


def test_preopen_order_validation_and_cancel(engine_factory):
    eng = engine_factory(["sz000001"], cash=50_000.0)
    eng.run_until(R.T_0925 + 30)
    assert eng.markets["sz000001"].phase == "PRE_OPEN"
    px = eng.markets["sz000001"].prev_close / 100.0
    # Reject order exceeding free cash
    bad = eng.place_order("000001", "BUY", "LIMIT", px, 100_000)
    assert not bad["ok"] and "资金不足" in bad["err"]
    # Accept valid pre-open order and allow cancelling it
    ok = eng.place_order("000001", "BUY", "LIMIT", px, 1000)
    assert ok["ok"] and ok["order"]["status"] == "暂存"
    oid = ok["order"]["oid"]
    c = eng.cancel_order(oid)
    assert c["ok"] and c["order"]["status"] == "已撤"


def test_auction_uncross_prevents_self_trade():
    b = LimitOrderBook()
    b.rest(Order(1, "U", "U", BUY, 1050, 500, 1.0))
    b.rest(Order(2, "U", "U", SELL, 1000, 500, 2.0))
    b.rest(Order(3, "R1", "R", SELL, 1000, 300, 3.0))
    stp = []
    fills = b.auction_uncross(1020, 10.0, stp_cancels=stp)
    assert len(stp) == 1 and stp[0].oid == 2
    assert len(fills) == 1 and fills[0].sell.owner == "R1" and fills[0].qty == 300


def test_st_cancel_refunds_daily_buy_quota():
    eng = SimpleNamespace(day_index=0)
    reg = Regulator(eng)
    m = SimpleNamespace(sym="sz000000", spec=SimpleNamespace(board="ST"), phase="CONTINUOUS", t=1000.0, up=550, dn=450)
    o = Order(1, "U", "U", BUY, 500, 400_000, 1000.0)
    reg.on_order(m, o, "LIMIT")
    assert reg._m("U", m.sym).st_buy_today == 400_000
    reg.on_cancel(m, o)
    assert reg._m("U", m.sym).st_buy_today == 0


def test_save_and_reload_persists_holder_plans_and_vol_z(tmp_path: Path):
    sf = tmp_path / "state.json"
    eng = SimEngine(state_file=sf, load_state=False, symbols=["sz000721"], seed=5)
    m = eng.markets["sz000721"]
    m.vol_z = 1.23
    ins = next((a for a in m.agents if isinstance(a, InsiderHolder)), None)
    if ins is not None:
        ins.plan = {"announce_day": 0, "start_day": 15, "end_day": 75, "qty": 100_000, "sold": 0, "floor_c": 800}
    eng.save()
    eng2 = SimEngine(state_file=sf, load_state=True, symbols=["sz000721"], seed=5)
    m2 = eng2.markets["sz000721"]
    assert abs(m2.vol_z - 1.23) < 0.9  # vol_z restored before day-start AR(1) step
    if ins is not None:
        ins2 = next(a for a in m2.agents if isinstance(a, InsiderHolder) and a.aid == ins.aid)
        assert ins2.plan is not None and ins2.plan["qty"] == 100_000


def test_forward_adjust_handles_cash_dividend():
    bars = [
        {"date": "2025-06-19", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1000},
        {"date": "2025-06-20", "open": 95.0, "high": 96.0, "low": 94.0, "close": 95.5, "volume": 1000},
    ]
    divs = [{"date": "2025-06-20", "plan": "10派50元"}]
    adj = CH.forward_adjust(bars, "MAIN", dividends=divs)
    assert abs(adj[0]["close"] - 95.0) < 0.01
    assert abs(adj[1]["close"] - 95.5) < 0.01


def test_call_auction_never_crosses_and_jump_to_open_live():
    eng = SimEngine(seed=42, load_state=False, state_file=None,
                    symbols=["sh600519", "bj920799", "usNVDA", "usAAPL"])
    # During opening call auction, bid1 must NEVER exceed ask1 (exchange only discloses indicative price/vol)
    eng.step(45.0)
    for s in eng.markets:
        q = V.book_l2(eng, s)
        assert q["auction"] is not None
        assert q["bid_queue"] == [] and q["ask_queue"] == []
        if q["bids"] and q["asks"]:
            assert q["bids"][0]["price"] <= q["asks"][0]["price"]
    # Jump cleanly into 09:30 continuous trading: strict bid1 < ask1, live volume, no NVDA false margin crash
    eng.jump_to_open(4.0)
    assert R.phase(eng.t) == "CONTINUOUS"
    for s in eng.markets:
        q = V.book_l2(eng, s)
        assert q["auction"] is None
        assert len(q["bids"]) >= 3 and len(q["asks"]) >= 3
        assert q["bids"][0]["price"] < q["asks"][0]["price"]
        assert q["volume"] > 0
    nvda = V.book_l2(eng, "usNVDA")
    m = eng.markets["usNVDA"]
    assert nvda["price"] > m.prev_close / 100.0 * 0.9          # no false crash on the open
    # US has no daily limit: the band is LULD Tier 1 (5% around the 5-minute reference price)
    assert m.luld["pct"] in (0.05, 0.10) and abs(nvda["dn_limit"] - m.luld["lo"]) < 0.011

