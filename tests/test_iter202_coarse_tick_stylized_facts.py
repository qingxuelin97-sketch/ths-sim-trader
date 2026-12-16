from backend.engine.stylized_facts import effective_deseasonalization_mult, stylized_fidelity_score


def test_iter202_coarse_tick_penny_stock_deseasonalization_and_epps_threshold():
    """
    Coarse-tick penny stocks (e.g. ¥1.02 ST stock where 1 tick = 98bp) are lattice-quantized to {0, ±1 tick}:
    1) Early-session opening seasonality divisor must be dampened so dead-on 57.7bp vs 56.0bp scores >=90 (not 67.9).
    2) Near-zero binary-tick Epps-Epps noise (live vol_absret_corr = 0.058 with 67% zero returns) must not drag score to 0.
    3) Genuine blowup (260bp) or flatline (0bp) must still score 0.0 on sigma.
    4) Normal fine-tick stocks (tick_bps <= 30) retain exact full deseasonalization (Iter 183 invariant).
    """
    # Fine-tick normal stock (tick_bps = 0.5bp): unchanged full deseasonalization
    assert abs(effective_deseasonalization_mult(2.65, 20, 240, tick_bps=0.5) - 2.65) < 1e-6

    # Coarse-tick penny stock (tick_bps = 98bp): dampened deseasonalization
    eff_penny = effective_deseasonalization_mult(1.65, 15, 241, tick_bps=98.0)
    assert 1.0 < eff_penny < 1.25, f"Expected dampened penny-stock multiplier, got {eff_penny}"

    live_penny = {
        "n_minutes": 241.0,
        "sigma_1m_bps": 56.0,
        "excess_kurtosis": 0.05,
        "abs_acf_1_5": 0.03,
        "zero_ret_pct": 67.2,
        "acf1_ret": -0.35,
        "jump_freq_pct": 0.0,
        "vol_absret_corr": 0.058,
        "vol_p95_med_ratio": 6.5,
        "tick_bps": 97.1,
    }
    sim_penny_accurate = {
        "n_minutes": 15.0,
        "sigma_1m_bps": 57.7,
        "excess_kurtosis": -0.35,
        "abs_acf_1_5": -0.05,
        "zero_ret_pct": 66.7,
        "acf1_ret": -0.18,
        "jump_freq_pct": 0.0,
        "vol_absret_corr": 0.55,
        "vol_p95_med_ratio": 4.2,
        "tick_bps": 98.0,
    }
    sc_ok, parts_ok = stylized_fidelity_score(sim_penny_accurate, live_penny, sim_uvol_mean=1.65)
    assert parts_ok["sigma"] >= 95.0, f"Accurate penny sigma 57.7 vs 56.0 should score >=95, got {parts_ok}"
    assert "vol_absret" not in parts_ok, f"Noise-level 0.058 binary-tick Epps corr should be omitted: {parts_ok}"
    assert sc_ok >= 85.0, f"Expected accurate penny stock >=85, got {sc_ok} ({parts_ok})"

    # Genuine blowup or flatline must still score 0 on sigma
    sim_blowup = dict(sim_penny_accurate, sigma_1m_bps=260.0)
    _, parts_blow = stylized_fidelity_score(sim_blowup, live_penny, sim_uvol_mean=1.65)
    assert parts_blow["sigma"] == 0.0

    sim_flat = dict(sim_penny_accurate, sigma_1m_bps=0.0)
    _, parts_flat = stylized_fidelity_score(sim_flat, live_penny, sim_uvol_mean=1.65)
    assert parts_flat["sigma"] == 0.0
