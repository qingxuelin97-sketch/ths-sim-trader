from __future__ import annotations

import itertools
import math
from typing import Optional

from backend.engine.rules import calc_fees, get_market_board_limit
from backend.models import (
    BacktestOptimizeCandidate,
    BacktestOptimizeRequest,
    BacktestOptimizeResponse,
    BacktestPoint,
    BacktestRequest,
    BacktestResponse,
    BacktestTrade,
    FeeConfig,
    KlineBar,
    PortfolioBacktestRequest,
    PortfolioBacktestResponse,
    PortfolioSleeveSummary,
    Side,
)

STRATEGY_NAMES = {
    "MA_CROSS": "双均线趋势跟踪 (MA Fast/Slow)",
    "MACD_CROSS": "MACD 动能金叉死叉",
    "KDJ_OVERSOLD": "KDJ 超卖反转波段",
    "BOLL_MEANREV": "布林带均值回归",
    "RSI_MEANREV": "RSI 强弱超买超卖回归",
    "VOLUME_BREAKOUT": "量价齐升突破趋势 (Donchian+放量)",
}

DEFAULT_STRATEGY_PARAMS: dict[str, dict[str, float]] = {
    "MA_CROSS": {"fast": 5.0, "slow": 20.0},
    "MACD_CROSS": {"fast": 12.0, "slow": 26.0, "signal": 9.0},
    "KDJ_OVERSOLD": {"period": 9.0, "buy_j": 42.0, "sell_j": 80.0},
    "BOLL_MEANREV": {"period": 20.0, "std_mult": 2.0},
    "RSI_MEANREV": {"period": 14.0, "oversold": 32.0, "overbought": 68.0},
    "VOLUME_BREAKOUT": {"lookback": 15.0, "vol_mult": 1.4, "exit_lookback": 8.0},
}

DEFAULT_PARAM_GRIDS: dict[str, dict[str, list[float]]] = {
    "MA_CROSS": {"fast": [3.0, 5.0, 8.0, 10.0], "slow": [15.0, 20.0, 30.0, 40.0]},
    "MACD_CROSS": {"fast": [8.0, 12.0], "slow": [20.0, 26.0], "signal": [6.0, 9.0]},
    "KDJ_OVERSOLD": {"period": [6.0, 9.0, 14.0], "buy_j": [30.0, 42.0], "sell_j": [75.0, 90.0]},
    "BOLL_MEANREV": {"period": [14.0, 20.0, 26.0], "std_mult": [1.5, 2.0, 2.5]},
    "RSI_MEANREV": {"period": [6.0, 12.0, 14.0], "oversold": [25.0, 32.0, 38.0], "overbought": [65.0, 75.0]},
    "VOLUME_BREAKOUT": {"lookback": [10.0, 15.0, 20.0], "vol_mult": [1.2, 1.5, 1.8], "exit_lookback": [5.0, 8.0]},
}


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    p = max(1, int(period))
    k = 2.0 / (p + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _sma(values: list[float], period: int) -> list[Optional[float]]:
    p = max(1, int(period))
    out: list[Optional[float]] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= p:
            running -= values[i - p]
        out.append(running / p if i >= p - 1 else None)
    return out


def _rsi(closes: list[float], period: int) -> list[Optional[float]]:
    p = max(2, int(period))
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n <= p:
        return out
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, p + 1):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_g = sum(gains) / p
    avg_l = sum(losses) / p
    out[p] = 100.0 if avg_l < 1e-12 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    for i in range(p + 1, n):
        diff = closes[i] - closes[i - 1]
        g = max(0.0, diff)
        l = max(0.0, -diff)
        avg_g = (avg_g * (p - 1) + g) / p
        avg_l = (avg_l * (p - 1) + l) / p
        out[i] = 100.0 if avg_l < 1e-12 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    return out


def _resolve_params(strategy: str, custom: Optional[dict[str, float]]) -> dict[str, float]:
    base = dict(DEFAULT_STRATEGY_PARAMS.get(strategy, {}))
    if custom:
        for k, v in custom.items():
            try:
                base[k] = float(v)
            except Exception:
                pass
    return base


