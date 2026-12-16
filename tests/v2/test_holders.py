"""Holder structure and 减持 rules ([JIANCHI-2024])."""
import pytest

from simcore import evidence as ev
from simcore import rules as R
from simcore.book import SELL
from simcore.holders import FreeHolder, InsiderHolder, classify
from simcore.universe import build_universe


def _spec(sym):
    return next(s for s in build_universe() if s.symbol == sym)


def test_classification_from_f10_snapshot():
    cam = {c["name"]: c for c in classify(_spec("sh688256"))}
    founder = cam["陈天石"]
    assert founder["kind"] == "insider" and founder["controller"] and not founder["state"]
    assert cam["北京中科算源资产管理有限公司"]["state"]                  # 中科院系：国资，不减持
    assert cam["张炜"]["kind"] == "free" and cam["张炜"]["pre_ipo"]       # IPO 前小股东：每 3 个月 1%
    smic = classify(_spec("sh688981"))
    assert not any("HKSCC" in c["name"] for c in smic)                     # H 股代持名义人不算 A 股流通盘
    mei = {c["name"][:6]: c for c in classify(_spec("sz000521"))}
    assert mei["长虹(香港)"]["kind"] == "insider" and mei["长虹(香港)"]["state"]   # 一致行动人随控股股东


def _insider(eng, sym, controller=True):
    m = eng.markets[sym]
    for a in m.agents:
        if isinstance(a, InsiderHolder) and bool(a.info.get("controller")) == controller and not a.info["state"]:
            return m, a
    raise AssertionError("no insider")


def test_insider_needs_plan_and_15_day_predisclosure(engine_factory):
    eng = engine_factory(["sh688256"])
    m, a = _insider(eng, "sh688256")
    reg = eng.regulator
    q = 10_000
    assert "未披露减持计划" in reg.pre_trade(m, a.aid, "G", SELL, q)
    d0 = m.day_index
    a.plan = {"announce_day": d0, "start_day": d0 + 15, "end_day": d0 + 75, "qty": 1_000_000, "sold": 0,
              "floor_c": 1}
    assert "15个交易日" in reg.pre_trade(m, a.aid, "G", SELL, q)
    m.day_index = d0 + 15
    assert reg.pre_trade(m, a.aid, "G", SELL, q) is None
    # rolling 3-month cap: 1% of total shares by centralized bidding
    cap = a.window_cap()
    a.sold_log = [(m.day_index - 10, cap - 5_000)]
    assert "1%" in reg.pre_trade(m, a.aid, "G", SELL, q)
    a.sold_log = [(m.day_index - 61, cap - 5_000)]                     # outside the window
    assert reg.pre_trade(m, a.aid, "G", SELL, q) is None
    m.day_index = d0 + 76
    assert "到期" in reg.pre_trade(m, a.aid, "G", SELL, q)


def test_controller_banned_when_below_book_value_or_no_dividend(engine_factory):
    eng = engine_factory(["sh688256"])
    m, a = _insider(eng, "sh688256")
    assert a.banned_reason(m) is None
    hold = dict(m.spec.holders)
    m.spec.holders = dict(hold, bps=m.prev_close / 100.0 * 2)              # 破净
    assert a.banned_reason(m) == "破净"
    m.spec.holders = dict(hold, dividends=[{"date": "2026-08-01", "plan": "不分配不转增"}])
    assert a.banned_reason(m) == "分红不达标"
    m.spec.holders = hold


def test_plan_announcement_is_public_news(engine_factory, monkeypatch):
    eng = engine_factory(["sh688256"])
    m, a = _insider(eng, "sh688256")
    monkeypatch.setattr(ev, "INSIDER_PLAN_HAZARD", 1.0)
    before = m.belief
    a.on_day_start(m)
    assert a.plan is not None and a.plan["start_day"] == m.day_index + 15
    ann = [x for x in m.announcements if x["kind"] == "减持计划"]
    assert ann and "15个交易日后" in ann[-1]["detail"]
    assert m.belief < before                                                # read as supply ahead
    from simcore import views as V
    assert any("减持计划" in n["title"] for n in V.news(eng, "sh688256"))
    assert V.profile(eng, "sh688256")["plans"]


def test_free_holder_sells_into_a_rally(engine_factory):
    eng = engine_factory(["sz000721"], seed=3)
    m = eng.markets["sz000721"]
    holders = [a for a in m.agents if isinstance(a, FreeHolder) and not a.info["state"]]
    assert holders
    a = holders[0]
    start = a.acct.h("sz000721").total
    a.cost_px = 0.5                                     # deep in profit
    a.active_until = m.day_index + 2                    # rally conditions met
    eng.run_until(R.T_0930 + 3600)
    assert a.acct.h("sz000721").total < start           # 涨到一定程度就有人跑
    assert a.sold_today <= int(start * ev.FREE_HOLDER_DAILY_FRAC * 2) + 100


def test_pre_ipo_small_holder_capped_at_one_percent(engine_factory):
    eng = engine_factory(["sh688256"])
    m = eng.markets["sh688256"]
    a = next(x for x in m.agents if isinstance(x, FreeHolder) and x.info["pre_ipo"])
    a.sold_log = [(m.day_index, a.window_cap())]
    assert "1%" in eng.regulator.pre_trade(m, a.aid, "G", SELL, 1000)
