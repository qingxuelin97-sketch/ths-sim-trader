import asyncio
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

from backend.engine.manager import MarketManager
from backend.feed.ashare_feed import AShareFeedClient
from backend.models import LimitPoolStock, MarketBreadthSnapshot, StreakLadderResponse, StreakTierGroup


def test_iter178_tencent_streak_ladder_fallback_and_emotion_cycle_sync():
    client = AShareFeedClient()

    fake_up = {
        "data": {
            "rank_list": [
                # New IPO (must be ignored)
                {"code": "bj920113", "name": "N邦泽", "zxj": "44.07", "zdf": "35.52", "zdf_d5": "35.52", "hsl": "95.5", "turnover": "38719"},
                # 20cm ChiNext sealed limit-up (1-board)
                {"code": "sz300766", "name": "每日互动", "zxj": "24.24", "zdf": "20.00", "zdf_d5": "25.14", "hsl": "22.7", "turnover": "120000"},
                # Main board 3-board dragon
                {"code": "sh600712", "name": "南宁百货", "zxj": "6.66", "zdf": "10.08", "zdf_d5": "33.10", "hsl": "14.2", "turnover": "42000"},
                # Broken board candidate (touched limit-up then fell back)
                {"code": "sz300577", "name": "开润股份", "zxj": "23.66", "zdf": "15.50", "zdf_d5": "16.00", "hsl": "11.5", "turnover": "31000"},
            ]
        }
    }
    fake_dn = {
        "data": {
            "rank_list": [
                {"code": "sz002261", "name": "拓维信息", "zxj": "18.00", "zdf": "-10.00", "hsl": "9.1", "turnover": "95000"},
            ]
        }
    }

    async def fake_get_json(url: str, headers=None, retries=0, timeout=3.0):
        if "direct=down" in url:
            return fake_up
        if "direct=up" in url:
            return fake_dn
        if "sh600712" in url:
            # 3 consecutive 10% limit-ups
            return {
                "data": {
                    "sh600712": {
                        "qfqday": [
                            ["2026-12-08", "4.9", "5.00"],
                            ["2026-12-09", "5.1", "5.50"],
                            ["2026-12-10", "5.6", "6.05"],
                            ["2026-12-11", "6.2", "6.66"],
                        ]
                    }
                }
            }
        if "sz300766" in url:
            # 1 board today only
            return {
                "data": {
                    "sz300766": {
                        "qfqday": [
                            ["2026-12-10", "20.0", "20.20"],
                            ["2026-12-11", "20.5", "24.24"],
                        ]
                    }
                }
            }
        return None

    # Mock qt.gtimg.cn broken board check (49 tilde-separated fields: idx 1=name, 3=cur, 33=high, 47=limit_up)
    fields = ["0"] * 50
    fields[1] = "开润股份"
    fields[3] = "23.66"
    fields[33] = "24.58"
    fields[47] = "24.58"
    qt_body = f'v_sz300577="{"~".join(fields)}";\n'.encode("gbk")

    class FakeClient:
        async def get(self, url: str, timeout: float = 4.0):
            return SimpleNamespace(status_code=200, content=qt_body)

    client._get_json_safe = fake_get_json  # type: ignore[method-assign]
    client._get_client = lambda: FakeClient()  # type: ignore[method-assign]

    cst = timezone(timedelta(hours=8))
    bj_now = datetime(2026, 12, 11, 15, 5, 0, tzinfo=cst)
    res = asyncio.run(client._fetch_streak_ladder_tencent(bj_now))
    assert res is not None
    assert res.sealed_limit_up_count == 2, f"Expected 2 sealed (excluding IPO N邦泽), got {res.sealed_limit_up_count}"
    assert res.broken_board_count == 1
    assert res.limit_down_count == 1
    assert res.max_streak == 3
    assert res.space_dragon is not None and res.space_dragon.symbol == "sh600712"
    assert [t.streak for t in res.tiers] == [3, 1]
    assert len(res.broken_samples) == 1 and res.broken_samples[0].symbol == "sz300577"

    # 2. EmotionCycle falls back to get_streak_ladder_async when market_breadth returns 0/0/0
    mgr = MarketManager.__new__(MarketManager)
    mgr.sim_engines = {}

    async def fake_empty_breadth(pool_limit: int = 16):
        return MarketBreadthSnapshot(
            trade_date="2026-12-11", limit_up_count=0, limit_down_count=0, max_streak=0,
            limit_up_pool=[], limit_down_pool=[], updated_at=1.0, source="empty",
        )

    async def fake_ladder():
        return StreakLadderResponse(
            timestamp=1.0, cst_time="15:00:00", trade_date="2026-12-11",
            source="tencent", sealed_limit_up_count=65, broken_board_count=7,
            limit_down_count=12, broken_board_rate_pct=9.7, seal_success_rate_pct=90.3,
            max_streak=5, relay_ecology_label="主升强接力", tiers=[], dominant_themes=[], summary="ok",
        )

    mgr.get_market_breadth_async = fake_empty_breadth  # type: ignore[method-assign]
    mgr.get_streak_ladder_async = fake_ladder  # type: ignore[method-assign]

    ec = asyncio.run(mgr.get_emotion_cycle_async())
    assert ec.live_limit_up_count == 65
    assert ec.live_limit_down_count == 12
    assert ec.live_max_streak == 5
