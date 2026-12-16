from __future__ import annotations

import math
import time
from typing import Optional

from backend.models import (
    FrontierPoint,
    KlineBar,
    OptimizedAssetAllocation,
    PortfolioOptimizeRequest,
    PortfolioOptimizeResponse,
    StockMeta,
)


def _mat_vec(cov: list[list[float]], w: list[float]) -> list[float]:
    n = len(w)
    return [sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]


def _quad_form(cov: list[list[float]], w: list[float]) -> float:
    cw = _mat_vec(cov, w)
    return max(1e-12, sum(w[i] * cw[i] for i in range(len(w))))


def _project_box_simplex(v: list[float], lo: float, hi: float) -> list[float]:
    """Exact Euclidean projection onto {w: sum(w)=1, lo <= w_i <= hi} via bisection."""
    n = len(v)
    lo_c = min(lo, 1.0 / n)
    hi_c = max(hi, 1.0 / n)

    low_lam = min(x - hi_c for x in v) - 1.0
    high_lam = max(x - lo_c for x in v) + 1.0
    for _ in range(60):
        mid = 0.5 * (low_lam + high_lam)
        s = sum(max(lo_c, min(hi_c, x - mid)) for x in v)
        if s > 1.0:
            low_lam = mid
        else:
            high_lam = mid
    lam = 0.5 * (low_lam + high_lam)
    w = [max(lo_c, min(hi_c, x - lam)) for x in v]
    sw = sum(w)
    return [x / sw for x in w] if sw > 1e-12 else [1.0 / n] * n


def _solve_min_vol(cov: list[list[float]], lo: float, hi: float) -> list[float]:
    n = len(cov)
    w = _project_box_simplex([1.0 / n] * n, lo, hi)
    # Lipschitz constant bound = 2 * trace(cov)
    L = max(1e-6, 2.0 * sum(cov[i][i] for i in range(n)))
    lr = 1.0 / L
    for _ in range(260):
        cw = _mat_vec(cov, w)
        grad = [2.0 * cw[i] for i in range(n)]
        w_new = _project_box_simplex([w[i] - lr * grad[i] for i in range(n)], lo, hi)
        if sum(abs(w_new[i] - w[i]) for i in range(n)) < 1e-9:
            w = w_new
            break
        w = w_new
    return w


def _solve_mean_variance(
    mu: list[float],
    cov: list[list[float]],
    risk_aversion: float,
    lo: float,
    hi: float,
) -> list[float]:
    """Maximize w^T mu - 0.5 * risk_aversion * w^T cov w over box-simplex."""
    n = len(mu)
    w = _project_box_simplex([1.0 / n] * n, lo, hi)
    L = max(1e-6, risk_aversion * sum(cov[i][i] for i in range(n)) + 0.5)
    lr = 0.85 / L
    for _ in range(280):
        cw = _mat_vec(cov, w)
        grad = [mu[i] - risk_aversion * cw[i] for i in range(n)]
        w_new = _project_box_simplex([w[i] + lr * grad[i] for i in range(n)], lo, hi)
        if sum(abs(w_new[i] - w[i]) for i in range(n)) < 1e-9:
            w = w_new
            break
        w = w_new
    return w


def _solve_max_sharpe(
    mu: list[float],
    cov: list[list[float]],
    rf: float,
    lo: float,
    hi: float,
) -> list[float]:
    n = len(mu)

    def _sharpe(w: list[float]) -> float:
        ret = sum(w[i] * mu[i] for i in range(n))
        vol = math.sqrt(_quad_form(cov, w))
        return (ret - rf) / max(1e-9, vol)

    # Multi-start from equal weight, min-vol, and several MV frontier points
    candidates = [
        _project_box_simplex([1.0 / n] * n, lo, hi),
        _solve_min_vol(cov, lo, hi),
    ]
    for gamma in (0.5, 1.5, 4.0, 10.0, 25.0):
        candidates.append(_solve_mean_variance(mu, cov, gamma, lo, hi))

    best_w = max(candidates, key=_sharpe)
    # Local projected gradient refinement on exact Sharpe gradient
    w = list(best_w)
    for step_i in range(220):
        cw = _mat_vec(cov, w)
        var = max(1e-12, sum(w[i] * cw[i] for i in range(n)))
        vol = math.sqrt(var)
        ex_ret = sum(w[i] * mu[i] for i in range(n)) - rf
        # d/dw [(w^T mu - rf) / vol] = (mu * vol - ex_ret * (cw / vol)) / var
        grad = [(mu[i] * vol - ex_ret * (cw[i] / vol)) / var for i in range(n)]
        gnorm = math.sqrt(sum(g * g for g in grad))
        if gnorm < 1e-10:
            break
        lr = 0.08 / (1.0 + step_i * 0.03)
        w_try = _project_box_simplex([w[i] + lr * (grad[i] / gnorm) for i in range(n)], lo, hi)
        if _sharpe(w_try) > _sharpe(w) + 1e-10:
            w = w_try
        else:
            w_small = _project_box_simplex([w[i] + (lr * 0.25) * (grad[i] / gnorm) for i in range(n)], lo, hi)
            if _sharpe(w_small) > _sharpe(w):
                w = w_small
    return w if _sharpe(w) >= _sharpe(best_w) else best_w


