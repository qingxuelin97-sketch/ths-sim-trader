"""Step 3: conditional and algorithmic orders run as ordinary child orders of one role account."""
import pytest

from simcore import api as API
from simcore import rules as R
from simcore.engine import SimEngine


def _eng(state_file=None):
    eng = SimEngine(seed=3, load_state=False, state_file=state_file, symbols=["sz000001", "sz000721"], whole_market=False)
    assert eng.select_role("main_force", tier=1, reset=True)["ok"]          # 2000万 personal account
    eng.run_until(R.T_0930 + 60)
    return eng


def _mk(eng, kind, **kw):
    return API.call(eng, "algo", dict(action="create", kind=kind, **kw))


def _give(eng, sym, qty):
    """A sellable position (bought on an earlier day)."""
    h = eng.user.h(sym)
    h.old += qty
    h.cost += qty * eng.markets[sym].last_or_prev() / 100.0


def test_twap_completes_through_ordinary_child_orders():
    eng = _eng()
    t = _mk(eng, "TWAP", symbol="sz000001", side="BUY", qty=20000, minutes=10, slices=5)
    eng.run_until(eng.t + 900)
    t = next(x for x in API.call(eng, "algo", {})["tasks"] if x["id"] == t["id"])
    assert t["status"] == "已完成" and t["filled"] == 20000
    kids = [o for o in eng.prof.orders.values() if o.get("algo") == t["id"]]
    assert len(kids) >= 3                                       # sliced, not one block
    assert eng.user.h("sz000001").new == 20000                 # bought today: T+1 applies as usual


def test_oco_fires_one_leg_only():
    eng = _eng()
    m = eng.markets["sz000001"]
    _give(eng, "sz000001", 5000)
    last = m.last_or_prev() / 100.0
    t = _mk(eng, "OCO", symbol="sz000001", qty=5000, take=round(last * 0.99, 2), stop=round(last * 0.90, 2))
    eng.run_until(eng.t + 10)
    t = next(x for x in API.call(eng, "algo", {})["tasks"] if x["id"] == t["id"])
    assert t["status"] == "已完成" and "止盈触发" in t["msg"]
    sells = [o for o in eng.prof.orders.values() if o.get("algo") == t["id"]]
    assert len(sells) == 1 and sells[0]["side"] == "卖出"


def test_trailing_stop_sells_after_a_pullback_from_the_high():
    eng = _eng()
    m = eng.markets["sz000001"]
    _give(eng, "sz000001", 3000)
    t = _mk(eng, "TRAILING_STOP", symbol="sz000001", qty=3000, pct=3)
    book = eng.prof.algos
    task = book.tasks[t["id"]]
    base = m.last_or_prev()
    m.last = int(base * 1.05)                 # a new high…
    book._run_trailing_stop(task, m)
    assert task["status"] == "运行中" and abs(task["params"]["extreme"] - m.last / 100.0) < 1e-9
    m.last = int(base * 1.05 * 0.96)          # …then 4% off the high
    book._run_trailing_stop(task, m)
    assert task["status"] == "已完成" and "回落" in task["msg"]


def test_grid_does_not_rebuy_the_same_level_when_t1_blocks_the_sell():
    eng = _eng()
    m = eng.markets["sz000001"]
    t = _mk(eng, "GRID", symbol="sz000001", qty=0, lot=1000, step=1.0, max_trades=50)
    book = eng.prof.algos
    task = book.tasks[t["id"]]
    a = task["params"]["anchor"]
    for px in (a * 0.989, a * 1.001, a * 0.989, a * 1.001, a * 0.989):
        for rec in book._open_children(task):                    # let each grid order settle
            eng.cancel_order(rec["oid"])
        m.last = int(round(px * 100))
        book._run_grid(task, m)
    buys = [o for o in eng.prof.orders.values() if o.get("algo") == t["id"] and o["side"] == "买入"]
    assert len(buys) == 1                                        # one buy at the −1 grid, not one per dip


def test_smart_size_takes_the_tightest_constraint():
    eng = _eng()
    last = eng.markets["sz000001"].last_or_prev() / 100.0
    r = API.call(eng, "smart_size", {"symbol": "sz000001", "stop": round(last * 0.98, 2), "risk_pct": 0.5,
                                    "max_pos_pct": 100, "adv_pct": 20})
    assert r["qty"] > 0 and r["qty"] % 100 == 0
    assert r["limited_by"] == min(r["candidates"], key=r["candidates"].get)
    with pytest.raises(ValueError):
        API.call(eng, "smart_size", {"symbol": "sz000001", "stop": last * 1.1})


def test_algo_tasks_survive_a_restart(tmp_path):
    f = tmp_path / "state.json"
    eng = _eng(state_file=f)
    t = _mk(eng, "CONDITIONAL", symbol="sz000721", side="BUY", qty=1000, op="GTE", trigger=999, days=5)
    eng.save()
    eng2 = SimEngine(seed=3, load_state=True, state_file=f, symbols=["sz000001", "sz000721"], whole_market=False)
    tasks = API.call(eng2, "algo", {})["tasks"]
    assert any(x["id"] == t["id"] and x["status"] == "等待触发" for x in tasks)
