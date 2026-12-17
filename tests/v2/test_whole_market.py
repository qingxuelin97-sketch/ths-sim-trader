"""v4: the whole A-share market (沪深京, incl. ST) is tradable, not just a curated list."""
from __future__ import annotations

import pytest

from simcore import rules as R
from simcore import views as V
from simcore.engine import SimEngine
from simcore.market_l0 import load_universe

pytestmark = pytest.mark.skipif(load_universe() is None, reason="data/universe/universe.json not built")


@pytest.fixture(scope="module")
def eng() -> SimEngine:
    e = SimEngine(seed=5, state_file=None, load_state=False, user_cash=50_000_000.0)
    e.run_until(R.T_0930 + 600)
    return e


def test_universe_covers_all_boards(eng: SimEngine) -> None:
    wm = eng.l0
    assert wm.N >= 5000
    boards = set(wm.board)
    assert {"MAIN", "ST", "STAR", "CHINEXT", "BSE"} <= boards
    assert sum(1 for n in wm.names if "ST" in n.upper()) >= 50
    # no B shares and no NEQ (新三板) codes
    assert not any(s[2:].startswith(("900", "200")) for s in wm.syms)


def test_price_limits_by_board(eng: SimEngine) -> None:
    wm = eng.l0
    for i, b in enumerate(wm.board):
        if wm.no_limit[i] or wm.first_day[i]:
            continue
        pct = {"MAIN": 0.10, "ST": 0.10, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}[b]
        # limit prices are rounded half-up to 0.01 yuan, which matters for sub-1-yuan *ST stocks
        assert abs(wm.up[i] / wm.pc[i] - 1 - pct) < 0.006 + 0.0051 / wm.pc[i], (wm.syms[i], b)
        assert wm.dn[i] <= wm.last[i] <= wm.up[i] + 1e-9


def test_market_table_sorts_whole_market(eng: SimEngine) -> None:
    t = V.market_table(eng, "all", "pct", True, 0, 50)
    assert t["total"] == eng.l0.N
    pcts = [r["pct"] for r in t["rows"]]
    assert pcts == sorted(pcts, reverse=True)
    st = V.market_table(eng, "st", "pct", False, 0, 20)
    assert st["total"] >= 50 and all("ST" in r["name"].upper() for r in st["rows"])
    bj = V.market_table(eng, "bj", "amount", True, 0, 5)
    assert all(r["symbol"].startswith("bj") for r in bj["rows"])
    watch = V.market_table(eng, "watch", "pct", True, 0, 100)
    assert {r["symbol"] for r in watch["rows"]} == set(eng.watchlist)


def test_search_by_code_name_and_pinyin(eng: SimEngine) -> None:
    assert V.search(eng, "600519")[0]["name"] == "贵州茅台"
    assert any(h["code"] == "601318" for h in V.search(eng, "ZGPA"))
    assert any("平安" in h["name"] for h in V.search(eng, "平安"))


def test_any_stock_can_be_traded_with_t1(eng: SimEngine) -> None:
    # a stock outside the curated list is promoted to full order-book simulation on demand
    sym = next(s for s in eng.l0.syms if s not in eng.markets and eng.l0.board[eng.l0.index[s]] == "MAIN"
               and 5 < eng.l0.last[eng.l0.index[s]] < 50)
    q = V.quote(eng, sym, 5) if sym in eng.markets else V.book_l2(eng, eng.ensure_l1(sym).sym)
    m = eng.markets[sym]
    assert abs(m.last_or_prev() / 100.0 - eng.l0.last[eng.l0.index[sym]]) < 0.011
    eng.run_until(eng.t + 5)
    q = V.quote(eng, sym, 5)
    assert q["asks"], "market makers quote right after promotion"
    r = eng.place_order(sym, "BUY", "LIMIT", q["asks"][0]["price"] + 0.05, 1000)
    assert r["ok"], r
    eng.run_until(eng.t + 5)
    assert eng.user.h(sym).new > 0
    sell = eng.place_order(sym, "SELL", "LIMIT", q["bids"][0]["price"] if q["bids"] else q["price"], 100)
    assert not sell["ok"] and "可卖" in sell["err"]          # T+1: bought today, not sellable today
    assert eng._pinned(sym)                                    # positions keep full simulation


def test_st_daily_cap_only_on_st_stocks(eng: SimEngine) -> None:
    wm = eng.l0
    st = next(s for s in wm.syms if wm.board[wm.index[s]] == "ST" and 1.0 < wm.last[wm.index[s]] < 4.0)
    main = next(s for s in wm.syms if wm.board[wm.index[s]] == "MAIN" and s not in eng.markets
                and 1.0 < wm.last[wm.index[s]] < 4.0)
    for sym in (st, main):
        eng.ensure_l1(sym)
    eng.run_until(eng.t + 5)
    def px(sym: str) -> float:            # inside the price cage (sh rejects, sz parks orders outside it)
        m = eng.markets[sym]
        return round(min(m.up, int(m.last_or_prev() * 1.015)) / 100.0, 2)
    a = eng.place_order(st, "BUY", "LIMIT", px(st), 300_000)
    b = eng.place_order(st, "BUY", "LIMIT", px(st), 300_000)
    assert a["ok"], a
    assert not b["ok"] and "50万股" in b["err"], b
    c = eng.place_order(main, "BUY", "LIMIT", px(main), 300_000)
    d = eng.place_order(main, "BUY", "LIMIT", px(main), 300_000)
    assert c["ok"] and d["ok"], (c, d)


def test_indices_follow_constituents(eng: SimEngine) -> None:
    sh = next(i for i in eng.index_state if i["symbol"] == "sh000001")
    r = eng.idx_book.ratio("sh000001")
    assert abs(sh["last"] / sh["prev_close"] - r) < 1e-9
    b = V.breadth(eng)
    assert b["up"] + b["down"] + b["flat"] == b["total"] == eng.l0.N


def test_l0_state_roundtrip(eng: SimEngine) -> None:
    wm = eng.l0
    st = wm.state()
    from simcore.market_l0 import WholeMarket
    wm2 = WholeMarket(load_universe(), 1)
    wm2.load_state(st)
    assert abs(float(wm2.pc[0]) - float(wm.pc[0])) < 1e-3
    assert len(wm2.hist) == len(wm.hist)
