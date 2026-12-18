"""No leaks from training into real simulation state or from one role into another."""
import json

import pytest

from simcore import api, price_alerts
from simcore.engine import SimEngine

A = "sz000001"


def opened(path=None, whole=False):
    e = SimEngine(state_file=path, load_state=False, seed=17, symbols=[A, "sh600519"], whole_market=whole)
    e.jump_to_open(6)
    return e


def trainer(e, action, **args):
    return api.call(e, "trainer", dict(action=action, **args))


def alerts(e, action, **args):
    return api.call(e, "alerts", dict(action=action, **args))


def test_blind_session_persists_and_does_not_move_the_market(tmp_path):
    path = tmp_path / "state.json"
    e = opened(path)
    before = (e.t, e._oid, e.rng.getstate(), e.user.cash, e.prof.statement.sequence)
    t = trainer(e, "start", pattern_focus="BREAKOUT_RETEST", steps=6, context=35)
    assert "symbol" not in t and "name" not in t and len(t["bars"]) == 35
    assert all("date" not in row for row in t["bars"])
    key = t["session_id"]
    one = trainer(e, "buy", session_id=key, step=0, fraction=.5)
    assert one["step"] == 1 and len(one["bars"]) == 36 and one["fees"] > 0
    assert one["actions"][-1]["price"] == round(one["bars"][-1]["open"], 2)
    with pytest.raises(ValueError):
        trainer(e, "buy", session_id=key, step=0)
    assert trainer(e, "status") == one
    e.save()
    restored = SimEngine(state_file=path)
    assert trainer(restored, "status") == one
    e.select_role("private_hedge")
    assert trainer(e, "status")["session_id"] is None
    with pytest.raises(ValueError):
        trainer(e, "finish", session_id=key)
    for i in range(1, 6):
        last = trainer(restored, "sell" if i == 1 else "hold", session_id=key, step=i)
    assert last["finished"] and last["symbol"] in restored.markets
    assert all("date" in row for row in last["bars"])
    assert last["position"] == 0 and len(last["curve"]) == 7
    assert trainer(restored, "finish", session_id=key) == last
    assert len(trainer(restored, "history")["history"]) == 1
    assert before == (restored.t, restored._oid, restored.rng.getstate(), restored.user.cash,
                      restored.prof.statement.sequence)
    assert not restored.user_orders


def test_finish_early_does_not_return_unseen_prices():
    e = opened()
    first = trainer(e, "start", symbol=A, context=30, steps=10)
    with pytest.raises(ValueError):
        trainer(e, "start", symbol=A)
    key = first["session_id"]
    with pytest.raises(ValueError):
        trainer(e, "buy", session_id=key, step=0, fraction=float("nan"))
    done = trainer(e, "finish", session_id=key)
    assert done["finished"] and len(done["bars"]) == 30 and done["symbol"] == A
    assert trainer(e, "start", steps=5)["session_id"] != key


def test_alert_is_fired_once_and_history_survives_reload(tmp_path):
    path = tmp_path / "price.json"
    e = opened(path)
    a = alerts(e, "create", symbol=A, metric="PRICE_GTE", threshold=1)
    e.step(3)
    assert len(alerts(e, "history")["events"]) == 1
    assert not alerts(e, "list")["rules"][0]["active"]
    e.save()
    copy = SimEngine(state_file=path)
    copy.step(2)
    assert alerts(copy, "history") == alerts(e, "history")
    assert alerts(copy, "rearm", id=a["id"])["active"]
    copy.step(2)
    assert len(alerts(copy, "history")["events"]) == 2
    assert alerts(copy, "clear_triggered")["cleared"] == 1
    assert not alerts(copy, "list")["rules"]
    assert not copy.user_orders and not copy.prof.fills
    assert any(r["type"] == "market_alert" for r in copy.user_events)


def test_repeating_alert_rearms_after_exit_and_observes_cooldown(monkeypatch):
    e = opened()
    a = alerts(e, "create", symbol=A, metric="CHANGE_PCT_LTE", threshold=-1,
               one_shot=False, cooldown_sec=10)
    monkeypatch.setattr(price_alerts, "_observe", lambda *args: -2)
    e.step(14)
    assert len(alerts(e, "history")["events"]) == 1
    monkeypatch.setattr(price_alerts, "_observe", lambda *args: 0)
    e.step(2)
    monkeypatch.setattr(price_alerts, "_observe", lambda *args: -2)
    e.step(1)
    assert len(alerts(e, "history")["events"]) == 2
    monkeypatch.setattr(price_alerts, "_observe", lambda *args: 0)
    e.step(2)
    monkeypatch.setattr(price_alerts, "_observe", lambda *args: -2)
    e.step(2)
    assert len(alerts(e, "history")["events"]) == 2
    e.step(10)
    assert len(alerts(e, "history")["events"]) == 3
    assert alerts(e, "delete", id=a["id"])["deleted"] == a["id"]


def test_whole_market_alert_does_not_promote_and_depth_is_pinned():
    e = opened(whole=True)
    symbol = next(s for s in e.l0.syms if s not in e.markets)
    alerts(e, "create", symbol=symbol, metric="PRICE_GTE", threshold=.01)
    with pytest.raises(ValueError):
        alerts(e, "create", symbol=symbol, metric="OBI_L5_LTE", threshold=1)
    e.step(2)
    assert symbol not in e.markets
    assert alerts(e, "history")["events"][0]["symbol"] == symbol
    alerts(e, "create", symbol=A, metric="OBI_L5_GTE", threshold=-1)
    e._focus.clear()
    assert e._ff_keep(A)
    e.step(2)
    assert alerts(e, "history")["events"][0]["symbol"] == A
    e.select_role("public_fund")
    assert not alerts(e, "list")["rules"]
    assert alerts(e, "history")["events"] == []


def test_mutations_require_post_and_matching_identity():
    from fastapi.testclient import TestClient
    from simcore.server import create_app
    e = opened()
    with TestClient(create_app(e,run_loop=False)) as client:
        assert client.get("/api/x/trainer?action=start").status_code == 405
        assert client.get("/api/x/alerts?action=create").status_code == 405
        r = client.post("/api/x/trainer", json={"action": "start", "role": "quant_manager"})
        assert r.status_code == 400
        r = client.post("/api/x/alerts", json={"action": "create", "symbol": A, "metric": "LIMIT_UP_SEAL"})
        assert r.status_code == 200
        assert len(client.get("/api/x/alerts").json()["rules"]) == 1
        json.dumps(client.get("/api/x/alerts").json(),allow_nan=False)


def test_trainer_draws_from_whole_market_and_ui_fields():
    e = opened(whole=True)
    seen = set()
    for _ in range(3):
        t = trainer(e, "start", steps=5, context=25)
        assert len(t["bars"]) == 25 and all(b["amount"] >= 0 for b in t["bars"])
        done = trainer(e, "finish", session_id=t["session_id"])
        assert done["symbol"] in e.l0.index
        seen.add(done["symbol"])
    assert seen - set(e.markets)           # not limited to the stocks in full simulation
    cat = api.call(e, "research", {})
    assert cat["industries"] and cat["benchmarks"]
    assert not any(b["symbol"].startswith("us") for b in cat["benchmarks"])
    r = alerts(e, "create", symbol=A, metric="PRICE_GTE", threshold=1e6)
    assert r["name"] and r["current"] is not None
    assert alerts(e, "list")["rules"][0]["name"] == r["name"]
