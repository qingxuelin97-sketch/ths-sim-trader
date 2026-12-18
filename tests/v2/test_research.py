"""Step 4 research APIs: as-of alignment, non-interference and execution rules."""
import datetime as dt
import json
import math

import pytest

from simcore import api, rules as R
from simcore.engine import SimEngine
from simcore.research import aligned
from simcore import research_backtest as bt
from tools import fetch_universe as feed

A = "sz000001"
B = "sh600519"


@pytest.fixture(scope="module")
def live():
    eng = SimEngine(symbols=[A, B, "sz000721"], state_file=None, seed=17)
    eng.jump_to_open(20)
    return eng


def bars(n=32):
    start = dt.date(2026, 8, 1)
    return [dict(date=(start + dt.timedelta(days=i)).isoformat(), open=10, high=11, low=9,
                 close=10, volume=100000) for i in range(n)]


def test_observing_research_preserves_state(live):
    def state():
        return (live.t, live._oid, live.rng.getstate(), live.l0.rng.bit_generator.state,
                set(live.markets), dict(live._focus), live.user.cash, dict(live.user_orders),
                [(s, m.book.version, m.rng.getstate()) for s, m in live.markets.items()])
    before = state()
    for action in api.call(live, "research", {})["actions"]:
        data = api.call(live, "research", {"action": action, "symbol": A, "symbol_b": B,
                                           "symbols": [A, B], "lookback_days": 60})
        json.dumps(data, allow_nan=False)
    assert state() == before


@pytest.mark.parametrize("strategy", ["MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV",
                                      "RSI_MEANREV", "VOLUME_BREAKOUT"])
def test_backtests_are_finite_and_close_signals_wait_until_next_open(live, strategy):
    r = api.call(live, "backtest", {"symbol": A, "strategy": strategy})
    assert r["bars_count"] >= 25 and r["as_of"] < live.date
    assert r["execution"] == "next_open" and r["fees"] >= 0
    assert sum(x["fees"] for x in r["trades"]) == pytest.approx(r["fees"])
    assert all(x["date"] > x["signal_date"] for x in r["trades"])
    assert r["final_equity"] == pytest.approx(r["ending_cash"] + r["open_qty"] * r["curve"][-1]["close"], abs=.02)
    json.dumps(r, allow_nan=False)


def test_replay_ignores_later_data_and_unfinished_candles(live, monkeypatch):
    m = live.markets[A]
    cutoff = m.history[-10]["date"]
    req = {"symbol": A, "as_of": cutoff}
    before = api.call(live, "backtest", req)
    monkeypatch.setattr(m, "history", m.history[:-9] + [{**r, "high": 99999, "close": 99999} for r in m.history[-9:]]
                        + [dict(m.history[-1], date=live.date, live=True)])
    assert api.call(live, "backtest", req) == before
    assert api.call(live, "backtest", {"symbol": A})["as_of"] < live.date


def test_partial_sessions_and_missing_dates_in_pairs(live, monkeypatch):
    a, b = bars(), bars()
    b.pop(10)
    for i, row in enumerate(a):
        row["close"] += i / 50
    for i, row in enumerate(b):
        row["close"] += math.sin(i) / 5
    dates, (p, q) = aligned([a, b], 60)
    assert len(dates) == 31 and dates[10] == a[11]["date"] and p[10] == a[11]["close"]
    monkeypatch.setattr(live.markets[A], "history", a)
    monkeypatch.setattr(live.markets[B], "history", b)
    req = {"symbol_a": A, "symbol_b": B}
    r = api.call(live, "pairs", req)
    assert [x["date"] for x in r["series"]] == dates
    assert -1 <= r["return_correlation"] <= 1
    mu, sd = live.prof.algos._pair_stats(live.markets[A], live.markets[B])
    assert mu == pytest.approx(sum(math.log(x / y) for x, y in zip(p, q))/31) and sd > 0
    result = api.call(live, "portfolio_backtest", {"symbols": [A, B]})
    assert len(result["curve"]) == 32
    assert [x["bars_count"] for x in result["sleeves"]] == [32, 31]


def test_screener_filters_before_pagination(live):
    a = {"board": "cyb", "min_price": "1", "limit": "10", "sort": "price", "desc": "false"}
    first = api.call(live, "screener", a)
    second = api.call(live, "screener", {**a, "offset": 10})
    assert first["total"] == second["total"] > 20
    rows = first["rows"] + second["rows"]
    assert len({x["symbol"] for x in rows}) == 20
    assert all(r["board"] == "CHINEXT" and r["price"] >= 1 for r in rows)
    assert [r["price"] for r in rows] == sorted(r["price"] for r in rows)


def test_matrix_and_relative_rotation(live):
    req = {"symbols": A + "," + B, "lookback_days": 50, "tail_length": 4}
    q = api.call(live, "correlation", req)
    assert q["observations"] == 50 and q["matrix"][0][1] == q["matrix"][1][0]
    assert q["matrix"][0][0] == 1
    r = api.call(live, "rrg", req)
    assert r["benchmark"] == "sh000300" and len(r["items"]) == 2
    for item in r["items"]:
        assert len(item["tail"]) == 4 and item["tail"][-1]["date"] < live.date
        assert item["quadrant"] in {"LEADING", "LAGGING", "IMPROVING", "WEAKENING"}


