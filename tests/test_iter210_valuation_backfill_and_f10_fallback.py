import asyncio

from backend.engine.manager import MarketManager
from backend.engine.microstructure import SimStockEngine
from backend.feed.ashare_feed import AShareFeedClient
from backend.models import (
    CompanyFinancialsResponse,
    CompanyProfile,
    FinancialPeriodItem,
    StockMeta,
)


def test_sim_engine_backfill_live_valuation_after_sina_boot():
    """Verify SimStockEngine self-heals PE/PB/MCap/VolRatio once Tencent live quote arrives."""
    meta = StockMeta(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        market="SH",
        board="MAIN",
        limit_pct=0.10,
        prev_close=1525.0,
        limit_up=1677.5,
        limit_down=1372.5,
        float_cap_yi=19200.0,
    )
    sim = SimStockEngine(meta, initial_price=1525.0)
    assert sim.snapshot().pe_ttm == 0.0
    assert sim.snapshot().pb == 0.0

    changed = sim.backfill_live_valuation(
        last_price=1525.0,
        pe_ttm=23.46,
        pb=7.11,
        market_cap_yi=19276.26,
        float_cap_yi=19276.26,
        volume_ratio=1.35,
    )
    assert changed is True
    snap = sim.snapshot()
    assert 23.0 <= snap.pe_ttm <= 24.0
    assert 7.0 <= snap.pb <= 7.3
    assert sim._live_volume_ratio == 1.35


def test_financials_statement_fallback_computes_pe_pb_and_heals_sim():
    """Verify get_financials_async derives exact PE(TTM) & PB from F10 statements when quote lacked them."""
    mgr = MarketManager()
    mgr._save_state = lambda *a, **kw: None  # type: ignore[method-assign]
    sym = "sh600519"
    sim = mgr.sim_engines[sym]
    sim._base_pe_ttm = 0.0
    sim._base_pb = 0.0
    sim._base_mcap_yi = 19000.0
    sim._val_ref_price = sim.snapshot().last_price

    fake_f10 = CompanyFinancialsResponse(
        symbol=sym,
        code="600519",
        name="贵州茅台",
        profile=CompanyProfile(org_name="贵州茅台酒股份有限公司"),
        reports=[
            FinancialPeriodItem(report_date="2026-09-30", report_name="2026三季报", bps=216.95, eps=51.53, net_profit=64.5e9)
        ],
        single_quarter_reports=[
            FinancialPeriodItem(report_date="2026-09-30", report_name="2026Q3", net_profit=20.0e9),
            FinancialPeriodItem(report_date="2026-06-30", report_name="2026Q2", net_profit=17.5e9),
            FinancialPeriodItem(report_date="2026-03-31", report_name="2026Q1", net_profit=27.0e9),
            FinancialPeriodItem(report_date="2025-12-31", report_name="2025Q4", net_profit=21.5e9),
        ],
        annual_reports=[
            FinancialPeriodItem(report_date="2025-12-31", report_name="2025年报", net_profit=86.0e9)
        ],
    )
    # Seed cache directly so test stays 100% deterministic & offline
    import time as _time
    mgr._financials_cache[sym] = (_time.time(), fake_f10)

    res = asyncio.run(mgr.get_financials_async(sym))
    expected_pb = round(res.last_price / 216.95, 2)
    expected_pe = round((res.market_cap_yi * 1e8) / 86.0e9, 2)
    assert abs(res.pb - expected_pb) <= 0.05
    assert abs(res.pe_ttm - expected_pe) <= 0.15
    # Verify SIM engine itself was healed too!
    assert sim.snapshot().pb > 0
    assert sim.snapshot().pe_ttm > 0


def test_tencent_quote_batch_retries_once_before_sina_fallback():
    """Verify transient first-attempt Tencent error retries once and returns rich PE/PB/VolRatio."""
    calls: list[str] = []

    class _FakeResp:
        def __init__(self, body: bytes):
            self.status_code = 200
            self.content = body

    class _FlakyTencentClient:
        async def get(self, url: str, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                raise RuntimeError("transient TLS reset")
            # Minimal valid 52-field Tencent quote payload for sh600519
            fields = ["0"] * 53
            fields[1] = "贵州茅台"
            fields[3] = "1542.00"
            fields[4] = "1525.52"
            fields[5] = "1538.00"
            fields[6] = "45000"
            fields[33] = "1550.00"
            fields[34] = "1510.00"
            fields[38] = "0.40"
            fields[39] = "23.46"
            fields[44] = "19276.26"
            fields[45] = "19276.26"
            fields[46] = "7.11"
            fields[47] = "1678.07"
            fields[48] = "1372.97"
            fields[49] = "1.23"
            fields[51] = "1535.91"
            line = f'v_sh600519="{"~".join(fields)}";\n'.encode("gbk")
            return _FakeResp(line)

    feed = AShareFeedClient()
    feed._get_client = lambda: _FlakyTencentClient()  # type: ignore[method-assign]
    out = asyncio.run(feed.fetch_quotes_batch(["sh600519"]))
    assert len(calls) == 2
    assert all("qt.gtimg.cn" in u for u in calls)
    assert "sh600519" in out
    assert out["sh600519"].pe_ttm == 23.46
    assert out["sh600519"].pb == 7.11
    assert out["sh600519"].volume_ratio == 1.23
