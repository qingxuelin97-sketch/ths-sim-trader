from backend.engine.backtest import _t_plus_1_unlocked, run_kline_backtest
from backend.engine.kline_trainer import KlineTrainerEngine
from backend.models import BacktestRequest, KlineBar, TrainerActionRequest, TrainerStartRequest


def _make_intraday_60m_bars() -> list[KlineBar]:
    """Synthetic 60m bars across 8 trading days (4 bars/day) with sharp intraday swings to stress T+1."""
    times_per_day = ["10:30", "11:30", "14:00", "15:00"]
    # Designed so MA_CROSS / RSI_REVERT generate signals intraday right after entry
    closes_by_day = [
        [10.0, 9.8, 9.5, 9.2],    # Day 1 drop (RSI oversold)
        [9.0, 9.1, 8.2, 8.0],     # Day 2: buy on bounce or oversold, then steep same-day crash (-10%!)
        [8.5, 9.6, 10.2, 10.8],   # Day 3: rally -> T+1 unlocked, can take profit / sell
        [10.9, 10.5, 9.7, 9.3],   # Day 4 pullback
        [9.1, 8.9, 9.4, 9.8],     # Day 5 bounce
        [10.4, 11.2, 10.1, 9.5],  # Day 6 spike & reversal
        [9.4, 9.9, 10.5, 11.0],   # Day 7 rally
        [11.3, 11.1, 10.8, 10.9], # Day 8 hold
    ]
    bars: list[KlineBar] = []
    for d_idx, day_closes in enumerate(closes_by_day, start=1):
        dt = f"2026-12-{d_idx:02d}"
        for t_str, c in zip(times_per_day, day_closes):
            bars.append(
                KlineBar(
                    time=f"{dt} {t_str}",
                    open=c,
                    high=round(c * 1.01, 2),
                    low=round(c * 0.99, 2),
                    close=c,
                    volume_lots=5000,
                    turnover=round(c * 5000 * 100, 2),
                )
            )
    return bars


def test_t_plus_1_unlocked_helper_calendar_day():
    assert _t_plus_1_unlocked("2026-12-10 11:30", "2026-12-10 10:30", 1, 0) is False
    assert _t_plus_1_unlocked("2026-12-10 15:00", "2026-12-10 10:30", 3, 0) is False
    assert _t_plus_1_unlocked("2026-12-11 10:30", "2026-12-10 15:00", 4, 3) is True
    assert _t_plus_1_unlocked("2026-12-11", "2026-12-10", 1, 0) is True
    assert _t_plus_1_unlocked("2026-12-10", "2026-12-10", 0, 0) is False


def test_intraday_60m_backtest_never_sells_same_calendar_day():
    """Regression for Iter 207: 60m/30m backtests (including hard SL/TP) MUST obey A-share calendar-day T+1!"""
    bars = _make_intraday_60m_bars()
    req = BacktestRequest(
        symbol="sz000001",
        strategy="RSI_MEANREV",
        period="60m",
        initial_cash=100_000.0,
        stop_loss_pct=3.0,
        take_profit_pct=4.0,
        params={"period": 3, "low": 40, "high": 60},
    )
    res = run_kline_backtest(bars, "平安银行", req)
    assert len(res.trades) >= 1, "Expected at least one round-trip trade on synthetic 60m bars"
    for tr in res.trades:
        assert tr.exit_date[:10] > tr.entry_date[:10], (
            f"A-share T+1 violated on 60m backtest: bought {tr.entry_date}, sold {tr.exit_date}"
        )


def test_kline_trainer_history_disk_persistence(tmp_path):
    """Verify completed K-line blind training sessions persist to disk and reload cleanly."""
    hist_path = tmp_path / "trainer_history.json"
    bars = [
        KlineBar(
            time=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
            open=10.0 + i * 0.05,
            high=10.2 + i * 0.05,
            low=9.8 + i * 0.05,
            close=10.1 + i * 0.05,
            volume_lots=8000,
            turnover=8_000_000.0,
        )
        for i in range(60)
    ]
    eng1 = KlineTrainerEngine(persist_path=hist_path)
    sess = eng1.start_session(
        TrainerStartRequest(mode="HISTORY_BLIND", bars_visible=25, session_days=10),
        [("sz000001", "平安银行", "MAIN", 0.10, bars)],
    )
    eng1.apply_action(TrainerActionRequest(session_id=sess.session_id, action="BUY", fraction=0.5))
    eng1.apply_action(TrainerActionRequest(session_id=sess.session_id, action="FINISH"))
    assert hist_path.exists()
    assert eng1.get_history().total_rounds == 1

    # Reload into a brand-new engine instance -> history preserved!
    eng2 = KlineTrainerEngine(persist_path=hist_path)
    h2 = eng2.get_history()
    assert h2.total_rounds == 1
    assert h2.items[0].session_id == sess.session_id
    assert h2.items[0].true_symbol == "sz000001"