def _compute_signals(
    bars: list[KlineBar],
    strategy: str,
    params: Optional[dict[str, float]] = None,
) -> tuple[list[tuple[Optional[str], str]], dict[str, float]]:
    """Compute per-bar ('BUY' | 'SELL' | None, reason) signals strictly without look-ahead bias."""
    n = len(bars)
    closes = [b.close for b in bars]
    signals: list[tuple[Optional[str], str]] = [(None, "")] * n
    p = _resolve_params(strategy, params)

    if strategy == "MA_CROSS":
        fast_p = max(2, int(p.get("fast", 5)))
        slow_p = max(fast_p + 1, int(p.get("slow", 20)))
        p["fast"], p["slow"] = float(fast_p), float(slow_p)
        ma_f = _sma(closes, fast_p)
        ma_s = _sma(closes, slow_p)
        for i in range(1, n):
            if ma_f[i] is None or ma_s[i] is None or ma_f[i - 1] is None or ma_s[i - 1] is None:
                continue
            if ma_f[i - 1] <= ma_s[i - 1] and ma_f[i] > ma_s[i]:  # type: ignore[operator]
                signals[i] = ("BUY", f"MA{fast_p}({ma_f[i]:.2f}) 上穿 MA{slow_p}({ma_s[i]:.2f}) 金叉")
            elif ma_f[i - 1] >= ma_s[i - 1] and ma_f[i] < ma_s[i]:  # type: ignore[operator]
                signals[i] = ("SELL", f"MA{fast_p}({ma_f[i]:.2f}) 下穿 MA{slow_p}({ma_s[i]:.2f}) 死叉")

    elif strategy == "MACD_CROSS":
        fast_p = max(3, int(p.get("fast", 12)))
        slow_p = max(fast_p + 2, int(p.get("slow", 26)))
        sig_p = max(2, int(p.get("signal", 9)))
        p["fast"], p["slow"], p["signal"] = float(fast_p), float(slow_p), float(sig_p)
        ema_f = _ema(closes, fast_p)
        ema_s = _ema(closes, slow_p)
        dif = [a - b for a, b in zip(ema_f, ema_s)]
        dea = _ema(dif, sig_p)
        for i in range(slow_p, n):
            if dif[i - 1] <= dea[i - 1] and dif[i] > dea[i]:
                signals[i] = ("BUY", f"MACD 金叉 (DIF {dif[i]:.2f} > DEA {dea[i]:.2f})")
            elif dif[i - 1] >= dea[i - 1] and dif[i] < dea[i]:
                signals[i] = ("SELL", f"MACD 死叉 (DIF {dif[i]:.2f} < DEA {dea[i]:.2f})")

    elif strategy == "KDJ_OVERSOLD":
        per = max(3, int(p.get("period", 9)))
        buy_j = float(p.get("buy_j", 42.0))
        sell_j = float(p.get("sell_j", 80.0))
        p["period"], p["buy_j"], p["sell_j"] = float(per), buy_j, sell_j
        k_val, d_val = 50.0, 50.0
        prev_k, prev_d = 50.0, 50.0
        for i in range(n):
            lo = min(b.low for b in bars[max(0, i - per + 1) : i + 1])
            hi = max(b.high for b in bars[max(0, i - per + 1) : i + 1])
            rsv = 50.0 if hi - lo < 1e-9 else ((closes[i] - lo) / (hi - lo)) * 100.0
            k_val = (2.0 / 3.0) * prev_k + (1.0 / 3.0) * rsv
            d_val = (2.0 / 3.0) * prev_d + (1.0 / 3.0) * k_val
            j_val = 3.0 * k_val - 2.0 * d_val
            if i >= per:
                if prev_k <= prev_d and k_val > d_val and j_val < buy_j:
                    signals[i] = ("BUY", f"KDJ 低位金叉 (K:{k_val:.1f} D:{d_val:.1f} J:{j_val:.1f})")
                elif (prev_k >= prev_d and k_val < d_val and j_val > max(55.0, sell_j - 15.0)) or j_val > sell_j + 15.0:
                    signals[i] = ("SELL", f"KDJ 高位钝化/死叉 (J:{j_val:.1f})")
            prev_k, prev_d = k_val, d_val

    elif strategy == "BOLL_MEANREV":
        per = max(5, int(p.get("period", 20)))
        mult = max(0.5, float(p.get("std_mult", 2.0)))
        p["period"], p["std_mult"] = float(per), mult
        mid = _sma(closes, per)
        for i in range(per, n):
            m = mid[i]
            if m is None:
                continue
            win = closes[i - per + 1 : i + 1]
            std = math.sqrt(sum((x - m) ** 2 for x in win) / per)
            upper = m + mult * std
            lower = m - mult * std
            if bars[i - 1].close <= lower and bars[i].close > lower:
                signals[i] = ("BUY", f"跌破布林下轨(¥{lower:.2f})后企稳回升")
            elif bars[i].close >= upper:
                signals[i] = ("SELL", f"触及布林上轨(¥{upper:.2f})均值回归止盈")

    elif strategy == "RSI_MEANREV":
        per = max(4, int(p.get("period", 14)))
        oversold = float(p.get("oversold", 32.0))
        overbought = float(p.get("overbought", 68.0))
        p["period"], p["oversold"], p["overbought"] = float(per), oversold, overbought
        r_vals = _rsi(closes, per)
        for i in range(per + 1, n):
            r_prev, r_now = r_vals[i - 1], r_vals[i]
            if r_prev is None or r_now is None:
                continue
            if r_prev <= oversold and r_now > oversold:
                signals[i] = ("BUY", f"RSI({per})={r_now:.1f} 从超卖区({oversold:.0f})拐头向上")
            elif r_now >= overbought:
                signals[i] = ("SELL", f"RSI({per})={r_now:.1f} 进入超买区({overbought:.0f})兑现")

    elif strategy == "VOLUME_BREAKOUT":
        lb = max(5, int(p.get("lookback", 15)))
        vm = max(1.0, float(p.get("vol_mult", 1.4)))
        elb = max(3, int(p.get("exit_lookback", 8)))
        p["lookback"], p["vol_mult"], p["exit_lookback"] = float(lb), vm, float(elb)
        vols = [float(b.volume_lots) for b in bars]
        avg_vol = _sma(vols, lb)
        for i in range(lb, n):
            av = avg_vol[i - 1]
            prev_hi = max(b.high for b in bars[i - lb : i])
            prev_lo = min(b.low for b in bars[max(0, i - elb) : i])
            if bars[i].close > prev_hi and (av is None or av <= 0 or vols[i] >= av * vm):
                vr = (vols[i] / av) if (av and av > 0) else 1.0
                signals[i] = ("BUY", f"放量({vr:.1f}x)突破近{lb}期高点(¥{prev_hi:.2f})")
            elif bars[i].close < prev_lo:
                signals[i] = ("SELL", f"跌破近{elb}期支撑低点(¥{prev_lo:.2f})趋势止损")

    return signals, p


