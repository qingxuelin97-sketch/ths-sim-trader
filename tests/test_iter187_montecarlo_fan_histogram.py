from __future__ import annotations

import math

from backend.engine.walkforward import run_monte_carlo_simulation
from backend.models import KlineBar, MonteCarloRequest


def test_iter187_montecarlo_5band_fan_cone_and_exact_return_histogram():
    bars: list[KlineBar] = []
    px = 100.0
    for i in range(140):
        # Oscillating upward trend so MA_CROSS produces multiple closed trades
        wave = math.sin(i / 6.0) * 1.4 + 0.12
        nxt = max(50.0, round(px * (1.0 + wave / 100.0), 2))
        hi = round(max(px, nxt) * 1.012, 2)
        lo = round(min(px, nxt) * 0.988, 2)
        bars.append(
            KlineBar(
                time=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                open=px,
                high=hi,
                low=lo,
                close=nxt,
                volume_lots=10000 + i * 50,
                turnover=nxt * (10000 + i * 50) * 100.0,
            )
        )
        px = nxt

    req = MonteCarloRequest(
        symbol="sh600519",
        strategy="MA_CROSS",
        period="1d",
        initial_cash=1_000_000.0,
        simulations=400,
        seed=42,
    )
    res = run_monte_carlo_simulation(bars, name="贵州茅台", req=req)

    # 1. All 5 nested percentile fan bands must exist with matching lengths and strict ordering p05 <= p25 <= p50 <= p75 <= p95
    fp = res.fan_percentiles
    for k in ("p05", "p25", "p50", "p75", "p95"):
        assert k in fp and len(fp[k]) >= 3, f"Missing or short fan band {k}"
    n = len(fp["p50"])
    for i in range(n):
        assert fp["p05"][i] <= fp["p25"][i] <= fp["p50"][i] <= fp["p75"][i] <= fp["p95"][i]

    # 2. Exact 16-bin terminal return histogram conserving 100% of simulation paths
    hist = res.return_histogram
    assert len(hist) == 16
    assert sum(b.count for b in hist) == 400
    assert abs(sum(b.prob_pct for b in hist) - 100.0) <= 0.35
    for i in range(len(hist) - 1):
        assert hist[i].bin_high_pct <= hist[i + 1].bin_low_pct + 0.02