def _solve_risk_parity(cov: list[list[float]], lo: float, hi: float) -> list[float]:
    """Equal Risk Contribution (ERC): equalize w_i * (Sigma w)_i / (w^T Sigma w) across all N assets."""
    n = len(cov)
    inv_v = [1.0 / max(1e-6, math.sqrt(cov[i][i])) for i in range(n)]
    s0 = sum(inv_v)
    w = _project_box_simplex([x / s0 for x in inv_v], lo, hi)
    target = 1.0 / n
    for _ in range(300):
        cw = _mat_vec(cov, w)
        var = max(1e-12, sum(w[i] * cw[i] for i in range(n)))
        rc = [(w[i] * cw[i]) / var for i in range(n)]
        err = max(abs(r - target) for r in rc)
        if err < 1e-5:
            break
        # Multiplicative Roncalli damping update + projection onto box simplex
        raw = [w[i] * ((target / max(1e-9, rc[i])) ** 0.35) for i in range(n)]
        sr = sum(raw)
        w_next = _project_box_simplex([x / sr for x in raw], lo, hi)
        if sum(abs(w_next[i] - w[i]) for i in range(n)) < 1e-8:
            w = w_next
            break
        w = w_next
    return w


def _solve_max_diversification(cov: list[list[float]], lo: float, hi: float) -> list[float]:
    """Maximize Choueifaty Diversification Ratio DR(w) = (w^T sigma) / sqrt(w^T Sigma w)."""
    n = len(cov)
    sigs = [math.sqrt(max(1e-12, cov[i][i])) for i in range(n)]
    # Notice DR(w) has the exact same fractional structure as Sharpe with mu = sigs and rf = 0!
    return _solve_max_sharpe(sigs, cov, rf=0.0, lo=lo, hi=hi)