def _calc_risk_ratios(
    bar_returns: list[float],
    bars_per_year: float,
    ann_ret: float,
    max_dd: float,
) -> tuple[float, float, float]:
    """Compute annualized Sharpe, Sortino (downside deviation), and Calmar ratios."""
    sharpe = 0.0
    sortino = 0.0
    if len(bar_returns) >= 5:
        mean_r = sum(bar_returns) / len(bar_returns)
        var_r = sum((r - mean_r) ** 2 for r in bar_returns) / max(1, len(bar_returns) - 1)
        std_r = math.sqrt(var_r)
        if std_r > 1e-9:
            sharpe = round((mean_r / std_r) * math.sqrt(bars_per_year), 2)
        downside_sq = [min(0.0, r) ** 2 for r in bar_returns]
        down_std = math.sqrt(sum(downside_sq) / len(bar_returns))
        if down_std > 1e-9:
            sortino = round((mean_r / down_std) * math.sqrt(bars_per_year), 2)
    calmar = round(ann_ret / max_dd, 2) if max_dd > 0.05 else 0.0
    return sharpe, sortino, calmar


def _t_plus_1_unlocked(bar_time: str, entry_time: str, idx: int, entry_i: int) -> bool:
    """
    Authentic Chinese A-share calendar-day T+1 settlement check:
    - On daily (`1d`) bars ("YYYY-MM-DD"), every subsequent bar (`idx > entry_i`) is a new trading day.
    - On intraday (`60m`/`30m`) bars ("YYYY-MM-DD HH:MM"), shares bought on calendar day D cannot be
      sold on another bar of the SAME calendar day (`bar_time[:10] == entry_time[:10]`)!
    """
    if idx <= entry_i:
        return False
    if len(bar_time) > 10 and len(entry_time) > 10 and bar_time[4] == "-" and entry_time[4] == "-":
        return bar_time[:10] != entry_time[:10]
    return True


