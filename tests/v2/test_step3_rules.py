"""Step 3: rules verified from primary or real-record sources replace the earlier assumptions."""
from types import SimpleNamespace

from simcore import evidence as ev
from simcore.roles import BSE_MM_MIN_QTY, mm_class, mm_max_spread


def test_bse_public_trading_info_and_severe_fluctuation_thresholds():
    # 当日收盘价涨跌幅 ±20%、振幅 30%、换手率 20% 的前 5 只（真实龙虎榜上榜原因）
    assert ev.LHB_RULES["BSE"] == (0.20, False, 0.30, 0.20)
    assert ev.ABNORMAL_3D["BSE"] == 0.40
    assert ev.severe_thresholds("BSE") == (1.50, -0.60, 3.00, -0.75)
    assert ev.severe_thresholds("MAIN") == (1.00, -0.50, 2.00, -0.70)
    assert "BSE" in ev.SEVERE_3X_BOARDS and "STAR" not in ev.SEVERE_3X_BOARDS


def test_bse_market_making_spread_and_quantity():
    def mk(board, price_c):
        spec = SimpleNamespace(board=board, adv_shares=1e7)
        return SimpleNamespace(spec=spec, prev_close=price_c, fx_rate=1.0, last_or_prev=lambda: price_c)
    assert mm_class(mk("BSE", 1000)) == "北交所"
    assert abs(mm_max_spread(mk("BSE", 1000)) - 0.02) < 1e-12          # 10 元：2%
    assert abs(mm_max_spread(mk("BSE", 50)) - 0.04) < 1e-12            # 0.5 元：两个最小价位 = 4%
    assert BSE_MM_MIN_QTY == 1000
    assert mm_max_spread(mk("STAR", 10000)) in (0.015, 0.02, 0.03)     # 科创板仍按指南第8号分类
