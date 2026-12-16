from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal, Optional

from backend.engine.rules import calc_fees
from backend.models import (
    FeeConfig,
    KlineBar,
    Side,
    TrainerActionRequest,
    TrainerBarMarker,
    TrainerHistoryItem,
    TrainerHistoryResponse,
    TrainerPatternFocus,
    TrainerSessionResponse,
    TrainerStartRequest,
    TrainerSummaryReport,
)


def _fmt_trainer_qty(qty: int, board: str) -> str:
    if board == "STAR" or (qty % 100 != 0):
        return f"{qty}股"
    return f"{qty // 100}手"

PATTERN_LABELS: dict[str, str] = {
    "ANY": "随机全市场",
    "GOLDEN_PIT": "专练·黄金坑洗盘",
    "BREAKOUT_RETEST": "专练·突破回踩",
    "TREND_MARKUP": "专练·主升浪加速",
    "HIGH_DISTRIBUTION": "专练·高位派发逃顶",
}


@dataclass
class _TrainerTrade:
    bar_idx: int
    day_num: int
    side: Literal["BUY", "SELL"]
    price: float
    qty: int
    fee: float
    realized_pnl: float = 0.0


@dataclass
class _TrainerSession:
    session_id: str
    mode: Literal["HISTORY_BLIND", "MAINFORCE_SIM"]
    pattern_focus: TrainerPatternFocus
    true_symbol: str
    true_name: str
    board: str
    limit_pct: float
    masked_code: str
    all_bars: list[KlineBar]
    cursor: int  # index of current visible bar (inclusive)
    start_cursor: int
    end_cursor: int
    initial_cash: float
    cash: float
    position_qty: int = 0
    position_cost: float = 0.0
    today_bought_qty: int = 0
    realized_pnl: float = 0.0
    total_fees: float = 0.0
    equity_curve: list[float] = field(default_factory=list)
    trades: list[_TrainerTrade] = field(default_factory=list)
    finished: bool = False
    recorded_in_history: bool = False
    created_at: float = field(default_factory=time.time)


def _score_window_pattern(bars: list[KlineBar], end_idx: int, focus: str) -> float:
    """Score how closely visible bars[0..end_idx] match the requested main-force chart setup (zero future lookahead!)."""
    if focus == "ANY" or end_idx < 22 or end_idx >= len(bars):
        return 1.0
    sub = bars[max(0, end_idx - 25) : end_idx + 1]
    if len(sub) < 21:
        return 0.0
    closes = [b.close for b in sub]
    highs = [b.high for b in sub]
    lows = [b.low for b in sub]
    vols = [max(1.0, float(b.volume_lots)) for b in sub]
    c0 = max(0.01, closes[-1])
    o0 = max(0.01, sub[-1].open)
    h0 = highs[-1]
    l0 = lows[-1]
    ma5 = sum(closes[-5:]) / 5.0
    ma10 = sum(closes[-10:]) / 10.0
    ma20 = sum(closes[-20:]) / 20.0
    hi20 = max(highs[-20:])
    lo20 = min(lows[-20:])
    lo5 = min(lows[-5:])
    hi5 = max(highs[-5:])
    ret5 = (c0 - closes[-6]) / max(0.01, closes[-6])
    ret20 = (c0 - closes[-21]) / max(0.01, closes[-21])
    avg_v10 = sum(vols[-11:-1]) / 10.0
    vr = vols[-1] / max(1.0, avg_v10)
    rng_pct = (hi20 - lo20) / max(0.01, ma20)

    score = 0.0
    if focus == "GOLDEN_PIT":
        # Deep shakeout below MA20 with initial stabilization / bottom hammer
        if lo5 < ma20 * 0.975:
            score += 2.5
        if ret20 < -0.04:
            score += min(2.5, abs(ret20) * 18.0)
        if c0 >= o0 or c0 > lo5 * 1.012:
            score += 1.6
        if c0 <= ma20 * 1.01:
            score += 1.0
    elif focus == "BREAKOUT_RETEST":
        # Compact box & price testing / breaking right above MA20
        ratio = c0 / max(0.01, ma20)
        if 0.985 <= ratio <= 1.06:
            score += 3.0
        if ma5 >= ma20 * 0.985:
            score += 1.5
        if rng_pct <= 0.24:
            score += 1.5
        if c0 >= hi20 * 0.92:
            score += 1.5
    elif focus == "TREND_MARKUP":
        # Classic bullish moving-average alignment & accelerating momentum
        if c0 > ma5 > ma10 > ma20:
            score += 4.0
        elif c0 > ma5 > ma20:
            score += 2.0
        if ret5 > 0.015:
            score += min(2.0, ret5 * 22.0)
        if ret20 > 0.05:
            score += min(2.0, ret20 * 10.0)
    elif focus == "HIGH_DISTRIBUTION":
        # Extended rally far above MA20 with heavy-volume churning or upper shadow / stalling
        if c0 > ma20 * 1.06:
            score += 2.5
        if ret20 > 0.10:
            score += min(2.5, ret20 * 12.0)
        if vr >= 1.25:
            score += min(1.8, (vr - 1.0) * 1.5)
        upper_shadow = h0 - max(o0, c0)
        body = max(0.01, abs(c0 - o0))
        if upper_shadow > body * 0.9 or c0 < hi5 * 0.985:
            score += 1.5
    return score


