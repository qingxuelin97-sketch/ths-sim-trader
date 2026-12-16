from backend.engine.backtest import run_kline_backtest
from backend.engine.kline_trainer import KlineTrainerEngine
from backend.models import BacktestRequest, KlineBar, TrainerActionRequest, TrainerStartRequest


def _make_trend_bars(base: float, n: int = 45) -> list[KlineBar]:
    bars: list[KlineBar] = []
    px = base
    for i in range(n):
        if i < 20:
            px = round(px * 0.997, 2)
        elif i < 35:
            px = round(px * 1.015, 2)
        else:
            # Pullback so MA_CROSS also completes a SELL round trip
            px = round(px * 0.982, 2)
        bars.append(
            KlineBar(
                time=f"2026-{(i // 20) + 1:02d}-{(i % 20) + 1:02d}",
                open=round(px * 0.998, 2),
                high=round(px * 1.008, 2),
                low=round(px * 0.992, 2),
                close=px,
                volume_lots=10000,
                turnover=round(px * 10000 * 100, 2),
            )
        )
    return bars


def test_iter197_backtest_star_200_minimum_and_1share_sizing():
    bars = _make_trend_bars(base=1000.0, n=45)
    # 1. With ¥150,000 cash on STAR sh688256 (~¥1000/sh), cannot afford 200 shares -> 0 buys!
    req_low = BacktestRequest(
        symbol="sh688256",
        strategy="MA_CROSS",
        initial_cash=150_000.0,
        params={"fast": 3.0, "slow": 8.0},
    )
    res_low = run_kline_backtest(bars, name="寒武纪-U", req=req_low)
    assert all(p.signal != "BUY" for p in res_low.curve)
    assert res_low.final_equity == 150_000.0

    # 2. With ¥245,000 cash on STAR sh688256 (~¥1000/sh), buys >= 200 shares in 1-share increments!
    req_ok = BacktestRequest(
        symbol="sh688256",
        strategy="MA_CROSS",
        initial_cash=245_000.0,
        params={"fast": 3.0, "slow": 8.0},
    )
    res_ok = run_kline_backtest(bars, name="寒武纪-U", req=req_ok)
    assert any(p.signal == "BUY" for p in res_ok.curve)
    assert len(res_ok.trades) >= 1
    assert res_ok.trades[0].quantity >= 200


def test_iter197_backtest_20pct_board_one_word_limit_lock_precision():
    # Build ChiNext/STAR (±20%) bars:
    # Case A: flat +10% bars are NOT limit-locked on ±20% ChiNext -> BUY MUST execute!
    # Case B: flat +20% bars ARE limit-locked on ±20% ChiNext -> BUY MUST be blocked!
    def _build_flat_rally(step_mult: float) -> list[KlineBar]:
        out: list[KlineBar] = []
        px = 20.0
        for i in range(30):
            if i < 20:
                px = round(px * 0.995, 2)
                out.append(
                    KlineBar(
                        time=f"2026-01-{i + 1:02d}",
                        open=round(px * 1.005, 2),
                        high=round(px * 1.01, 2),
                        low=round(px * 0.99, 2),
                        close=px,
                        volume_lots=5000,
                    )
                )
            else:
                px = round(px * step_mult, 2)
                out.append(
                    KlineBar(
                        time=f"2026-02-{i - 19:02d}",
                        open=px,
                        high=px,
                        low=px,
                        close=px,
                        volume_lots=5000,
                    )
                )
        return out

    req_cn = BacktestRequest(
        symbol="sz300750",
        strategy="MA_CROSS",
        initial_cash=100_000.0,
        params={"fast": 3.0, "slow": 8.0},
    )
    res_10pct = run_kline_backtest(_build_flat_rally(1.10), name="宁德时代", req=req_cn)
    assert any(p.signal == "BUY" for p in res_10pct.curve), "±20% ChiNext must NOT treat +10% as one-word limit lock"

    res_20pct = run_kline_backtest(_build_flat_rally(1.20), name="宁德时代", req=req_cn)
    assert all(p.signal != "BUY" for p in res_20pct.curve), "±20% ChiNext MUST block BUY on +20% one-word limit lock"


def test_iter197_kline_trainer_star_partial_sell_and_one_word_limit_locks():
    bars: list[KlineBar] = []
    px = 140.0
    for i in range(42):
        if i == 26:
            # One-word +20% limit-up on STAR
            px = round(px * 1.20, 2)
            bars.append(KlineBar(time=f"2026-03-{i + 1:02d}", open=px, high=px, low=px, close=px, volume_lots=500))
        elif i == 28:
            # One-word -20% limit-down on STAR
            px = round(px * 0.80, 2)
            bars.append(KlineBar(time=f"2026-03-{i + 1:02d}", open=px, high=px, low=px, close=px, volume_lots=500))
        else:
            bars.append(
                KlineBar(
                    time=f"2026-03-{i + 1:02d}",
                    open=round(px * 0.995, 2),
                    high=round(px * 1.01, 2),
                    low=round(px * 0.99, 2),
                    close=px,
                    volume_lots=5000,
                )
            )

    eng = KlineTrainerEngine()
    sess = eng.start_session(
        TrainerStartRequest(symbol="sh688981", bars_visible=26, session_days=12, initial_cash=50_000.0),
        candidates=[("sh688981", "中芯国际", "STAR", 0.20, bars)],
    )
    assert sess.board == "STAR"
    raw = eng._sessions[sess.session_id]
    raw.all_bars = bars
    raw.cursor = 25
    raw.start_cursor = 25
    raw.end_cursor = 38

    # Day 1 (idx 25, normal ¥140): buy 100% -> ~356 shares on STAR (>=200, 1-share increment!), formatted as 股!
    r1 = eng.apply_action(TrainerActionRequest(session_id=sess.session_id, action="BUY", fraction=1.0))
    assert r1.position_qty >= 300
    assert "股" in r1.last_message
    assert r1.markers[-1].quantity == r1.position_qty

    # Day 2 (idx 26, +20% one-word limit-up): BUY must be blocked!
    raw.cash = 50_000.0
    r2 = eng.apply_action(TrainerActionRequest(session_id=sess.session_id, action="BUY", fraction=0.5))
    assert "一字涨停" in r2.last_message

    # Day 3 (idx 27, normal): partial SELL (fraction=0.5) on ~356 shares STAR -> MUST sell >= 200 shares (not 100!)
    qty_before = r2.position_qty
    r3 = eng.apply_action(TrainerActionRequest(session_id=sess.session_id, action="SELL", fraction=0.5))
    sold_qty = qty_before - r3.position_qty
    assert sold_qty >= 200, f"Expected STAR partial sell >= 200, got {sold_qty}"
    assert "股" in r3.last_message

    # Day 4 (idx 28, -20% one-word limit-down): SELL must be blocked!
    rem_before_ld = r3.position_qty
    r4 = eng.apply_action(TrainerActionRequest(session_id=sess.session_id, action="SELL", fraction=1.0))
    assert "一字跌停" in r4.last_message
    assert r4.position_qty == rem_before_ld

    # Day 5 (idx 29, normal): remaining < 200 STAR odd-lot -> even partial SELL MUST full-clear!
    assert 0 < r4.position_qty < 200
    r5 = eng.apply_action(TrainerActionRequest(session_id=sess.session_id, action="SELL", fraction=0.3))
    assert r5.position_qty == 0
