from __future__ import annotations

import math
import random
from typing import Optional

from backend.engine.backtest import (
    STRATEGY_NAMES,
    run_kline_backtest,
    run_parameter_optimization,
)
from backend.models import (
    BacktestOptimizeRequest,
    BacktestRequest,
    FeeConfig,
    KlineBar,
    MonteCarloHistBin,
    MonteCarloRequest,
    MonteCarloResponse,
    WalkForwardFoldResult,
    WalkForwardRequest,
    WalkForwardResponse,
)


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = max(0.0, min(1.0, q)) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def run_walk_forward_validation(
    bars: list[KlineBar],
    name: str,
    req: WalkForwardRequest,
    fee_config: Optional[FeeConfig] = None,
) -> WalkForwardResponse:
    """
    Institutional Walk-Forward Out-of-Sample (OOS) Validation:
    - Splits historical K-lines into chronological rolling Train -> Test folds with ZERO look-ahead leakage.
    - Runs in-sample parameter grid search on each Train fold and strictly evaluates best_params on the subsequent Test fold.
    - Computes compounded OOS return, Walk-Forward Efficiency (WFE), and Overfitting Risk classification.
    """
    n = len(bars)
    min_train = 30
    min_test = 25
    if n < min_train + min_test:
        raise ValueError(f"Walk-Forward 样本外检验至少需要 {min_train + min_test} 根历史 K 线（当前 {n} 根）")

    # Determine feasible fold count so every fold has >= 30 train bars and >= 25 strictly sequential OOS test bars
    max_feasible_folds = max(1, (n - min_train) // min_test)
    eff_folds = max(1, min(req.folds, max_feasible_folds))
    if eff_folds == 1:
        test_len = max(min_test, int(n * 0.35))
        train_len = n - test_len
        windows = [(0, train_len, train_len, n)]
    else:
        # Allocate last ~45%-60% of timeline across disjoint sequential OOS folds
        total_oos = max(eff_folds * min_test, int(n * 0.50))
        total_oos = min(total_oos, n - min_train)
        test_len = max(min_test, total_oos // eff_folds)
        first_test_start = n - eff_folds * test_len
        train_len = max(min_train, first_test_start)
        windows: list[tuple[int, int, int, int]] = []
        for k in range(eff_folds):
            t_start = first_test_start + k * test_len
            t_end = n if k == eff_folds - 1 else (t_start + test_len)
            tr_start = max(0, t_start - train_len)
            windows.append((tr_start, t_start, t_start, t_end))

    fold_results: list[WalkForwardFoldResult] = []
    oos_equity_mult = 1.0

    for idx, (tr_s, tr_e, te_s, te_e) in enumerate(windows, start=1):
        train_bars = bars[tr_s:tr_e]
        test_bars = bars[te_s:te_e]
        if len(train_bars) < 25 or len(test_bars) < 25:
            continue

        opt_req = BacktestOptimizeRequest(
            symbol=req.symbol,
            strategy=req.strategy,
            initial_cash=req.initial_cash,
            slippage_bps=req.slippage_bps,
            period=req.period,
            metric=req.metric,
            param_grid=req.param_grid,
            top_n=1,
        )
        opt = run_parameter_optimization(train_bars, name=name, req=opt_req, fee_config=fee_config)
        best_p = opt.best_params
        is_best = opt.candidates[0] if opt.candidates else None

        oos_bt = run_kline_backtest(
            test_bars,
            name=name,
            req=BacktestRequest(
                symbol=req.symbol,
                strategy=req.strategy,
                initial_cash=req.initial_cash,
                slippage_bps=req.slippage_bps,
                period=req.period,
                params=best_p,
                stop_loss_pct=req.stop_loss_pct,
                take_profit_pct=req.take_profit_pct,
            ),
            fee_config=fee_config,
        )
        oos_equity_mult *= max(0.01, 1.0 + oos_bt.total_return_pct / 100.0)

        fold_results.append(
            WalkForwardFoldResult(
                fold=idx,
                train_start=train_bars[0].time,
                train_end=train_bars[-1].time,
                test_start=test_bars[0].time,
                test_end=test_bars[-1].time,
                train_bars=len(train_bars),
                test_bars=len(test_bars),
                selected_params=best_p,
                is_return_pct=is_best.total_return_pct if is_best else 0.0,
                is_sharpe=is_best.sharpe_ratio if is_best else 0.0,
                is_max_drawdown_pct=is_best.max_drawdown_pct if is_best else 0.0,
                oos_return_pct=oos_bt.total_return_pct,
                oos_benchmark_pct=oos_bt.benchmark_return_pct,
                oos_sharpe=oos_bt.sharpe_ratio,
                oos_max_drawdown_pct=oos_bt.max_drawdown_pct,
                oos_trades=oos_bt.total_trades,
            )
        )

    if not fold_results:
        raise ValueError("未能构建有效的 Walk-Forward 训练/测试折叠窗口")

    n_f = len(fold_results)
    is_avg_ret = round(sum(f.is_return_pct for f in fold_results) / n_f, 2)
    is_avg_sh = round(sum(f.is_sharpe for f in fold_results) / n_f, 2)
    oos_avg_ret = round(sum(f.oos_return_pct for f in fold_results) / n_f, 2)
    oos_avg_sh = round(sum(f.oos_sharpe for f in fold_results) / n_f, 2)
    oos_comp_ret = round((oos_equity_mult - 1.0) * 100.0, 2)
    oos_worst_dd = round(max(f.oos_max_drawdown_pct for f in fold_results), 2)

    # Walk-Forward Efficiency (annualized-horizon normalized OOS return / IS return)
    avg_tr_bars = sum(f.train_bars for f in fold_results) / n_f
    avg_te_bars = sum(f.test_bars for f in fold_results) / n_f
    is_per_bar = is_avg_ret / max(1.0, avg_tr_bars)
    oos_per_bar = oos_avg_ret / max(1.0, avg_te_bars)
    if abs(is_per_bar) > 1e-6:
        wfe = round(max(-3.0, min(3.0, oos_per_bar / is_per_bar)), 3)
    else:
        wfe = 1.0 if oos_per_bar >= 0 else 0.0

    if wfe >= 0.55 and oos_comp_ret >= 0.0:
        risk_lbl = "低过拟合风险（样本外稳健）"
    elif wfe >= 0.20 or oos_comp_ret >= -3.0:
        risk_lbl = "中度样本外衰减（建议收敛超参自由度）"
    else:
        risk_lbl = "高过拟合风险（样本外显著退化）"

    return WalkForwardResponse(
        symbol=req.symbol,
        name=name,
        strategy=req.strategy,
        strategy_name=STRATEGY_NAMES.get(req.strategy, req.strategy),
        period=req.period,
        metric=req.metric,
        folds_completed=n_f,
        is_avg_return_pct=is_avg_ret,
        is_avg_sharpe=is_avg_sh,
        oos_compounded_return_pct=oos_comp_ret,
        oos_avg_return_pct=oos_avg_ret,
        oos_avg_sharpe=oos_avg_sh,
        oos_worst_drawdown_pct=oos_worst_dd,
        walk_forward_efficiency=wfe,
        overfit_risk_label=risk_lbl,
        folds=fold_results,
    )


def run_monte_carlo_simulation(
    bars: list[KlineBar],
    name: str,
    req: MonteCarloRequest,
    fee_config: Optional[FeeConfig] = None,
) -> MonteCarloResponse:
    """
    Monte-Carlo Bootstrap Trade / Bar-Return Resampler:
    - Runs baseline A-share backtest first, then resamples trade returns (or bar equity returns if <3 closed trades)
      with replacement across N simulated paths to estimate confidence bands (p05..p95), tail drawdown risk,
      probability of profit, and probability of ruin.
    """
    base = run_kline_backtest(
        bars,
        name=name,
        req=BacktestRequest(
            symbol=req.symbol,
            strategy=req.strategy,
            initial_cash=req.initial_cash,
            slippage_bps=req.slippage_bps,
            period=req.period,
            params=req.params,
            stop_loss_pct=req.stop_loss_pct,
            take_profit_pct=req.take_profit_pct,
        ),
        fee_config=fee_config,
    )

    if len(base.trades) >= 3:
        basis = "CLOSED_TRADES"
        samples = [max(-0.95, t.pnl_pct / 100.0) for t in base.trades]
    else:
        basis = "BAR_RETURNS"
        eqs = [pt.strategy_equity for pt in base.curve]
        samples = [
            max(-0.25, (eqs[i] - eqs[i - 1]) / eqs[i - 1])
            for i in range(1, len(eqs))
            if eqs[i - 1] > 0
        ]
        if not samples:
            samples = [0.0]

    rng = random.Random(req.seed)
    n_steps = len(samples)
    n_sims = int(req.simulations)
    init_c = float(req.initial_cash)
    ruin_lvl = init_c * (1.0 - req.ruin_threshold_pct / 100.0)

    # Record fan chart snapshots at up to 20 evenly spaced steps for UI/agent plotting
    fan_points = min(20, max(2, n_steps))
    fan_indices = sorted({max(0, min(n_steps - 1, int(round(k * (n_steps - 1) / (fan_points - 1))))) for k in range(fan_points)})
    step_buckets: dict[int, list[float]] = {idx: [] for idx in fan_indices}

    term_equities: list[float] = []
    max_dds: list[float] = []
    ruin_hits = 0

    for _ in range(n_sims):
        eq = init_c
        peak = init_c
        mdd = 0.0
        ruined = False
        for step_i in range(n_steps):
            r = samples[rng.randrange(n_steps)]
            eq = max(1.0, eq * (1.0 + r))
            if eq > peak:
                peak = eq
            dd_pct = ((peak - eq) / peak) * 100.0 if peak > 0 else 0.0
            if dd_pct > mdd:
                mdd = dd_pct
            if eq <= ruin_lvl or dd_pct >= req.ruin_threshold_pct:
                ruined = True
            if step_i in step_buckets:
                step_buckets[step_i].append(eq)
        term_equities.append(eq)
        max_dds.append(mdd)
        if ruined:
            ruin_hits += 1

    term_equities.sort()
    max_dds.sort()

    p05_eq = round(_percentile(term_equities, 0.05), 2)
    p25_eq = round(_percentile(term_equities, 0.25), 2)
    p50_eq = round(_percentile(term_equities, 0.50), 2)
    p75_eq = round(_percentile(term_equities, 0.75), 2)
    p95_eq = round(_percentile(term_equities, 0.95), 2)

    fan_p05: list[float] = [round(init_c, 2)]
    fan_p25: list[float] = [round(init_c, 2)]
    fan_p50: list[float] = [round(init_c, 2)]
    fan_p75: list[float] = [round(init_c, 2)]
    fan_p95: list[float] = [round(init_c, 2)]
    for idx in fan_indices:
        col = sorted(step_buckets[idx])
        fan_p05.append(round(_percentile(col, 0.05), 2))
        fan_p25.append(round(_percentile(col, 0.25), 2))
        fan_p50.append(round(_percentile(col, 0.50), 2))
        fan_p75.append(round(_percentile(col, 0.75), 2))
        fan_p95.append(round(_percentile(col, 0.95), 2))

    # Build 16-bin terminal return distribution histogram for visual density inspection
    term_rets_pct = [((e - init_c) / init_c) * 100.0 for e in term_equities]
    lo_r = min(term_rets_pct) if term_rets_pct else -5.0
    hi_r = max(term_rets_pct) if term_rets_pct else 5.0
    if hi_r - lo_r < 0.2:
        lo_r -= 1.0
        hi_r += 1.0
    n_bins = 16
    bin_w = (hi_r - lo_r) / n_bins
    counts = [0] * n_bins
    for rv in term_rets_pct:
        bi = int((rv - lo_r) / bin_w)
        if bi < 0:
            bi = 0
        elif bi >= n_bins:
            bi = n_bins - 1
        counts[bi] += 1
    hist_bins: list[MonteCarloHistBin] = []
    for bi in range(n_bins):
        b_lo = lo_r + bi * bin_w
        b_hi = b_lo + bin_w
        hist_bins.append(
            MonteCarloHistBin(
                bin_low_pct=round(b_lo, 2),
                bin_high_pct=round(b_hi, 2),
                bin_mid_pct=round(0.5 * (b_lo + b_hi), 2),
                count=counts[bi],
                prob_pct=round((counts[bi] / max(1, n_sims)) * 100.0, 2),
            )
        )

    prob_profit = round((sum(1 for e in term_equities if e > init_c) / n_sims) * 100.0, 2)
    prob_ruin = round((ruin_hits / n_sims) * 100.0, 2)

    return MonteCarloResponse(
        symbol=req.symbol,
        name=name,
        strategy=req.strategy,
        strategy_name=STRATEGY_NAMES.get(req.strategy, req.strategy),
        period=req.period,
        simulations=n_sims,
        resampling_basis=basis,  # type: ignore[arg-type]
        sample_count=n_steps,
        initial_cash=round(init_c, 2),
        baseline_return_pct=base.total_return_pct,
        baseline_max_drawdown_pct=base.max_drawdown_pct,
        p05_terminal_equity=p05_eq,
        p25_terminal_equity=p25_eq,
        p50_terminal_equity=p50_eq,
        p75_terminal_equity=p75_eq,
        p95_terminal_equity=p95_eq,
        p05_return_pct=round(((p05_eq - init_c) / init_c) * 100.0, 2),
        p50_return_pct=round(((p50_eq - init_c) / init_c) * 100.0, 2),
        p95_return_pct=round(((p95_eq - init_c) / init_c) * 100.0, 2),
        p50_max_drawdown_pct=round(_percentile(max_dds, 0.50), 2),
        p95_max_drawdown_pct=round(_percentile(max_dds, 0.95), 2),
        prob_profit_pct=prob_profit,
        prob_ruin_pct=prob_ruin,
        ruin_threshold_pct=req.ruin_threshold_pct,
        fan_percentiles={"p05": fan_p05, "p25": fan_p25, "p50": fan_p50, "p75": fan_p75, "p95": fan_p95},
        return_histogram=hist_bins,
    )