def run_kline_backtest(
    bars: list[KlineBar],
    name: str,
    req: BacktestRequest,
    fee_config: Optional[FeeConfig] = None,
) -> BacktestResponse:
    """
    Authentic Chinese A-Share historical backtest:
    - 100-share lot rounding
    - T+1 settlement (cannot sell on same bar as buy)
    - Real commission (min 5 RMB) + sell stamp duty (0.05%) + transfer fee (0.001%)
    - Configurable execution slippage bps, stop-loss/take-profit & one-word limit-lock guard
    """
    if len(bars) < 25:
        raise ValueError(f"历史 K 线样本不足（当前 {len(bars)} 根，至少需要 25 根）")

    fcfg = fee_config or FeeConfig()
    _, board, limit_pct = get_market_board_limit(req.symbol, name)
    lock_thresh = max(0.045, limit_pct - 0.005)
    is_star = board == "STAR"
    signals, params_used = _compute_signals(bars, req.strategy, req.params)

    cash = float(req.initial_cash)
    qty = 0
    entry_idx = -1
    entry_price = 0.0
    entry_date = ""
    entry_cost = 0.0
    entry_reason = ""
    total_fees = 0.0
    total_impact_cost = 0.0
    impact_bps_samples: list[float] = []
    max_pov_seen = 0.0
    slip_mult = req.slippage_bps / 10_000.0

    def _bar_turnover_rmb(b: KlineBar) -> float:
        if b.turnover and b.turnover > 0:
            return float(b.turnover)
        return max(100_000.0, float(b.volume_lots) * 100.0 * max(0.01, b.close))

    first_close = max(0.01, bars[0].close)
    peak_eq = cash
    max_dd = 0.0
    curve: list[BacktestPoint] = []
    trades: list[BacktestTrade] = []
    bar_returns: list[float] = []
    prev_eq = cash

    for i, bar in enumerate(bars):
        sig, reason = signals[i]
        exec_sig: Optional[str] = None

        # Detect authentic board-aware one-word limit lock (一字涨跌停无法进出: ST±5%/主板±10%/双创±20%/北交所±30%)
        prev_c = bars[i - 1].close if i > 0 else bar.open
        one_word_up = bar.open == bar.high == bar.low == bar.close and prev_c > 0 and (bar.close / prev_c - 1.0) >= lock_thresh
        one_word_down = bar.open == bar.high == bar.low == bar.close and prev_c > 0 and (bar.close / prev_c - 1.0) <= -lock_thresh

        # Optional Stop-Loss / Take-Profit override (strictly respecting authentic calendar-day T+1!)
        can_sell_t1 = qty > 0 and _t_plus_1_unlocked(bar.time, entry_date, i, entry_idx)
        if can_sell_t1 and entry_price > 0 and not one_word_down:
            ret_from_entry = (bar.close / entry_price - 1.0) * 100.0
            if req.stop_loss_pct is not None and ret_from_entry <= -req.stop_loss_pct:
                sig = "SELL"
                reason = f"触发硬止损 ({ret_from_entry:.2f}% ≤ -{req.stop_loss_pct:.1f}%)"
            elif req.take_profit_pct is not None and ret_from_entry >= req.take_profit_pct:
                sig = "SELL"
                reason = f"触发目标止盈 ({ret_from_entry:+.2f}% ≥ +{req.take_profit_pct:.1f}%)"

        if sig == "BUY" and qty == 0 and not one_word_up:
            bar_turn = _bar_turnover_rmb(bar)
            est_buy_rmb = cash * 0.996
            if req.volume_impact_enabled and req.max_bar_participation_pct < 100.0:
                est_buy_rmb = min(est_buy_rmb, bar_turn * (req.max_bar_participation_pct / 100.0))
            pov = max(0.0, est_buy_rmb / max(100_000.0, bar_turn)) if req.volume_impact_enabled else 0.0
            impact_bps = min(450.0, req.impact_coeff_bps * math.sqrt(pov)) if req.volume_impact_enabled else 0.0
            eff_slip = slip_mult + (impact_bps / 10_000.0)
            fill_p = round(bar.close * (1.0 + eff_slip), 2)
            if is_star:
                # SSE STAR board: mandatory >= 200 shares minimum, 1-share increment thereafter
                raw_shares = int(est_buy_rmb // fill_p)
                buy_qty = raw_shares if raw_shares >= 200 else 0
            else:
                buy_lots = int(est_buy_rmb // (fill_p * 100.0))
                buy_qty = buy_lots * 100
            if buy_qty > 0:
                amt = round(fill_p * buy_qty, 2)
                c, s, t = calc_fees(Side.BUY, amt, fcfg)
                fee = round(c + s + t, 2)
                if cash >= amt + fee:
                    if req.volume_impact_enabled:
                        actual_pov = (bar.close * buy_qty) / max(100_000.0, bar_turn)
                        max_pov_seen = max(max_pov_seen, actual_pov * 100.0)
                        impact_bps_samples.append(impact_bps)
                        total_impact_cost += (bar.close * buy_qty) * (impact_bps / 10_000.0)
                    cash = round(cash - amt - fee, 2)
                    total_fees = round(total_fees + fee, 2)
                    qty = buy_qty
                    entry_idx = i
                    entry_price = fill_p
                    entry_date = bar.time
                    entry_cost = amt + fee
                    entry_reason = reason
                    exec_sig = "BUY"

        elif sig == "SELL" and can_sell_t1 and not one_word_down:
            bar_turn = _bar_turnover_rmb(bar)
            sell_notional = bar.close * qty
            pov = max(0.0, sell_notional / max(100_000.0, bar_turn)) if req.volume_impact_enabled else 0.0
            impact_bps = min(450.0, req.impact_coeff_bps * math.sqrt(pov)) if req.volume_impact_enabled else 0.0
            eff_slip = slip_mult + (impact_bps / 10_000.0)
            fill_p = max(0.01, round(bar.close * (1.0 - eff_slip), 2))
            if req.volume_impact_enabled:
                max_pov_seen = max(max_pov_seen, pov * 100.0)
                impact_bps_samples.append(impact_bps)
                total_impact_cost += sell_notional * (impact_bps / 10_000.0)
            amt = round(fill_p * qty, 2)
            c, s, t = calc_fees(Side.SELL, amt, fcfg)
            fee = round(c + s + t, 2)
            net_proc = round(amt - fee, 2)
            pnl = round(net_proc - entry_cost, 2)
            pnl_pct = round((pnl / entry_cost) * 100.0, 2) if entry_cost > 0 else 0.0
            cash = round(cash + net_proc, 2)
            total_fees = round(total_fees + fee, 2)
            trades.append(
                BacktestTrade(
                    entry_date=entry_date,
                    entry_price=entry_price,
                    exit_date=bar.time,
                    exit_price=fill_p,
                    quantity=qty,
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                    holding_bars=i - entry_idx,
                    reason=f"{entry_reason} → {reason}",
                )
            )
            qty = 0
            entry_idx = -1
            exec_sig = "SELL"

        eq = round(cash + qty * bar.close, 2)
        bench_eq = round(req.initial_cash * (bar.close / first_close), 2)
        if eq > peak_eq:
            peak_eq = eq
        if peak_eq > 0:
            dd = ((peak_eq - eq) / peak_eq) * 100.0
            if dd > max_dd:
                max_dd = dd
        if i > 0 and prev_eq > 0:
            bar_returns.append((eq - prev_eq) / prev_eq)
        prev_eq = eq

        curve.append(
            BacktestPoint(
                date=bar.time,
                close=bar.close,
                strategy_equity=eq,
                benchmark_equity=bench_eq,
                signal=exec_sig,  # type: ignore[arg-type]
            )
        )

    final_eq = curve[-1].strategy_equity
    total_ret = round(((final_eq - req.initial_cash) / req.initial_cash) * 100.0, 2)
    bench_ret = round(((bars[-1].close - first_close) / first_close) * 100.0, 2)
    alpha = round(total_ret - bench_ret, 2)

    bars_per_year = 242.0 if req.period == "1d" else (242.0 * 4.0 if req.period == "60m" else 242.0 * 8.0)
    years = max(0.05, len(bars) / bars_per_year)
    ann_ret = round((((max(1.0, final_eq) / req.initial_cash) ** (1.0 / years)) - 1.0) * 100.0, 2)
    sharpe, sortino, calmar = _calc_risk_ratios(bar_returns, bars_per_year, ann_ret, max_dd)

    wins = sum(1 for t in trades if t.pnl > 0)
    win_rate = round((wins / len(trades)) * 100.0, 1) if trades else 0.0
    gross_win = sum(t.pnl for t in trades if t.pnl > 0)
    gross_loss = abs(sum(t.pnl for t in trades if t.pnl < 0))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 1e-6 else (99.0 if gross_win > 0 else 0.0)
    avg_hold = round(sum(t.holding_bars for t in trades) / len(trades), 1) if trades else 0.0

    return BacktestResponse(
        symbol=req.symbol,
        name=name,
        strategy=req.strategy,
        strategy_name=STRATEGY_NAMES.get(req.strategy, req.strategy),
        period=req.period,
        bars_count=len(bars),
        start_date=bars[0].time,
        end_date=bars[-1].time,
        initial_cash=req.initial_cash,
        final_equity=final_eq,
        total_return_pct=total_ret,
        benchmark_return_pct=bench_ret,
        alpha_pct=alpha,
        annualized_return_pct=ann_ret,
        max_drawdown_pct=round(max_dd, 2),
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        calmar_ratio=calmar,
        profit_factor=profit_factor,
        avg_holding_bars=avg_hold,
        win_rate_pct=win_rate,
        total_trades=len(trades),
        total_fees_paid=round(total_fees, 2),
        avg_impact_slippage_bps=round(sum(impact_bps_samples) / len(impact_bps_samples), 2) if impact_bps_samples else 0.0,
        total_impact_cost_rmb=round(total_impact_cost, 2),
        max_bar_participation_pct_seen=round(max_pov_seen, 2),
        params_used=params_used,
        curve=curve,
        trades=trades,
    )


def run_parameter_optimization(
    bars: list[KlineBar],
    name: str,
    req: BacktestOptimizeRequest,
    fee_config: Optional[FeeConfig] = None,
) -> BacktestOptimizeResponse:
    """Exhaustive cartesian parameter grid search (up to 64 combinations) ranked by target risk/return metric."""
    grid = req.param_grid or DEFAULT_PARAM_GRIDS.get(req.strategy, {})
    keys = list(grid.keys())
    value_lists = [grid[k] for k in keys if grid[k]]
    keys = [k for k in keys if grid[k]]

    combos: list[dict[str, float]] = []
    if keys and value_lists:
        for prod in itertools.product(*value_lists):
            c = {k: float(v) for k, v in zip(keys, prod)}
            # Skip invalid fast >= slow combinations
            if "fast" in c and "slow" in c and c["fast"] >= c["slow"]:
                continue
            combos.append(c)
            if len(combos) >= 64:
                break
    if not combos:
        combos = [dict(DEFAULT_STRATEGY_PARAMS.get(req.strategy, {}))]

    raw_results: list[tuple[float, dict[str, float], BacktestResponse]] = []
    for params in combos:
        bt_req = BacktestRequest(
            symbol=req.symbol,
            strategy=req.strategy,
            initial_cash=req.initial_cash,
            slippage_bps=req.slippage_bps,
            period=req.period,
            params=params,
        )
        res = run_kline_backtest(bars, name=name, req=bt_req, fee_config=fee_config)
        score = float(getattr(res, req.metric, 0.0) or 0.0)
        raw_results.append((score, res.params_used, res))

    raw_results.sort(key=lambda x: (x[0], x[2].total_return_pct), reverse=True)
    candidates: list[BacktestOptimizeCandidate] = []
    for idx, (score, p_used, res) in enumerate(raw_results[: req.top_n], start=1):
        candidates.append(
            BacktestOptimizeCandidate(
                rank=idx,
                params=p_used,
                score=round(score, 3),
                total_return_pct=res.total_return_pct,
                alpha_pct=res.alpha_pct,
                sharpe_ratio=res.sharpe_ratio,
                sortino_ratio=res.sortino_ratio,
                calmar_ratio=res.calmar_ratio,
                max_drawdown_pct=res.max_drawdown_pct,
                win_rate_pct=res.win_rate_pct,
                total_trades=res.total_trades,
            )
        )

    best_p = candidates[0].params if candidates else {}
    best_s = candidates[0].score if candidates else 0.0
    return BacktestOptimizeResponse(
        symbol=req.symbol,
        name=name,
        strategy=req.strategy,
        period=req.period,
        metric=req.metric,
        combinations_tested=len(raw_results),
        best_params=best_p,
        best_score=best_s,
        candidates=candidates,
    )


def _pearson_corr(xs: list[float], ys: list[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    vx = sum((xs[i] - mx) ** 2 for i in range(n))
    vy = sum((ys[i] - my) ** 2 for i in range(n))
    denom = math.sqrt(vx * vy)
    return round(cov / denom, 3) if denom > 1e-12 else 0.0


def run_portfolio_backtest(
    bars_by_symbol: dict[str, list[KlineBar]],
    names_by_symbol: dict[str, str],
    req: PortfolioBacktestRequest,
    fee_config: Optional[FeeConfig] = None,
) -> PortfolioBacktestResponse:
    """
    Synchronized multi-symbol A-share portfolio backtest with exact trading-date intersection,
    sleeve-level T+1/lot/fee realism, combined portfolio curve, and pairwise return correlation matrix.
    """
    syms = list(bars_by_symbol.keys())
    if len(syms) < 2:
        raise ValueError("组合回测至少需要 2 个有效历史 K 线标的")

    # Normalize portfolio weights
    if req.weights and len(req.weights) == len(syms) and sum(w for w in req.weights if w > 0) > 0:
        w_sum = sum(max(0.0, w) for w in req.weights)
        norm_w = [max(0.0, w) / w_sum for w in req.weights]
    else:
        norm_w = [1.0 / len(syms)] * len(syms)

    # Align on exact overlapping bar timestamps (chronological intersection)
    date_maps: dict[str, dict[str, KlineBar]] = {
        s: {b.time: b for b in bars} for s, bars in bars_by_symbol.items()
    }
    common_dates = set(date_maps[syms[0]].keys())
    for s in syms[1:]:
        common_dates &= set(date_maps[s].keys())
    ordered_dates = sorted(common_dates)
    if len(ordered_dates) < 25:
        raise ValueError(f"多标的公共交易日不足（仅 {len(ordered_dates)} 根重叠 K 线，至少需要 25 根）")

    sleeves: list[PortfolioSleeveSummary] = []
    sleeve_res_list: list[BacktestResponse] = []
    ret_series: dict[str, list[float]] = {}

    for sym, w in zip(syms, norm_w):
        aligned_bars = [date_maps[sym][d] for d in ordered_dates]
        alloc_cash = round(max(10_000.0, req.initial_cash * w), 2)
        s_req = BacktestRequest(
            symbol=sym,
            strategy=req.strategy,
            initial_cash=alloc_cash,
            slippage_bps=req.slippage_bps,
            period=req.period,
            params=req.params,
            stop_loss_pct=req.stop_loss_pct,
            take_profit_pct=req.take_profit_pct,
            volume_impact_enabled=req.volume_impact_enabled,
            max_bar_participation_pct=req.max_bar_participation_pct,
        )
        res = run_kline_backtest(aligned_bars, name=names_by_symbol.get(sym, sym), req=s_req, fee_config=fee_config)
        sleeve_res_list.append(res)
        sleeves.append(
            PortfolioSleeveSummary(
                symbol=sym,
                name=names_by_symbol.get(sym, sym),
                weight_pct=round(w * 100.0, 2),
                allocated_cash=alloc_cash,
                final_equity=res.final_equity,
                total_return_pct=res.total_return_pct,
                benchmark_return_pct=res.benchmark_return_pct,
                max_drawdown_pct=res.max_drawdown_pct,
                sharpe_ratio=res.sharpe_ratio,
                total_trades=res.total_trades,
                total_fees_paid=res.total_fees_paid,
            )
        )
        closes = [b.close for b in aligned_bars]
        ret_series[sym] = [
            (closes[i] - closes[i - 1]) / closes[i - 1]
            for i in range(1, len(closes))
            if closes[i - 1] > 0
        ]

    # Combine sleeves into true portfolio equity curve & benchmark curve
    eff_initial = sum(s.allocated_cash for s in sleeves)
    curve: list[BacktestPoint] = []
    peak_eq = eff_initial
    max_dd = 0.0
    prev_eq = eff_initial
    port_rets: list[float] = []

    for i, dt in enumerate(ordered_dates):
        p_eq = round(sum(r.curve[i].strategy_equity for r in sleeve_res_list), 2)
        b_eq = round(sum(r.curve[i].benchmark_equity for r in sleeve_res_list), 2)
        if p_eq > peak_eq:
            peak_eq = p_eq
        if peak_eq > 0:
            dd = ((peak_eq - p_eq) / peak_eq) * 100.0
            if dd > max_dd:
                max_dd = dd
        if i > 0 and prev_eq > 0:
            port_rets.append((p_eq - prev_eq) / prev_eq)
        prev_eq = p_eq
        curve.append(
            BacktestPoint(
                date=dt,
                close=round(p_eq / eff_initial * 100.0, 2) if eff_initial > 0 else 100.0,
                strategy_equity=p_eq,
                benchmark_equity=b_eq,
                signal=None,
            )
        )

    final_eq = curve[-1].strategy_equity
    final_bench = curve[-1].benchmark_equity
    total_ret = round(((final_eq - eff_initial) / eff_initial) * 100.0, 2)
    bench_ret = round(((final_bench - eff_initial) / eff_initial) * 100.0, 2)
    alpha = round(total_ret - bench_ret, 2)
    bars_per_year = 242.0 if req.period == "1d" else (242.0 * 4.0 if req.period == "60m" else 242.0 * 8.0)
    years = max(0.05, len(ordered_dates) / bars_per_year)
    ann_ret = round((((max(1.0, final_eq) / eff_initial) ** (1.0 / years)) - 1.0) * 100.0, 2)
    sharpe, sortino, calmar = _calc_risk_ratios(port_rets, bars_per_year, ann_ret, max_dd)

    corr: dict[str, dict[str, float]] = {}
    for s1 in syms:
        corr[s1] = {}
        for s2 in syms:
            corr[s1][s2] = 1.0 if s1 == s2 else _pearson_corr(ret_series[s1], ret_series[s2])

    return PortfolioBacktestResponse(
        strategy=req.strategy,
        strategy_name=STRATEGY_NAMES.get(req.strategy, req.strategy),
        period=req.period,
        aligned_bars=len(ordered_dates),
        start_date=ordered_dates[0],
        end_date=ordered_dates[-1],
        initial_cash=round(eff_initial, 2),
        final_equity=final_eq,
        total_return_pct=total_ret,
        benchmark_return_pct=bench_ret,
        alpha_pct=alpha,
        annualized_return_pct=ann_ret,
        max_drawdown_pct=round(max_dd, 2),
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        calmar_ratio=calmar,
        total_fees_paid=round(sum(s.total_fees_paid for s in sleeves), 2),
        total_impact_cost_rmb=round(sum(r.total_impact_cost_rmb for r in sleeve_res_list), 2),
        sleeves=sleeves,
        correlation_matrix=corr,
        curve=curve,
    )
