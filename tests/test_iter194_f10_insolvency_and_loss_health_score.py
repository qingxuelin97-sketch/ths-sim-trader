from __future__ import annotations

from backend.engine.manager import MarketManager
from backend.models import (
    BalanceCashflowSnapshot,
    CompanyFinancialsResponse,
    CompanyProfile,
    FinancialPeriodItem,
)


def test_iter194_f10_insolvent_loss_making_company_gets_zero_roe_pts_and_insolvency_flag():
    # 1. Insolvent loss-making company (mirrors real sz300027 ST华谊 2026Q3 fundamentals)
    distressed = CompanyFinancialsResponse(
        symbol="sz300027",
        code="300027",
        name="ST华谊",
        updated_at=0.0,
        source="unit-test",
        latest_report_name="2026三季报",
        pe_ttm=0.0,
        pb=0.0,
        market_cap_yi=35.5,
        float_cap_yi=33.7,
        profile=CompanyProfile(org_name="华谊兄弟传媒股份有限公司"),
        reports=[
            FinancialPeriodItem(
                report_date="2026-09-30",
                report_name="2026三季报",
                revenue=120_499_461.68,
                revenue_yoy_pct=-42.0,
                net_profit=-63_029_156.94,
                net_profit_yoy_pct=-110.0,
                eps=-0.02,
                bps=-0.0335,
                roe_pct=None,
                gross_margin_pct=15.0,
                net_margin_pct=-52.3,
                debt_ratio_pct=101.99,
            )
        ],
        statements=[
            BalanceCashflowSnapshot(
                report_date="2026-09-30",
                total_assets=4_500_000_000.0,
                total_liabilities=4_590_000_000.0,
                total_equity=-90_000_000.0,
                monetary_funds=120_000_000.0,
                operating_cashflow=-50_000_000.0,
            )
        ],
    )
    hs_bad = MarketManager._compute_financial_health_summary(distressed)
    assert hs_bad is not None
    assert hs_bad.quality_grade == "弱"
    assert hs_bad.quality_score < 25.0, f"Insolvent loss-maker must score <25, got {hs_bad.quality_score}"
    assert any("资不抵债" in rf for rf in hs_bad.risk_flags), f"Expected insolvency risk flag, got {hs_bad.risk_flags}"
    assert any("亏损" in rf for rf in hs_bad.risk_flags), f"Expected loss-making risk flag, got {hs_bad.risk_flags}"

    # 2. High-moat profitable leader stays high quality ('优') with zero insolvency flags
    leader = CompanyFinancialsResponse(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        updated_at=0.0,
        source="unit-test",
        latest_report_name="2026三季报",
        pe_ttm=23.3,
        pb=7.06,
        market_cap_yi=19000.0,
        float_cap_yi=19000.0,
        profile=CompanyProfile(org_name="贵州茅台酒股份有限公司"),
        reports=[
            FinancialPeriodItem(
                report_date="2026-09-30",
                report_name="2026三季报",
                revenue=120_000_000_000.0,
                revenue_yoy_pct=16.5,
                net_profit=60_000_000_000.0,
                net_profit_yoy_pct=17.2,
                eps=48.0,
                bps=185.0,
                roe_pct=24.2,
                gross_margin_pct=91.5,
                net_margin_pct=50.0,
                debt_ratio_pct=14.0,
            )
        ],
        statements=[
            BalanceCashflowSnapshot(
                report_date="2026-09-30",
                total_assets=280_000_000_000.0,
                total_liabilities=39_200_000_000.0,
                total_equity=240_800_000_000.0,
                monetary_funds=160_000_000_000.0,
                operating_cashflow=69_000_000_000.0,
            )
        ],
    )
    hs_good = MarketManager._compute_financial_health_summary(leader)
    assert hs_good is not None
    assert hs_good.quality_grade == "优" and hs_good.quality_score >= 85.0
    assert hs_good.risk_flags == []
