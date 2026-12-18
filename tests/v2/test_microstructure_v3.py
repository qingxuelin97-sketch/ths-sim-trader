"""Tests for anti-spoofing LOB, 4-session regimes, adversarial retail, and 5-level stock surveillance."""
from __future__ import annotations

from types import SimpleNamespace

from simcore import rules as R
from simcore.book import BUY
from simcore.regulation import Regulator
from simcore.retail import RetailPopulation, TYPE_CN


def test_anti_spoofing_discounts_lone_giant_fresh_bid(engine_factory):
    eng = engine_factory(["sz000721"], cash=1e9)
    eng.run_until(R.T_0930 + 300)
    m = eng.markets["sz000721"]
    bid = m.book.best_bid()
    assert bid is not None
    raw_before = m.book.qty_at(BUY, bid)
    # Drop a lone huge resting bid (unexecuted) at bid1
    r = eng.place_order("000721", "BUY", "LIMIT", bid / 100.0, 1_000_000)
    assert r["ok"], r
    raw_after = m.book.qty_at(BUY, bid)
    eff_after = m.effective_qty_at(BUY, bid)
    assert raw_after >= raw_before + 1_000_000
    # Effective weight should be heavily discounted (<35% of raw wall) and spoof_pressure high
    assert eff_after < 0.35 * raw_after
    assert m.spoof_pressure(BUY) > 0.55


def test_four_session_regimes_distinct_rhythm():
    k_open, p_open = R.session_regime(R.T_0930 + 600)
    k_mid, p_mid = R.session_regime(R.T_0930 + 90 * 60)
    k_close, p_close = R.session_regime(R.T_1457 - 600)
    assert k_open == "OPEN_PRIME" and k_mid == "MIDDAY_LULL" and k_close == "CLOSE_FOCUS"
    assert p_open["watch"] > p_mid["watch"] * 2.5
    assert p_close["watch"] > p_mid["watch"] * 2.0
    assert p_mid["react"] > p_open["react"] * 3.0
    assert p_mid["herd"] < p_open["herd"] * 0.3


def test_adversarial_retail_types_and_wolf_crying_trust(engine_factory):
    eng = engine_factory(["sz000721"])
    m = eng.markets["sz000721"]
    ret = next(a for a in m.agents if isinstance(a, RetailPopulation))
    summary = ret.type_summary(m.prev_close / 100.0)
    for name in ("蹭车博一点", "排板抢跑", "翘板反抽", "底部潜伏"):
        assert name in summary and summary[name]["accounts"] > 0
    assert len(TYPE_CN) == 9
    # Simulate a failed spike (骗炮) -> crowd trust decays
    ret._spike_t = 1000.0
    ret._spike_base = 10.0
    ret._spike_peak = 10.5
    m.t = 1300.0
    m.last = 1010
    for o in list(m.book.orders.values()):
        m.cancel(o.oid, force=True)
    ret._track_trust(m)
    assert ret.trust < 0.9


def test_real_stock_level_measures_replace_five_levels():
    """异常波动 → 严重异常波动（主板 10 日内 3 次同向）→ 核查公告/可能停牌核查；不再有编造的
    “Lv.5 单户限买 30 万股”，暂停融资买入只由融资余额 25% 规则触发。"""
    eng = SimpleNamespace(day_index=0)
    reg = Regulator(eng)
    pc = 1000
    kinds, levels_seen = [], []
    for d in range(12):
        eng.day_index = d
        last = int(round(pc * 1.10))
        m = SimpleNamespace(
            sym="sz000721", prev_close=pc, last_or_prev=lambda v=last: v,
            spec=SimpleNamespace(board="MAIN", name="测试妖股"), date=f"2026-12-{10 + d:02d}",
        )
        ann = reg.end_of_day(m, 0.0)
        if ann:
            kinds.append(ann["kind"])
            levels_seen.append(ann["level"])
        pc = last
    assert "异常波动" in kinds and "严重异常波动" in kinds
    assert 1 in levels_seen and (2 in levels_seen or 3 in levels_seen)
    assert max(levels_seen) <= 3
    info = reg.stock_tier_info("sz000721")
    assert info["daily_buy_cap"] is None                       # 编造的单户限买已删除
    assert info["margin_banned"] is False                      # 价格异动本身不暂停融资
    sev = next(a for a in reg.announcements if a["kind"] == "严重异常波动")
    assert "核查" in sev["detail"]
