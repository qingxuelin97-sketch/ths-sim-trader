import asyncio

from backend.feed.ashare_feed import AShareFeedClient
from backend.models import LimitPoolStock, StreakLadderResponse, StreakTierGroup


def test_iter179_market_breadth_falls_back_to_tencent_streak_ladder():
    client = AShareFeedClient()

    # Simulate EastMoney push2ex unreachable ({})
    async def fake_em_down(url: str, headers=None, retries=0, timeout=2.0):
        return {}

    dragon = LimitPoolStock(
        symbol="sz000721", code="000721", name="西安饮食", price=9.14, change_pct=9.99,
        turnover_yi=1.37, turnover_rate_pct=2.93, limit_streak=5, first_seal_time="", industry="主板10cm",
    )
    second = LimitPoolStock(
        symbol="sh600712", code="600712", name="南宁百货", price=5.12, change_pct=10.11,
        turnover_yi=3.54, turnover_rate_pct=13.30, limit_streak=2, first_seal_time="", industry="主板10cm",
    )
    ld_stock = LimitPoolStock(
        symbol="sz002261", code="002261", name="拓维信息", price=18.00, change_pct=-10.00,
        turnover_yi=9.50, turnover_rate_pct=9.10, limit_streak=1, first_seal_time="", industry="主板10cm",
    )

    async def fake_streak_ladder():
        return StreakLadderResponse(
            timestamp=1.0,
            cst_time="15:00:00",
            trade_date="2026-12-11",
            source="腾讯实盘全市场涨跌停与连板直扫",
            sealed_limit_up_count=65,
            broken_board_count=7,
            limit_down_count=12,
            broken_board_rate_pct=9.7,
            seal_success_rate_pct=90.3,
            max_streak=5,
            space_dragon=dragon,
            relay_ecology_label="主升强接力",
            tiers=[
                StreakTierGroup(streak=5, label="5连板", count=1, stocks=[dragon]),
                StreakTierGroup(streak=2, label="2连板", count=1, stocks=[second]),
            ],
            dominant_themes=[],
            broken_samples=[],
            limit_down_samples=[ld_stock],
            summary="ok",
        )

    client._get_json_safe = fake_em_down  # type: ignore[method-assign]
    client.fetch_streak_ladder = fake_streak_ladder  # type: ignore[method-assign]

    snap = asyncio.run(client.fetch_market_breadth(pool_limit=16))
    assert snap.limit_up_count == 65
    assert snap.limit_down_count == 12
    assert snap.max_streak == 5
    assert [s.symbol for s in snap.limit_up_pool] == ["sz000721", "sh600712"]
    assert [s.symbol for s in snap.limit_down_pool] == ["sz002261"]
    assert "腾讯" in snap.source
