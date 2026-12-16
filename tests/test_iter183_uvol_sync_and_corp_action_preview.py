from __future__ import annotations

from backend.engine.account import PositionLedger
from backend.engine.manager import MarketManager
from backend.engine.stylized_facts import stylized_fidelity_score


def test_iter183_uvol_deseasonalization_widened_and_corp_action_preview_read_only():
    # 1. High empirical opening burst (e.g. 2.65x full-day RMS) should de-seasonalize accurately up to 2.85x
    live_f = {
        "n_minutes": 240,
        "sigma_1m_bps": 12.0,
        "excess_kurtosis": 3.0,
        "abs_acf_1_5": 0.12,
        "zero_ret_pct": 5.0,
        "acf1_ret": 0.0,
        "jump_freq_pct": 0.8,
        "vol_absret_corr": 0.45,
        "vol_p95_med_ratio": 3.5,
    }
    sim_f = dict(live_f, n_minutes=20, sigma_1m_bps=12.0 * 2.65)
    sc_high, parts_high = stylized_fidelity_score(sim_f, live_f, sim_uvol_mean=2.65)
    assert parts_high["sigma"] >= 99.0, f"Expected exact de-seasonalized sigma closeness >=99, got {parts_high}"
    assert sc_high >= 95.0

    # 2. Pure read-only corporate action preview (unheld hypothetical 1000 shares vs actual held position)
    mgr = MarketManager()
    sym = "sh600519"
    assert sym in mgr.sim_engines
    eng = mgr.sim_engines[sym]
    pre_price_before = eng.last_price_cents
    cash_before = mgr.account.available_cash

    # Case A: No holding -> hypothetical 1000-share preview with 20% dividend tax (UNDER_1M)
    mgr.account.positions.pop(sym, None)
    p_unheld = mgr.preview_corporate_action(sym, cash_per_10=10.0, bonus_per_10=5.0, holding_period="UNDER_1M")
    assert p_unheld.has_position is False
    assert p_unheld.preview_shares == 1000
    assert p_unheld.bonus_shares_added == 500
    assert p_unheld.held_shares_after == 1500
    assert p_unheld.tax_rate_pct == 20.0
    assert p_unheld.gross_dividend_rmb == 1000.0
    assert p_unheld.dividend_tax_rmb == 200.0
    assert p_unheld.net_dividend_rmb == 800.0
    assert p_unheld.ex_ref_price < p_unheld.pre_ex_price
    assert p_unheld.ex_gap_pct < 0
    assert p_unheld.new_limit_up > p_unheld.ex_ref_price > p_unheld.new_limit_down > 0
    # Strict zero-mutation invariant
    assert eng.last_price_cents == pre_price_before
    assert mgr.account.available_cash == cash_before
    assert sym not in mgr.account.positions

    # Case B: Actual holding -> exact position preview with 0% tax (OVER_1Y)
    pl = PositionLedger(symbol=sym, name=mgr.metas[sym].name)
    pl.total_qty = 400
    pl.total_cost = 400 * 1500.0
    mgr.account.positions[sym] = pl
    p_held = mgr.preview_corporate_action(sym, cash_per_10=20.0, bonus_per_10=10.0, holding_period="OVER_1Y")
    assert p_held.has_position is True
    assert p_held.preview_shares == 400
    assert p_held.bonus_shares_added == 400
    assert p_held.held_shares_after == 800
    assert p_held.tax_rate_pct == 0.0
    assert p_held.gross_dividend_rmb == 800.0
    assert p_held.dividend_tax_rmb == 0.0
    assert p_held.net_dividend_rmb == 800.0
    assert p_held.avg_cost_before == 1500.0
    assert abs(p_held.avg_cost_after - round((400 * 1500.0 - 800.0) / 800.0, 2)) <= 0.02
    # Still zero mutation
    assert mgr.account.positions[sym].total_qty == 400
    assert eng.last_price_cents == pre_price_before
    assert mgr.account.available_cash == cash_before