def optimize_portfolio(
    metas: dict[str, StockMeta],
    bars_by_symbol: dict[str, list[KlineBar]],
    req: PortfolioOptimizeRequest,
) -> PortfolioOptimizeResponse:
    """
    Institutional Long-Only A-Share Portfolio Optimizer:
    - Exact trading-date alignment across symbols.
    - Adaptive Ledoit-Wolf shrinkage covariance matrix (guaranteed positive-definite, low estimation error).
    - Supports MAX_SHARPE, MIN_VOLATILITY, RISK_PARITY (ERC), and MAX_DIVERSIFICATION with min/max single-name bounds.
    - Generates a 10-point Markowitz Efficient Frontier & direct Rebalance target weights.
    """
    syms = [s for s, bl in bars_by_symbol.items() if len(bl) >= 12]
    if len(syms) < 2:
        raise ValueError("组合优化至少需要 2 个有效历史 K 线标的")

    ret_maps: dict[str, dict[str, float]] = {}
    for s in syms:
        bars = bars_by_symbol[s]
        rmap: dict[str, float] = {}
        for i in range(1, len(bars)):
            p0, p1 = bars[i - 1].close, bars[i].close
            if p0 > 0 and p1 > 0:
                rmap[bars[i].time[:10]] = (p1 - p0) / p0
        ret_maps[s] = rmap

    common = set(ret_maps[syms[0]].keys())
    for s in syms[1:]:
        common &= set(ret_maps[s].keys())
    dates = sorted(common)[-req.lookback_days :]
    t_len = len(dates)
    if t_len < 10:
        raise ValueError(f"标的公共重叠交易日不足（仅 {t_len} 日，至少需要 10 日）")

    n = len(syms)
    mat = [[ret_maps[s][d] for d in dates] for s in syms]
    means_d = [sum(row) / t_len for row in mat]
    # Annualized expected returns (gently Winsorized to [-45%, +80%] to prevent noisy short-window corner solutions)
    mu = [max(-0.45, min(0.80, m * 242.0)) for m in means_d]

    # Sample annualized covariance
    sample_cov: list[list[float]] = [[0.0] * n for _ in range(n)]
    denom = max(1, t_len - 1)
    for i in range(n):
        for j in range(i, n):
            c = sum((mat[i][k] - means_d[i]) * (mat[j][k] - means_d[j]) for k in range(t_len)) / denom
            ann_c = c * 242.0
            sample_cov[i][j] = ann_c
            sample_cov[j][i] = ann_c

    # Adaptive Ledoit-Wolf diagonal shrinkage
    alpha = (
        float(req.shrinkage_alpha)
        if req.shrinkage_alpha is not None
        else round(min(0.45, max(0.12, n / (t_len + n))), 3)
    )
    cov: list[list[float]] = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                cov[i][j] = max(1e-5, sample_cov[i][j])
            else:
                cov[i][j] = (1.0 - alpha) * sample_cov[i][j]

    lo = max(0.0, req.min_weight_pct / 100.0)
    hi = min(1.0, req.max_weight_pct / 100.0)
    if lo * n > 1.0:
        lo = 1.0 / n
    if hi * n < 1.0:
        hi = 1.0 / n
    rf = req.risk_free_rate_pct / 100.0

    if req.objective == "MIN_VOLATILITY":
        w = _solve_min_vol(cov, lo, hi)
    elif req.objective == "MAX_SHARPE":
        w = _solve_max_sharpe(mu, cov, rf, lo, hi)
    elif req.objective == "MAX_DIVERSIFICATION":
        w = _solve_max_diversification(cov, lo, hi)
    else:
        w = _solve_risk_parity(cov, lo, hi)

    def _port_stats(wt: list[float]) -> tuple[float, float, float, float]:
        p_ret = sum(wt[i] * mu[i] for i in range(n))
        p_var = _quad_form(cov, wt)
        p_vol = math.sqrt(p_var)
        p_sh = (p_ret - rf) / max(1e-9, p_vol)
        w_sig = sum(wt[i] * math.sqrt(cov[i][i]) for i in range(n))
        dr = w_sig / max(1e-9, p_vol)
        return p_ret, p_vol, p_sh, dr

    p_ret, p_vol, p_sh, p_dr = _port_stats(w)
    cw = _mat_vec(cov, w)
    p_var = max(1e-12, sum(w[i] * cw[i] for i in range(n)))

    allocs: list[OptimizedAssetAllocation] = []
    rebal_map: dict[str, float] = {}
    for i, s in enumerate(syms):
        m = metas.get(s)
        marg_risk = cw[i] / max(1e-9, p_vol)
        rc_pct = ((w[i] * cw[i]) / p_var) * 100.0
        rebal_map[s] = round(w[i], 4)
        allocs.append(
            OptimizedAssetAllocation(
                symbol=s,
                name=m.name if m else s,
                weight_pct=round(w[i] * 100.0, 2),
                expected_ann_return_pct=round(mu[i] * 100.0, 2),
                ann_vol_pct=round(math.sqrt(cov[i][i]) * 100.0, 2),
                marginal_risk_pct=round(marg_risk * 100.0, 2),
                risk_contribution_pct=round(rc_pct, 2),
            )
        )
    allocs.sort(key=lambda a: a.weight_pct, reverse=True)

    # Trace smooth 14-point Pareto-efficient Markowitz Frontier from Min-Vol to high-return corner
    gammas = [120.0, 60.0, 30.0, 16.0, 9.0, 5.5, 3.2, 1.9, 1.1, 0.65, 0.35, 0.18, 0.08, 0.02]
    raw_frontier: list[FrontierPoint] = []
    seen_pts: set[tuple[float, float]] = set()
    for g in gammas:
        wf = _solve_mean_variance(mu, cov, g, lo, hi)
        fr, fv, fsh, _ = _port_stats(wf)
        key = (round(fv * 100.0, 2), round(fr * 100.0, 2))
        if key in seen_pts:
            continue
        seen_pts.add(key)
        raw_frontier.append(
            FrontierPoint(
                ann_vol_pct=key[0],
                expected_ann_return_pct=key[1],
                sharpe_ratio=round(fsh, 3),
                weights_pct={s: round(wf[i] * 100.0, 2) for i, s in enumerate(syms)},
            )
        )
    raw_frontier.sort(key=lambda pt: (pt.ann_vol_pct, -pt.expected_ann_return_pct))
    # Keep strictly upper Pareto-efficient envelope (non-decreasing return as volatility rises)
    frontier: list[FrontierPoint] = []
    best_ret = -1e9
    for pt in raw_frontier:
        if pt.expected_ann_return_pct >= best_ret - 1e-6:
            frontier.append(pt)
            best_ret = pt.expected_ann_return_pct

    return PortfolioOptimizeResponse(
        timestamp=time.time(),
        objective=req.objective,
        aligned_days=t_len,
        shrinkage_alpha=alpha,
        risk_free_rate_pct=req.risk_free_rate_pct,
        expected_ann_return_pct=round(p_ret * 100.0, 2),
        ann_vol_pct=round(p_vol * 100.0, 2),
        sharpe_ratio=round(p_sh, 3),
        diversification_ratio=round(p_dr, 3),
        allocations=allocs,
        efficient_frontier=frontier,
        rebalance_target_weights=rebal_map,
    )
