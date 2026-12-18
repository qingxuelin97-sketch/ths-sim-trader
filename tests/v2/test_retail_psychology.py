"""Retail psychology: typed accounts, disposition effect, stop-loss, break-even, margin calls."""
import math

from simcore import rules as R
from simcore.retail import (MIX_HOT, MIX_NORMAL, STOP_USE, T_HOLD, T_MOM, T_SHORT, RetailPopulation)


def _retail(eng, sym):
    m = eng.markets[sym]
    return m, next(a for a in m.agents if isinstance(a, RetailPopulation))


def test_account_types_and_costs_from_real_chips(engine_factory):
    eng = engine_factory(["sz000001", "sz000721"])
    for sym, mix in (("sz000001", MIX_NORMAL), ("sz000721", MIX_HOT)):
        m, r = _retail(eng, sym)
        share = [len(r._by_type[t]) / r.n for t in range(5)]
        assert all(abs(s - w) < 0.03 for s, w in zip(share, mix))
        holders = [i for i in range(r.n) if r.old[i] > 0]
        assert len(holders) > 0.5 * r.n
        # costs come from the real-history chip distribution, not a band around today's price
        costs = sorted(r.cost[i] for i in holders)
        assert costs[len(costs) // 10] < costs[-len(costs) // 10] * 0.95
    m, r = _retail(eng, "sz000001")
    assert all(r.stop[i] == 0.0 for i in r._by_type[T_HOLD])               # 长持：没有止损
    # only part of the short-term traders keep a stop (STOP_USE); those who do set it 4%+ below cost
    short = r._by_type[T_SHORT]
    with_stop = [i for i in short if r.stop[i] != 0.0]
    assert all(r.stop[i] <= -0.04 for i in with_stop)
    assert abs(len(with_stop) / len(short) - STOP_USE[T_SHORT]) < 0.1


def test_disposition_effect_is_v_shaped(engine_factory):
    """Selling propensity rises with both gains and losses, faster for gains [BH-2012]."""
    eng = engine_factory(["sz000001"])
    m, r = _retail(eng, "sz000001")
    r._sig20 = 0.05
    P = 10.0
    groups = {"gain": [], "flat": [], "loss": []}
    for i in range(r.n):
        r.frz[i] = 0
        r.old[i] = 1000
        k = i % 3
        r.cost[i] = P / 1.15 if k == 0 else (P if k == 1 else P / 0.85)
        groups[("gain", "flat", "loss")[k]].append(i)
    picks = {"gain": 0, "flat": 0, "loss": 0}
    for _ in range(4000):
        i = r._pick(need_shares=True, px=P)
        if i >= 0:
            picks[("gain", "flat", "loss")[i % 3]] += 1
    assert picks["gain"] > picks["loss"] > picks["flat"]


def test_stop_loss_and_break_even_levels_trigger(engine_factory):
    eng = engine_factory(["sz000001"])
    eng.run_until(R.T_0930 + 30)
    m, r = _retail(eng, "sz000001")
    assert r.stop_px == sorted(r.stop_px) and r.be_px == sorted(r.be_px)
    # a fall through stop levels schedules stop-loss reactions (some hesitate: 装死)
    r.react.clear()
    lo = r.stop_px[len(r.stop_px) // 2] if r.stop_px else m.prev_close - 50
    m.last = lo
    r.lo_seen = m.prev_close
    r._scan_levels(m)
    kinds = [x[3] for x in r.react]
    n_levels = sum(1 for p in r.stop_px if p >= lo)
    assert 0 < kinds.count("stop") < n_levels
    # a rise into trapped holders' cost triggers break-even sellers (回本就卖)
    if r.be_px:
        r.react.clear()
        r.hi_seen = m.prev_close
        m.last = r.be_px[-1]
        r._scan_levels(m)
        assert any(x[3] == "breakeven" for x in r.react)


def test_margin_call_forces_liquidation(engine_factory):
    eng = engine_factory(["sz000001"])
    m, r = _retail(eng, "sz000001")
    i = next(i for i in range(r.n) if r.old[i] > 0)
    P = m.prev_close / 100.0
    r.margin[i] = 1
    r.debt[i] = P * r.old[i] / 1.2                       # 维持担保比例 120% < 130%
    r.react.clear()
    for _ in range(30):                                  # 70% chance each morning (others top up)
        r._morning_queue(m)
        if any(x[2] == i and x[3] == "forced" for x in r.react):
            break
    assert any(x[2] == i and x[3] == "forced" for x in r.react)


def test_short_term_traders_exit_next_morning(engine_factory):
    eng = engine_factory(["sz000721"])
    m, r = _retail(eng, "sz000721")
    eng.run_until(R.T_0930 + 1800)
    assert r.activity_log["short_exit"] > 0


def test_intraday_profiles_from_real_data():
    from simcore import evidence as ev
    assert len(ev.INTRADAY_VAR_W) == 48 and math.isclose(sum(ev.INTRADAY_VAR_W), 1.0, rel_tol=1e-9)
    assert 0.3 < sum(ev.INTRADAY_VAR_W[:6]) < 0.5                       # ≈40% of variance in 30 min
    assert R.slot5(R.T_0930) == 0 and R.slot5(R.T_1130 - 1) == 23 and R.slot5(R.T_1300) == 24
    assert R.slot5(R.DAY_END - 1) == 47 and R.slot5(R.T_0925) is None


def test_open_anchor_follows_previous_close(engine_factory):
    eng = engine_factory(["sz000001"])
    eng.run_until(R.DAY_END)
    m = eng.markets["sz000001"]
    eng.next_day()
    ratio = m.auction_anchor_c() / m.prev_close
    assert abs(math.log(ratio)) < 6 * m.sigma * m.gap_frac + 0.01
