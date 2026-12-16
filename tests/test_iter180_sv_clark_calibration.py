from backend.engine.microstructure import SimStockEngine
from backend.engine.stylized_facts import fit_fair_value_params, stylized_fidelity_score
from backend.models import StockMeta


def test_iter180_sv_clark_variance_conservation_and_poisson_jump_se():
    # 1. Coupled SV x Clark calibration caps vol_of_vol <= 0.42 and t_df >= 6.5 even on high-kurtosis stocks
    params = fit_fair_value_params(
        {
            "sigma_1m_bps": 15.0,
            "excess_kurtosis": 19.8,
            "abs_acf_1_5": 0.25,
            "jump_freq_pct": 2.3,
            "vol_p95_med_ratio": 3.5,
            "zero_vol_min_pct": 2.0,
        }
    )
    assert 0.24 <= params["vol_of_vol"] <= 0.42, f"Expected Clark-compensated vol_of_vol <= 0.42, got {params['vol_of_vol']}"
    assert params["t_df"] >= 6.5, f"Expected t_df >= 6.5, got {params['t_df']}"

    # 2. Poisson 1-sigma finite-sample jump SE on N=50 bars tolerates 0 vs 1.5% natural Poisson draw,
    #    while still penalizing extreme 12% jump blowup and vanishing at N=200
    base_live = {
        "n_minutes": 240.0,
        "sigma_1m_bps": 12.0,
        "excess_kurtosis": 4.0,
        "abs_acf_1_5": 0.18,
        "zero_ret_pct": 10.0,
        "acf1_ret": -0.05,
        "jump_freq_pct": 1.6,
        "vol_absret_corr": 0.45,
        "vol_p95_med_ratio": 3.2,
    }
    sim_short_zero = dict(base_live, n_minutes=50.0, jump_freq_pct=0.0)
    _, bd_short = stylized_fidelity_score(sim_short_zero, base_live)
    assert bd_short["jumps"] >= 85.0, f"0 jumps in 50m at 1.6% rate is normal Poisson draw, got {bd_short['jumps']}"

    sim_short_blowup = dict(base_live, n_minutes=50.0, jump_freq_pct=12.0)
    _, bd_blowup = stylized_fidelity_score(sim_short_blowup, base_live)
    assert bd_blowup["jumps"] == 0.0, f"12% jump blowup must still score 0.0, got {bd_blowup['jumps']}"

    sim_full_zero = dict(base_live, n_minutes=200.0, jump_freq_pct=0.0)
    _, bd_full = stylized_fidelity_score(sim_full_zero, base_live)
    assert bd_full["jumps"] < 35.0, f"At N=200, noise floor must vanish; got {bd_full['jumps']}"

    # 3. Normal-mode non-vacuum momentum drift cap prevents sector-impulse straight-line crash
    meta = StockMeta(
        symbol="sh688981", code="688981", name="中芯国际", market="SH", board="STAR",
        limit_pct=0.20, prev_close=120.0, limit_up=144.0, limit_down=96.0,
        float_cap_yi=2400.0, daily_turnover_yi=60.0,
    )
    eng = SimStockEngine(meta=meta, seed=180)
    eng._live_facts = dict(base_live, sigma_1m_bps=16.0)
    eng._target_sigma_1m_bps = 16.0
    eng.momentum = -0.008  # large impulse
    fv_before = eng.fair_value
    eng.step(dt_sec=0.5)
    # Single 0.5s step should not plummet by >1.0% solely from uncapped momentum drift
    step_drop_pct = abs(eng.fair_value - fv_before) / fv_before * 100.0
    assert step_drop_pct < 1.0, f"Single 0.5s NORMAL step drifted {step_drop_pct:.2f}%"
