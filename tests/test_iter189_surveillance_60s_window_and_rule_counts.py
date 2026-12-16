from __future__ import annotations

import time

from backend.engine.surveillance import ExchangeSurveillanceEngine
from backend.models import Side


def test_iter189_surveillance_prunes_stale_60s_events_and_exposes_7_rule_hit_counts():
    eng = ExchangeSurveillanceEngine()
    now = time.time()

    # Inject stale (>60s old) and fresh (<60s old) timestamps into sliding windows
    eng._order_events_60s.extend([now - 120.0, now - 75.0, now - 10.0, now - 2.0])
    eng._cancel_events_60s.extend([now - 90.0, now - 5.0])

    st = eng.get_status()
    assert st.orders_last_60s == 2, f"Expected 2 fresh orders, got {st.orders_last_60s}"
    assert st.cancels_last_60s == 1, f"Expected 1 fresh cancel, got {st.cancels_last_60s}"
    expected_rules = {
        "PULL_UP_DUMP",
        "SPOOFING_CANCEL",
        "LIMIT_SEAL_CANCEL",
        "HIGH_FREQ_STORM",
        "TAIL_MANIPULATION",
        "SELF_TRADE_WASH",
        "DOMINANT_FLOW",
    }
    assert expected_rules.issubset(set(st.rule_hit_counts.keys()))
    assert st.total_violations_count == 0
    assert all(v == 0 for v in st.rule_hit_counts.values())

    # Trigger an authentic PULL_UP_DUMP violation (emptying book + heavy price impact)
    evs = eng.on_order_placed_and_matched(
        symbol="sz300027",
        name="ST华谊",
        side=Side.BUY,
        notional_rmb=800_000.0,
        filled_notional_rmb=800_000.0,
        levels_cleared=5,
        emptied_book=True,
        price_impact_pct=4.2,
        sim_hour=10,
        sim_minute=15,
        stock_total_turnover_rmb=2_000_000.0,
    )
    assert len(evs) >= 1
    st2 = eng.get_status()
    assert st2.total_violations_count == len(eng.violations) >= 1
    assert st2.rule_hit_counts["PULL_UP_DUMP"] >= 1
    assert st2.risk_score > 0.0
