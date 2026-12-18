"""Step 3: fast-forward (跑到收盘 / 下一交易日) without freezing, and a clean jump to the open."""
from simcore import rules as R
from simcore.book import BUY, SELL
from simcore.engine import SimEngine

SYMS = ["sz000001", "sh600519", "sz000721", "sh688027"]


def _eng():
    return SimEngine(seed=21, load_state=False, state_file=None, symbols=list(SYMS), whole_market=True)


def test_fast_forward_to_next_day_keeps_every_stock_and_position():
    eng = _eng()
    eng.jump_to_open(4.0)
    eng.run_until(R.T_0930 + 60)
    m = eng.markets["sz000001"]
    assert eng.place_order("sz000001", "BUY", "LIMIT", m.book.best_ask() / 100.0, 1000)["ok"]
    eng.run_until(eng.t + 5)
    held = eng.user.h("sz000001").total
    date0 = eng.date
    r = eng.start_fast_forward(R.DAY_END, then="next_day")
    assert r["ok"] and r["released"] >= 2                     # the stocks you do not hold pause their order books
    assert "sz000001" in eng.markets                           # the one you hold stays fully simulated
    for _ in range(5000):
        if eng.ff_target is None:
            break
        eng.tick_realtime(0.1)
    assert eng.ff_target is None
    assert eng.date > date0 and R.T_0930 <= eng.t <= R.T_0930 + 10
    assert set(SYMS) <= set(eng.markets)                       # every default stock is back
    for s in SYMS:                                             # and got its bar for the fast-forwarded day
        assert any(b.get("date") == date0 for b in eng.markets[s].history), s
    assert eng.user.h("sz000001").total == held and eng.user.h("sz000001").sellable == held   # T+1 rolled
    assert eng.regulator.lhb_hist and eng.regulator.lhb_hist[-1]["date"] == date0


def test_pause_cancels_fast_forward_and_restores_paused_stocks():
    eng = _eng()
    eng.jump_to_open(4.0)
    eng.start_fast_forward(R.DAY_END)
    eng.tick_realtime(0.1)
    assert eng.ff_target is not None and len(eng.markets) < len(SYMS)
    eng.cancel_fast_forward()
    assert eng.ff_target is None and set(SYMS) <= set(eng.markets)
    m = eng.markets["sh600519"]
    if R.phase(eng.t) == "CONTINUOUS":
        assert m.book.best_bid() is not None and m.book.best_ask() is not None   # quotes again at once


def test_jump_to_open_has_no_artificial_burst_at_0930():
    eng = _eng()
    eng.jump_to_open(0.0)
    assert eng.t == R.T_0930
    for s in SYMS:
        m = eng.markets[s]
        cont = [r for r in m.tape if r[3] in (BUY, SELL)]
        # before the fix five minutes of continuous-trading flow arrived in the single step landing on 09:30
        assert len(cont) < 60, (s, len(cont))