def test_filled_order_has_real_fees_and_no_same_day_sale(monkeypatch):
    def forced(rows, strategy, params):
        return [("BUY", "entry"), ("SELL", "exit")] + [(None, "")]*(len(rows)-2), params
    monkeypatch.setattr(bt, "_compute_signals", forced)
    candles = bars()
    candles[1].update(open=10.2, close=10.1)
    candles[2].update(open=9.09, high=9.09, low=9.09, close=9.09)
    candles[3].update(open=9.5, close=9.5)
    config = bt._settings({"slippage_bps": 0})
    r = bt._sleeve(A, A, "MAIN", candles, config, 10000)
    buy, sell = r["trades"]
    assert buy["date"] == candles[1]["date"] and buy["price"] == 10.2 and buy["qty"] == 900
    assert sell["date"] == candles[3]["date"] and sell["price"] == 9.5 and sell["qty"] == 900
    assert r["blocked"][0]["reason"] == "开盘封板"
    assert r["realized"] == pytest.approx((9.5-10.2)*900-r["fees"])
    assert r["final_equity"] == pytest.approx(10000+r["realized"])


def test_liquidity_cap_never_uses_execution_day_volume(monkeypatch):
    monkeypatch.setattr(bt, "_compute_signals", lambda rows, *a: ([("BUY", "open")]+[(None, "")]*(len(rows)-1), {}))
    config = bt._settings({"volume_impact_enabled": True, "max_bar_participation_pct": 10})
    candles = bars()
    candles[0]["volume"] = 2500
    one = bt._sleeve("sh688981", "中芯国际", "STAR", candles, config, 1e6)
    candles[1]["volume"] = 50000000
    two = bt._sleeve("sh688981", "中芯国际", "STAR", candles, config, 1e6)
    assert one["trades"] == two["trades"] and one["open_qty"] == 250
    candles[0]["volume"] = 1000
    assert not bt._sleeve("sh688981", "中芯国际", "STAR", candles, config, 1e6)["trades"]


def test_no_nan_on_flat_prices(live, monkeypatch):
    for s in (A, B):
        monkeypatch.setattr(live.markets[s], "history", bars())
    r = api.call(live, "correlation", {"symbols": [A, B]})
    assert all(v is None for row in r["matrix"] for v in row)
    with pytest.raises(ValueError):
        api.call(live, "pairs", {"symbol": A, "symbol_b": B})
    r = api.call(live, "backtest", {"symbol": A})
    assert r["sharpe"] is None and r["calmar"] is None


def test_invalid_queries_have_clear_errors(live):
    for method, args in (("pairs", {"symbol": A, "symbol_b": A}),
                         ("correlation", {"symbols": [A]*13}),
                         ("screener", {"min_pct": "NaN"}), ("screener", {"desc": "unexpected"}),
                         ("screener", {"min_price": 20, "max_price": 1}),
                         ("backtest", {"symbol": A, "params": {"fast": 20, "slow": 10}}),
                         ("backtest", {"symbol": A, "initial_cash": "inf"}),
                         ("backtest", {"symbol": A, "as_of": "2026-30-05"}),
                         ("portfolio_backtest", {"symbols": [A,A]})):
        with pytest.raises(ValueError):
            api.call(live, method, args)


def test_universe_session_uses_coverage_not_cache_mtime():
    old = [{"time": "2026-12-17"}]
    new = [{"time": "2026-12-18"}]
    assert feed.session_date({"a":old, "b":old, "ipo":new}) == "2026-12-17"
    assert feed._needs_refresh(old, "2026-12-18", 1)
    assert not feed._needs_refresh(new, "2026-12-18", 10)
    assert feed._prefer_bars(new, old) == new
    assert feed._prefer_bars(old, []) == old
    assert feed._prefer_bars(old + new, new) == old + new


def test_snapshot_audit_reports_lone_future_symbol_and_missing_bars():
    from tools.audit_snapshot import audit
    snap = {"fields": ["symbol"], "rows": [[s] for s in "abcde"], "trade_date": "2026-12-18"}
    bars = {"a":"2026-12-17", "b":"2026-12-17", "c":"2026-12-18",
            "d":"2026-12-15", "old":"2026-12-14"}
    r = audit(snap, {"idx":[{"time":"2026-12-18"}]}, bars)
    assert r["stock_date"] == "2026-12-17" and not r["date_consistent"]
    assert r["ahead"] == ["c"] and r["behind"] == ["d"] and r["missing"] == ["e"]
    assert r["outside_universe"] == ["old"] and r["covered"] == 4


def test_shards_include_only_snapshot_symbols_and_dates(tmp_path, monkeypatch):
    from tools import build_pages_bundle as bundle
    monkeypatch.setattr(bundle, "ROOT", tmp_path)
    root = tmp_path / "data" / "universe"
    src = root / "klines"
    src.mkdir(parents=True)
    snap = {"fields": ["symbol"], "rows": [[A]], "trade_date": "2026-12-17"}
    (root / "universe.json").write_text(json.dumps(snap))
    bars = [dict(time=day, open=1, high=2, low=1, close=2, volume_lots=20)
            for day in ("2026-12-16","2026-12-17","2026-12-18")]
    for sym in (A, B):
        (src / f"{sym}.json").write_text(json.dumps(bars))
    out = tmp_path / "published"
    bundle.build_kline_shards(out, 1)
    all_bars = {s: seq for path in out.glob("*.json") for s, seq in json.loads(path.read_text()).items()}
    assert all_bars == {A: [["2026-12-17",1,2,1,2,20]]}


def test_http_research_post_and_get(live):
    from fastapi.testclient import TestClient
    from simcore.server import create_app
    with TestClient(create_app(live, run_loop=False)) as client:
        catalog = client.get("/api/x/research").json()
        assert len(catalog["strategies"]) == 6
        r = client.post("/api/x/research", json={"action": "backtest", "symbol": A,
                                                  "params": {"fast": 4, "slow": 15}})
        assert r.status_code == 200 and r.json()["params_used"]["slow"] == 15
        assert client.get("/api/x/screener?board=bad").status_code == 400
        assert client.get("/api/x/pairs?symbol_a=000001&symbol_b=600519").status_code == 200
