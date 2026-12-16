import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.engine.microstructure import SimStockEngine
from backend.engine.rules import calc_price_limits, to_cents
from backend.models import StockMeta


def _make_star_stock() -> SimStockEngine:
    pc = 100.0
    ld, lu = calc_price_limits(pc, 0.20)
    meta = StockMeta(
        symbol="sh688256",
        code="688256",
        market="sh",
        name="寒武纪-U",
        board="STAR",
        limit_pct=0.20,
        prev_close=pc,
        limit_down=ld,
        limit_up=lu,
        lot_size=200,
        float_cap_yi=4000.0,
        market_cap_yi=4000.0,
    )
    return SimStockEngine(meta, initial_price=pc)


def test_underwater_stock_never_emits_gainers_list_banner():
    """
    Iter 211 Regression:
    A stock down -2.57% crossing the GAINERS_LIST attention threshold with neutral/non-negative
    retail_fomo_sentiment MUST NOT emit "登上涨幅榜前列" or "登上涨幅榜·被市场看见"!
    """
    sim = _make_star_stock()
    sim._last_notified_stage = "RADAR_ALERT"
    sim.retail_fomo_sentiment = 0.05  # neutral/slightly positive bounce sentiment
    sim.attention_score = 56.0
    sim.last_price_cents = to_cents(97.43)  # -2.57% underwater
    sim._recent_price_tape.clear()
    sim._recent_price_tape.append((0.0, 97.60))

    sim._update_market_attention(1.0)

    assert "登上涨幅榜" not in sim.last_game_event, f"Underwater stock emitted gainers banner: {sim.last_game_event}"
    assert "登上涨幅榜" not in sim.visibility_label, f"Underwater stock got gainers label: {sim.visibility_label}"
    assert ("跌幅" in sim.last_game_event) or ("跌幅" in sim.visibility_label)


def test_underwater_rapid_rebound_emits_deep_rebound_not_gainers_banner():
    """
    When an underwater stock (-2.5%) surges rapidly (+1.5% in 3m), it should emit the authentic
    A-share '深水急拉反抽' event instead of falsely claiming '登上涨幅榜前列'.
    """
    sim = _make_star_stock()
    sim._last_notified_stage = "RADAR_ALERT"
    sim.retail_fomo_sentiment = 0.15
    sim.attention_score = 56.0
    sim.last_price_cents = to_cents(97.50)  # -2.50% underwater
    sim._recent_price_tape.clear()
    sim._recent_price_tape.append((0.0, 95.80))  # +1.77% rapid 3m rebound!

    sim._update_market_attention(1.0)

    assert "登上涨幅榜" not in sim.last_game_event
    assert "深水" in sim.last_game_event or "反抽" in sim.last_game_event
    assert sim.visibility_label == "跌幅榜异动·放量博弈"


def test_real_rally_stock_still_emits_gainers_list_banner():
    """
    When a stock genuinely rallies (+3.5% >= +1.5%), it MUST emit '登上涨幅榜前列'
    and display '登上涨幅榜·被市场看见' as intended.
    """
    sim = _make_star_stock()
    sim._last_notified_stage = "RADAR_ALERT"
    sim.retail_fomo_sentiment = 0.35
    sim.attention_score = 54.0
    sim.last_price_cents = to_cents(103.50)  # +3.50% real rally
    sim._recent_price_tape.clear()
    sim._recent_price_tape.append((0.0, 102.00))

    sim._update_market_attention(1.0)

    assert "登上涨幅榜前列" in sim.last_game_event
    assert sim.visibility_label == "登上涨幅榜·被市场看见"
