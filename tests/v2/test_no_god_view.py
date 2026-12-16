"""The API shows only what a real trader can see: no counterparty identities, cash or positions."""
import json
import re

from simcore import rules as R

OWNER_ID = re.compile(r'"(?:[IQHG]\d+\.\d{6}|R\d+)"')


def test_api_has_no_counterparty_information():
    from fastapi.testclient import TestClient
    from simcore.engine import SimEngine
    from simcore.server import create_app
    eng = SimEngine(state_file=None, load_state=False, symbols=["sz000721"], seed=5)
    eng.run_until(R.T_0930 + 900)
    app = create_app(eng, run_loop=False)
    s = "sz000721"
    with TestClient(app) as c:
        bodies = {}
        for url in ("/api/status", "/api/stocks", f"/api/quote/{s}", f"/api/book/{s}", f"/api/ticks/{s}",
                    f"/api/minute/{s}", f"/api/minute5/{s}", f"/api/kline/{s}", f"/api/flow/{s}", f"/api/chips/{s}",
                    f"/api/profile/{s}", "/api/news", "/api/regulation", "/api/account", "/api/orders"):
            r = c.get(url)
            assert r.status_code == 200, url
            bodies[url] = r.text
        for url, txt in bodies.items():
            assert not OWNER_ID.search(txt), f"{url} leaks an account id"
            for word in ("对手盘", "participants", "counterparties", "market_cases", "inventory", "parent"):
                assert word not in txt, (url, word)
        f = json.loads(bodies[f"/api/flow/{s}"])
        assert set(f) == {"symbol", "buckets", "main_net", "history"}
        book = json.loads(bodies[f"/api/book/{s}"])
        assert all(set(x) == {"vol", "mine"} for x in book["bid_queue"] + book["ask_queue"])
        with c.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"sub": s}))
            eng.run_until(eng.t + 5)
            # frames are pushed by the realtime loop, which is off in tests: build one directly
        from simcore import views as V
        frame = {"ticks": V.ticks(eng, s, 30)}
        assert all("cls" not in t for t in frame["ticks"])


def test_chips_are_an_estimate_from_ohlcv_not_true_holdings():
    from simcore import views as V
    from simcore.engine import SimEngine
    from simcore.retail import RetailPopulation
    eng = SimEngine(state_file=None, load_state=False, symbols=["sz000001"], seed=5)
    eng.run_until(R.T_0930 + 600)
    a = V.chips(eng, "sz000001")
    r = next(x for x in eng.markets["sz000001"].agents if isinstance(x, RetailPopulation))
    for i in range(r.n):
        r.cost[i] = 0.01                                     # change every true holding cost
    eng.__dict__.pop("_chips_cache", None)
    b = V.chips(eng, "sz000001")
    assert a["profit_ratio"] == b["profit_ratio"] and a["avg_cost"] == b["avg_cost"]
