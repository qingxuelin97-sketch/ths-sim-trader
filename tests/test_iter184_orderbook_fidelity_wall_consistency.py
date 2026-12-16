from __future__ import annotations

from backend.engine.orderbook_fidelity import evaluate_orderbook_fidelity, extract_book_shape_metrics
from backend.models import MarketMode, OrderBookLevel, OrderBookSnapshot


def _mk_snap(ask_vols: list[int], bid_vols: list[int], base_px: float = 20.0) -> OrderBookSnapshot:
    asks = [OrderBookLevel(price=round(base_px + 0.01 * (i + 1), 2), volume=v, lots=v // 100) for i, v in enumerate(ask_vols)]
    bids = [OrderBookLevel(price=round(base_px - 0.01 * i, 2), volume=v, lots=v // 100) for i, v in enumerate(bid_vols)]
    return OrderBookSnapshot(
        symbol="sz002268",
        code="002268",
        name="电科网安",
        mode=MarketMode.SIM,
        board="MAIN",
        limit_pct=0.10,
        last_price=base_px,
        prev_close=base_px,
        open_price=base_px,
        high_price=base_px + 0.1,
        low_price=base_px - 0.1,
        limit_up=round(base_px * 1.1, 2),
        limit_down=round(base_px * 0.9, 2),
        timestamp=1700000000.0,
        avg_price=base_px,
        change=0.0,
        change_pct=0.0,
        volume_lots=10000,
        turnover=20_000_000.0,
        asks=asks,
        bids=bids,
    )


def test_iter184_orderbook_fidelity_rejects_extreme_one_sided_live_wall_and_winsorizes_moderate():
    # 1. Extreme 48:1 live ask wall (e.g. sz002268 电科网安 close sell wall) must be rejected as non-symmetric
    #    just like rules.validate_continuous_orderbook(..., max_side_ratio=12.0), never scoring clean SIM as 0.04x!
    live_wall = _mk_snap(ask_vols=[500_000, 600_000, 500_000, 500_000, 500_000], bid_vols=[10_000, 10_000, 10_000, 10_000, 10_000])
    sim_clean = _mk_snap(ask_vols=[12_000, 11_000, 10_000, 10_000, 9_000], bid_vols=[11_000, 10_000, 10_000, 9_000, 9_000])
    telem = {"ofi_return_corr": 0.45, "ofi_samples": 40, "order_to_trade_ratio": 4.2, "empty_book_steps": 0}

    lm = extract_book_shape_metrics(live_wall, winsorize_side_wall=True)
    assert lm["valid_continuous"] == 0.0
    item = evaluate_orderbook_fidelity("sz002268", "电科网安", "MID", sim_clean, live_wall, telem)
    assert item.has_live_continuous is False
    assert item.fidelity_score >= 82.0

    # 2. Moderate 6:1 live side asymmetry is winsorized at 3.5x (consistent with validate_continuous_orderbook)
    live_mod = _mk_snap(ask_vols=[60_000, 60_000, 60_000, 60_000, 60_000], bid_vols=[10_000, 10_000, 10_000, 10_000, 10_000])
    lm_mod = extract_book_shape_metrics(live_mod, winsorize_side_wall=True)
    raw_mod = extract_book_shape_metrics(live_mod, winsorize_side_wall=False)
    assert lm_mod["valid_continuous"] == 1.0
    assert lm_mod["top5_rmb"] < raw_mod["top5_rmb"] * 0.72

    # 3. Balanced 1.3:1 live book is completely untouched
    live_bal = _mk_snap(ask_vols=[13_000, 13_000, 13_000, 13_000, 13_000], bid_vols=[10_000, 10_000, 10_000, 10_000, 10_000])
    assert extract_book_shape_metrics(live_bal, winsorize_side_wall=True) == extract_book_shape_metrics(live_bal, winsorize_side_wall=False)