class KlineTrainerEngine:
    """
    同花顺「K线双盲训练营 (Blind K-Line & Main-Force Cycle Trainer)」:
    - Slices a real historical A-share daily K-line window (or multi-stage main-force simulation)
      with stock name & real dates masked (`神秘A股 #XXXX`), enforcing authentic A-share T+1,
      100-share lots, commission (0.025%, min ¥5), and sell stamp tax (0.05%).
    - Reveals the true stock identity, real date window, excess Alpha vs Buy-and-Hold, win rate,
      max drawdown, S/A/B/C/D grade, and personalized AI main-force entry review upon completion.
    """

    def __init__(self, persist_path: Optional[Path] = None) -> None:
        self.persist_path = persist_path
        self._sessions: dict[str, _TrainerSession] = {}
        self._history: list[TrainerHistoryItem] = []
        self._last_symbol: str = ""
        self._load_history()

    def _load_history(self) -> None:
        if self.persist_path is None or not self.persist_path.exists():
            return
        try:
            raw = json.loads(self.persist_path.read_text(encoding="utf-8"))
            items = [TrainerHistoryItem(**row) for row in (raw.get("items") or [])]
            self._history = items[:50]
        except Exception:
            pass

    def _save_history(self) -> None:
        if self.persist_path is None:
            return
        try:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.persist_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {"items": [it.model_dump() for it in self._history[:50]]},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, self.persist_path)
        except Exception:
            pass

    def get_history(self) -> TrainerHistoryResponse:
        items = list(self._history)
        n = len(items)
        if n == 0:
            return TrainerHistoryResponse(grade_counts={"S": 0, "A": 0, "B": 0, "C": 0, "D": 0})
        avg_ret = round(sum(x.strategy_return_pct for x in items) / n, 2)
        avg_alpha = round(sum(x.alpha_pct for x in items) / n, 2)
        beat_rate = round((sum(1 for x in items if x.alpha_pct > 0) / n) * 100.0, 1)
        best_alpha = round(max(x.alpha_pct for x in items), 2)
        counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
        for x in items:
            counts[x.grade] = counts.get(x.grade, 0) + 1
        return TrainerHistoryResponse(
            total_rounds=n,
            avg_return_pct=avg_ret,
            avg_alpha_pct=avg_alpha,
            beat_benchmark_rate_pct=beat_rate,
            best_alpha_pct=best_alpha,
            grade_counts=counts,
            items=items[:25],
        )

    def start_session(
        self,
        req: TrainerStartRequest,
        candidates: list[tuple[str, str, str, float, list[KlineBar]]],
    ) -> TrainerSessionResponse:
        """
        `candidates`: list of `(symbol, name, board, limit_pct, klines_1d)` with sufficient daily bars.
        """
        vis = max(25, min(60, int(req.bars_visible)))
        days = max(10, min(40, int(req.session_days)))
        need = vis + days + 2

        eligible = [c for c in candidates if len(c[4]) >= need]
        if not eligible:
            # Relax to longest available series
            eligible = sorted(candidates, key=lambda c: len(c[4]), reverse=True)[:6]
            eligible = [c for c in eligible if len(c[4]) >= 30]
        if not eligible:
            raise ValueError("当前暂无足够长度的日K数据可开启双盲训练（请等待行情初始化完成）")

        rng = random.Random((time.time_ns() ^ random.getrandbits(32)) & 0xFFFFFFFF)
        focus = req.pattern_focus or "ANY"
        if req.symbol:
            matched = [c for c in eligible if c[0] == req.symbol]
            pool_pick = matched if matched else eligible
        else:
            pool_pick = eligible

        if focus == "ANY":
            non_repeat = [c for c in pool_pick if c[0] != self._last_symbol]
            chosen = rng.choice(non_repeat if non_repeat else pool_pick)
            sym, name, board, lpct, raw_bars = chosen
            n = len(raw_bars)
            eff_days = min(days, max(8, n - vis - 1))
            eff_vis = min(vis, max(20, n - eff_days - 1))
            max_start = max(0, n - (eff_vis + eff_days))
            offset = rng.randint(0, max_start) if max_start > 0 else 0
        else:
            # Scan stride windows across eligible stocks, keeping AT MOST ONE best window per distinct stock
            # so consecutive specialty drills diversify cleanly across A-share tickers instead of repeating one stock!
            best_by_sym: dict[str, tuple[float, tuple[str, str, str, float, list[KlineBar]], int, int, int]] = {}
            for cand in pool_pick:
                c_sym = cand[0]
                raw_b = cand[4]
                nb = len(raw_b)
                e_days = min(days, max(8, nb - vis - 1))
                e_vis = min(vis, max(20, nb - e_days - 1))
                m_start = max(0, nb - (e_vis + e_days))
                step_s = max(1, m_start // 12) if m_start > 12 else 1
                best_for_cand: Optional[tuple[float, tuple[str, str, str, float, list[KlineBar]], int, int, int]] = None
                for off in range(0, m_start + 1, step_s):
                    sc_w = _score_window_pattern(raw_b, off + e_vis - 1, focus)
                    if best_for_cand is None or sc_w > best_for_cand[0]:
                        best_for_cand = (sc_w, cand, off, e_vis, e_days)
                if best_for_cand is not None:
                    best_by_sym[c_sym] = best_for_cand
            scored_windows = sorted(best_by_sym.values(), key=lambda x: x[0], reverse=True)
            top_k = scored_windows[: max(1, min(6, len(scored_windows)))]
            non_repeat_k = [w for w in top_k if w[1][0] != self._last_symbol]
            _, chosen, offset, eff_vis, eff_days = rng.choice(non_repeat_k if non_repeat_k else top_k)
            sym, name, board, lpct, raw_bars = chosen

        self._last_symbol = sym

        window_bars = [b.model_copy() for b in raw_bars[offset : offset + eff_vis + eff_days]]

        sid = f"TRN_{uuid.uuid4().hex[:8].upper()}"
        masked_code = f"#{rng.randint(1000, 9999)}"
        init_cash = float(req.initial_cash)
        sess = _TrainerSession(
            session_id=sid,
            mode=req.mode,
            pattern_focus=focus,
            true_symbol=sym,
            true_name=name,
            board=board,
            limit_pct=lpct,
            masked_code=masked_code,
            all_bars=window_bars,
            cursor=eff_vis - 1,
            start_cursor=eff_vis - 1,
            end_cursor=len(window_bars) - 1,
            initial_cash=init_cash,
            cash=init_cash,
            equity_curve=[init_cash],
        )
        self._sessions[sid] = sess
        # Trim oldest cached sessions to bound memory cleanly
        if len(self._sessions) > 40:
            oldest = sorted(self._sessions.values(), key=lambda s: s.created_at)[:-30]
            for s_old in oldest:
                self._sessions.pop(s_old.session_id, None)
        return self._build_response(sess, last_msg="双盲训练已开启！观察均线、量价与形态，做出买入 / 卖出 / 观望决策。")

    def get_session(self, session_id: str) -> TrainerSessionResponse:
        sess = self._sessions.get(session_id)
        if not sess:
            raise KeyError(f"未找到训练会话: {session_id}")
        return self._build_response(sess)

    def apply_action(self, req: TrainerActionRequest) -> TrainerSessionResponse:
        sess = self._sessions.get(req.session_id)
        if not sess:
            raise KeyError(f"未找到训练会话: {req.session_id}")
        if sess.finished:
            return self._build_response(sess, last_msg="本局训练已结束，可点击「换一只重练」开启新局。")

        cur_bar = sess.all_bars[sess.cursor]
        px = max(0.01, float(cur_bar.close))
        day_num = sess.cursor - sess.start_cursor + 1
        msg = ""
        fcfg = FeeConfig()

        # Authentic board-aware one-word limit-lock detection (ST±5% / 主板±10% / 双创±20% / 北交±30%)
        prev_c = float(sess.all_bars[sess.cursor - 1].close) if sess.cursor > 0 else float(cur_bar.open)
        lock_thresh = max(0.045, float(sess.limit_pct or 0.10) - 0.005)
        is_flat_bar = cur_bar.open == cur_bar.high == cur_bar.low == cur_bar.close and prev_c > 0
        one_word_up = is_flat_bar and ((px / prev_c) - 1.0) >= lock_thresh
        one_word_down = is_flat_bar and ((px / prev_c) - 1.0) <= -lock_thresh

        if req.action == "FINISH":
            sess.finished = True
            return self._build_response(sess, last_msg="已提前结束并揭晓真实标的与成绩单！")

        if req.action == "BUY":
            if one_word_up:
                msg = "⚠ 一字涨停封死，排队无对手盘无法买入！自动推进至下一交易日。"
            else:
                frac = max(0.1, min(1.0, float(req.fraction)))
                budget = sess.cash * frac * 0.9985
                min_lot = 200 if sess.board == "STAR" else 100
                raw_qty = int(budget // px)
                qty = raw_qty if sess.board == "STAR" else (raw_qty // 100) * 100
                if qty >= min_lot:
                    amt = round(qty * px, 2)
                    c_fee, s_fee, t_fee = calc_fees(Side.BUY, amt, fcfg)
                    fee = round(c_fee + s_fee + t_fee, 2)
                    if amt + fee <= sess.cash + 1e-6:
                        sess.cash = round(sess.cash - amt - fee, 2)
                        sess.position_qty += qty
                        sess.today_bought_qty += qty
                        sess.position_cost = round(sess.position_cost + amt + fee, 2)
                        sess.total_fees = round(sess.total_fees + fee, 2)
                        sess.trades.append(_TrainerTrade(sess.cursor, day_num, "BUY", px, qty, fee))
                        msg = f"买入 {_fmt_trainer_qty(qty, sess.board)} @ ¥{px:.2f}（T+1次日可卖，费 ¥{fee:.1f}）"
                    else:
                        msg = "可用现金不足最小买入单位及交易费用，自动观望推进下一日。"
                else:
                    msg = f"可用现金不足最小买入单位（{'科创板≥200股' if sess.board == 'STAR' else '100股'}），自动观望推进下一日。"

        elif req.action == "SELL":
            avail = max(0, sess.position_qty - sess.today_bought_qty)
            if avail <= 0:
                if sess.today_bought_qty > 0:
                    msg = "⚠ A股 T+1 限制：当日买入次日方可卖出！本根先推进次日解锁。"
                else:
                    msg = "当前无持仓可卖，自动观望推进下一日。"
            elif one_word_down:
                msg = "⚠ 一字跌停封死，买盘流动性枯竭无法卖出！自动推进至下一交易日。"
            else:
                frac = max(0.1, min(1.0, float(req.fraction)))
                if sess.board == "STAR":
                    # SSE STAR: < 200 odd lot must full-clear; partial sell must be >= 200 shares
                    if avail < 200 or frac >= 0.99:
                        qty = avail
                    else:
                        qty = min(avail, max(200, int(avail * frac)))
                else:
                    if avail < 100 or frac >= 0.99:
                        qty = avail
                    else:
                        qty = min(avail, max(100, (int(avail * frac) // 100) * 100))
                amt = round(qty * px, 2)
                c_fee, s_fee, t_fee = calc_fees(Side.SELL, amt, fcfg)
                fee = round(c_fee + s_fee + t_fee, 2)
                avg_c = sess.position_cost / max(1, sess.position_qty)
                cost_sold = avg_c * qty
                pnl = round(amt - fee - cost_sold, 2)
                sess.cash = round(sess.cash + amt - fee, 2)
                sess.position_qty -= qty
                if sess.position_qty <= 0:
                    sess.position_qty = 0
                    sess.position_cost = 0.0
                    sess.today_bought_qty = 0
                else:
                    sess.position_cost = round(max(0.0, sess.position_cost - cost_sold), 2)
                sess.realized_pnl = round(sess.realized_pnl + pnl, 2)
                sess.total_fees = round(sess.total_fees + fee, 2)
                sess.trades.append(_TrainerTrade(sess.cursor, day_num, "SELL", px, qty, fee, realized_pnl=pnl))
                msg = f"卖出 {_fmt_trainer_qty(qty, sess.board)} @ ¥{px:.2f}（净盈亏 {'+' if pnl >= 0 else ''}¥{pnl:.0f}）"
        else:
            msg = f"第 {day_num} 日观望，推进至下一交易日。"

        # Advance 1 trading day (unlock T+1!) unless already on final bar
        if sess.cursor < sess.end_cursor:
            sess.cursor += 1
            sess.today_bought_qty = 0
            nxt_px = float(sess.all_bars[sess.cursor].close)
            eq = round(sess.cash + sess.position_qty * nxt_px, 2)
            sess.equity_curve.append(eq)
            if sess.cursor >= sess.end_cursor:
                sess.finished = True
                msg = f"{msg} · 已走完全部训练周期，成绩单与真实标的已揭晓！"
        else:
            sess.finished = True

        return self._build_response(sess, last_msg=msg)

    def _build_response(self, sess: _TrainerSession, last_msg: str = "") -> TrainerSessionResponse:
        visible_raw = sess.all_bars[: sess.cursor + 1]
        cur_px = float(visible_raw[-1].close)
        start_px = float(sess.all_bars[sess.start_cursor].close)
        mv = round(sess.position_qty * cur_px, 2)
        equity = round(sess.cash + mv, 2)
        ret_pct = round(((equity - sess.initial_cash) / max(1.0, sess.initial_cash)) * 100.0, 2)
        bh_pct = round(((cur_px - start_px) / max(0.01, start_px)) * 100.0, 2)
        alpha_pct = round(ret_pct - bh_pct, 2)
        avg_cost = round(sess.position_cost / sess.position_qty, 2) if sess.position_qty > 0 else 0.0
        avail_sell = max(0, sess.position_qty - sess.today_bought_qty)

        # Mask dates until finished so user cannot guess by calendar date
        bars_out: list[KlineBar] = []
        for idx, b in enumerate(visible_raw):
            rel = idx - sess.start_cursor
            t_lbl = b.time if sess.finished else (f"T{rel}" if rel < 0 else f"T+{rel}")
            bars_out.append(
                KlineBar(
                    time=t_lbl,
                    open=b.open,
                    high=b.high,
                    low=b.low,
                    close=b.close,
                    volume_lots=b.volume_lots,
                    turnover=b.turnover,
                )
            )

        markers = [
            TrainerBarMarker(
                bar_index=tr.bar_idx,
                time=bars_out[tr.bar_idx].time if tr.bar_idx < len(bars_out) else f"T+{tr.day_num}",
                side=tr.side,
                price=tr.price,
                lots=max(1, tr.qty // 100),
                quantity=tr.qty,
                realized_pnl=tr.realized_pnl,
            )
            for tr in sess.trades
        ]

        summary_report: Optional[TrainerSummaryReport] = None
        if sess.finished:
            # Compute max drawdown from equity curve
            peak = sess.initial_cash
            max_dd = 0.0
            for e in sess.equity_curve:
                if e > peak:
                    peak = e
                dd = ((peak - e) / max(1.0, peak)) * 100.0
                if dd > max_dd:
                    max_dd = dd
            sells = [t for t in sess.trades if t.side == "SELL"]
            wins = sum(1 for t in sells if t.realized_pnl > 0)
            win_rate = round((wins / len(sells)) * 100.0, 1) if sells else (100.0 if ret_pct > 0 else 0.0)
            # Grade combining absolute return & excess Alpha vs buy-and-hold
            score_val = 60.0 + ret_pct * 2.2 + alpha_pct * 2.5 - max_dd * 1.1
            grade = "S" if score_val >= 88 else ("A" if score_val >= 76 else ("B" if score_val >= 62 else ("C" if score_val >= 48 else "D")))
            if alpha_pct >= 5.0:
                comment = f"波段节奏极佳！成功跑赢标的买持 +{alpha_pct:.2f}%，有效把握主升段并回避了回撤。"
            elif alpha_pct >= 0.0:
                comment = f"风控稳健，跑赢同期买持 +{alpha_pct:.2f}%；可在放量突破 MA20 / 缩量回踩时更果断提高仓位。"
            elif ret_pct > 0:
                comment = f"实现正收益 +{ret_pct:.2f}%，但因卖飞或仓位偏轻小幅跑输标的主升浪 ({bh_pct:+.2f}%)。"
            else:
                comment = f"本局承压 ({ret_pct:+.2f}%)，最大回撤 -{max_dd:.2f}%；建议结合止损纪律与均线多空排列减少逆势抄底。"
            eq_pct_curve = [
                round(((e - sess.initial_cash) / max(1.0, sess.initial_cash)) * 100.0, 2)
                for e in sess.equity_curve
            ]
            bench_bars = sess.all_bars[sess.start_cursor : sess.start_cursor + len(eq_pct_curve)]
            bh_pct_curve = [
                round(((float(b.close) - start_px) / max(0.01, start_px)) * 100.0, 2)
                for b in bench_bars
            ]
            curve_dates = [b.time[:10] for b in bench_bars]
            summary_report = TrainerSummaryReport(
                true_symbol=sess.true_symbol,
                true_name=sess.true_name,
                date_range=f"{sess.all_bars[sess.start_cursor].time[:10]} ~ {sess.all_bars[sess.cursor].time[:10]}",
                grade=grade,  # type: ignore[arg-type]
                strategy_return_pct=ret_pct,
                benchmark_return_pct=bh_pct,
                alpha_pct=alpha_pct,
                max_drawdown_pct=round(max_dd, 2),
                trades_count=len(sess.trades),
                win_rate_pct=win_rate,
                total_fees_rmb=sess.total_fees,
                comment=comment,
                equity_curve_pct=eq_pct_curve,
                benchmark_curve_pct=bh_pct_curve,
                curve_dates=curve_dates,
            )
            if not sess.recorded_in_history:
                sess.recorded_in_history = True
                self._history.insert(
                    0,
                    TrainerHistoryItem(
                        session_id=sess.session_id,
                        finished_at=time.time(),
                        mode=sess.mode,
                        pattern_focus=sess.pattern_focus,
                        pattern_label=PATTERN_LABELS.get(sess.pattern_focus, "随机全市场"),
                        true_symbol=sess.true_symbol,
                        true_name=sess.true_name,
                        date_range=summary_report.date_range,
                        grade=summary_report.grade,
                        strategy_return_pct=ret_pct,
                        benchmark_return_pct=bh_pct,
                        alpha_pct=alpha_pct,
                        max_drawdown_pct=summary_report.max_drawdown_pct,
                        trades_count=summary_report.trades_count,
                        win_rate_pct=win_rate,
                    ),
                )
                if len(self._history) > 50:
                    self._history = self._history[:50]
                self._save_history()

        pct_i = int(round(float(sess.limit_pct or 0.10) * 100))
        board_cn = {
            "STAR": f"科创板 ±{pct_i}%",
            "CHINEXT": f"创业板 ±{pct_i}%",
            "ST": f"ST ±{pct_i}%",
            "BSE": f"北交所 ±{pct_i}%",
        }.get(sess.board, f"主板 ±{pct_i}%")
        return TrainerSessionResponse(
            session_id=sess.session_id,
            mode=sess.mode,
            pattern_focus=sess.pattern_focus,
            pattern_label=PATTERN_LABELS.get(sess.pattern_focus, "随机全市场"),
            display_name=f"{sess.true_name} ({sess.true_symbol})" if sess.finished else f"神秘A股 {sess.masked_code}",
            board=sess.board,
            board_label=board_cn,
            day_current=sess.cursor - sess.start_cursor,
            day_total=sess.end_cursor - sess.start_cursor,
            finished=sess.finished,
            last_price=round(cur_px, 2),
            cash=sess.cash,
            position_qty=sess.position_qty,
            available_sell_qty=avail_sell,
            avg_cost=avg_cost,
            market_value=mv,
            total_equity=equity,
            return_pct=ret_pct,
            benchmark_return_pct=bh_pct,
            alpha_pct=alpha_pct,
            realized_pnl=sess.realized_pnl,
            bars=bars_out,
            markers=markers,
            last_message=last_msg,
            report=summary_report,
        )
