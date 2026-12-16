from backend.engine.backtest import run_portfolio_backtest
from backend.models import KlineBar, PortfolioBacktestRequest


def _make_bars(base: float, drift_up: float, n: int = 45, vol_lots: int = 1200) -> list[KlineBar]:
    bars: list[KlineBar] = []
    px = base
    for i in range(n):
        if i < 16:
            px = round(px * 0.996, 2)
        elif i < 34:
            px = round(px * drift_up, 2)
        else:
            px = round(px * 0.985, 2)
        bars.append(
            KlineBar(
                time=f"2026-{(i // 20) + 1:02d}-{(i % 20) + 1:02d}",
                open=round(px * 0.998, 2),
                high=round(px * 1.009, 2),
                low=round(px * 0.991, 2),
                close=px,
                volume_lots=vol_lots,
                turnover=round(px * vol_lots * 100, 2),
            )
        )
    return bars


def test_iter198_portfolio_exact_capital_conservation_and_correlation_matrix():
    bars_map = {
        "sz000001": _make_bars(12.0, 1.014, vol_lots=5000),
        "sh600036": _make_bars(38.0, 1.012, vol_lots=5000),
        "sh601398": _make_bars(6.5, 1.011, vol_lots=5000),
        "sz300059": _make_bars(24.0, 1.018, vol_lots=5000),
    }
    names = {"sz000001": "平安银行", "sh600036": "招商银行", "sh601398": "工商银行", "sz300059": "东方财富"}

    # 1. Exact capital conservation: ¥100,000 across 4 stocks must stay ¥100,000 (¥25,000/sleeve), NOT inflate to ¥200,000!
    req_100k = PortfolioBacktestRequest(
        symbols=list(bars_map.keys()),
        strategy="MA_CROSS",
        initial_cash=100_000.0,
        params={"fast": 3.0, "slow": 8.0},
    )
    res_100k = run_portfolio_backtest(bars_map, names, req_100k)
    assert abs(res_100k.initial_cash - 100_000.0) < 0.05
    assert all(abs(sl.allocated_cash - 25_000.0) < 0.05 for sl in res_100k.sleeves)

    # 2. Correlation matrix is symmetric with 1.0 diagonal and bounded [-1, 1] off-diagonal
    cm = res_100k.correlation_matrix
    assert set(cm.keys()) == set(bars_map.keys())
    for s1 in bars_map:
        assert cm[s1][s1] == 1.0
        for s2 in bars_map:
            assert -1.0 <= cm[s1][s2] <= 1.0
            assert abs(cm[s1][s2] - cm[s2][s1]) < 1e-6


def test_iter198_portfolio_volume_impact_cost_forwarded_and_penalizes_large_capital():
    # Thin turnover bars so ¥20M portfolio incurs measurable Almgren-Chriss √POV impact cost
    bars_map = {
        "sz000001": _make_bars(15.0, 1.016, vol_lots=600),
        "sz300059": _make_bars(22.0, 1.018, vol_lots=600),
    }
    names = {"sz000001": "平安银行", "sz300059": "东方财富"}

    req_clean = PortfolioBacktestRequest(
        symbols=["sz000001", "sz300059"],
        strategy="MA_CROSS",
        initial_cash=20_000_000.0,
        params={"fast": 3.0, "slow": 8.0},
        volume_impact_enabled=False,
    )
    req_impact = PortfolioBacktestRequest(
        symbols=["sz000001", "sz300059"],
        strategy="MA_CROSS",
        initial_cash=20_000_000.0,
        params={"fast": 3.0, "slow": 8.0},
        volume_impact_enabled=True,
        max_bar_participation_pct=20.0,
    )
    res_clean = run_portfolio_backtest(bars_map, names, req_clean)
    res_impact = run_portfolio_backtest(bars_map, names, req_impact)

    assert res_clean.total_impact_cost_rmb == 0.0
    assert res_impact.total_impact_cost_rmb > 0.0
    assert res_impact.final_equity < res_clean.final_equity
