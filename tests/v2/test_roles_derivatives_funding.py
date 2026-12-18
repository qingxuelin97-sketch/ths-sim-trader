"""End-to-end tests for 6 roles, capital-tier tool gating, multi-asset derivatives,
LP & main-force debt pressure, 4-stage quant strategy lifecycle, market maker desk,
and 3-layer beginner guidance.
"""
from fastapi.testclient import TestClient

from simcore import rules as R
from simcore.engine import SimEngine
from simcore.server import create_app


def _make_eng():
    return SimEngine(
        seed=42,
        load_state=False,
        state_file=None,
        symbols=["sh600519", "sh600036", "sh601398", "sz000001", "sz000858", "sz002594",
                 "sz002475", "sz300750", "sz300059", "sh688981", "bj920799", "usNVDA", "usAAPL"],
    )


def test_six_roles_tiers_and_tool_gating():
    eng = _make_eng()
    # Main force Tier 0 (1M) should NOT have options or block_trade unlocked
    eng.select_role("main_force", tier=0)
    r_opt = eng.deriv_action("option", {"underlying": "sh000300", "kind": "PUT", "strike_ratio": 0.95, "qty": 1})
    assert not r_opt["ok"] and "未解锁" in r_opt["err"]
    r_blk = eng.deriv_action("block_trade", {"symbol": "sh600519", "side": "BUY", "qty": 2000})
    assert not r_blk["ok"] and "大宗" in r_blk["err"]

    # Upgrade to Private Hedge Tier 1 (100M) -> futures, options, margin/short all unlocked!
    r = eng.select_role("private_hedge", tier=1)
    assert r["ok"] and eng.user.cash == 100_000_000.0
    assert eng.deriv_action("future", {"code": "IF", "side": "SELL", "qty": 2})["ok"]
    assert eng.deriv_action("option", {"underlying": "sh000300", "kind": "PUT", "strike_ratio": 0.95, "qty": 5})["ok"]
    assert eng.deriv_action("margin_borrow", {"amount": 5_000_000})["ok"]
    assert eng.derivatives.maintenance_ratio() is not None
    eng.run_until(R.T_0930 + 60)
    assert eng.deriv_action("short_sell", {"symbol": "usNVDA", "qty": 50})["ok"]
    assert eng.deriv_action("cover_short", {"symbol": "usNVDA", "qty": 50})["ok"]
    assert eng.deriv_action("margin_repay", {"amount": 5_000_000})["ok"]


def test_public_fund_compliance_and_sleeves():
    eng = _make_eng()
    # Without quick_deploy, 0% stocks violates 80% floor
    eng.select_role("public_fund", tier=1, quick_deploy=False)
    comp = eng.role_mgr.compliance_snapshot()
    floor_chk = next(c for c in comp["checks"] if c["key"] == "equity_floor")
    assert floor_chk["status"] == "breach"

    # Quick-deploy satisfies 80% equity floor & liquidity floor
    eng.select_role("public_fund", tier=1, quick_deploy=True)
    comp2 = eng.role_mgr.compliance_snapshot()
    assert next(c for c in comp2["checks"] if c["key"] == "equity_floor")["status"] == "ok"
    assert next(c for c in comp2["checks"] if c["key"] == "liq_floor")["status"] == "ok"

    # Allocate repo, bond, CB and verify EOD yields
    assert eng.deriv_action("sleeve", {"sleeve": "bond", "amount": 5_000_000})["ok"]
    assert eng.deriv_action("sleeve", {"sleeve": "cb", "amount": 5_000_000})["ok"]
    res = eng.derivatives.end_of_day()
    assert res["yield"] > 0


def test_etf_tracking_rebalance_and_pcf_futures():
    eng = _make_eng()
    eng.select_role("etf_manager", tier=1, quick_deploy=False)
    eng.run_until(R.T_0930 + 60)
    # Suspend a heavy constituent to trigger blocked constituent + PCF futures substitution
    eng.markets["sh600519"].suspended = True
    r = eng.deriv_action("etf_rebalance", {"code": "ETF_HS300", "target_invest": 0.92})
    assert r["ok"]
    assert r["orders"] > 0
    assert r["blocked_amt"] > 200_000
    # Because PCF cash-sub is ON, IF long futures were bought to fill blocked exposure
    assert eng.derivatives.futures.get("IF") is not None and eng.derivatives.futures["IF"].qty > 0
    em = eng.derivatives.etf_metrics()
    assert em["covered_pct"] > 25.0


def test_lp_redemption_and_main_force_debt_bleed():
    eng = _make_eng()
    # 1) LP mode: simulate sharp NAV drop -> LP mood drops & panic redemption / IC pressure triggers
    eng.select_role("public_fund", tier=0, quick_deploy=False)
    eng.day_index = 40  # past lockup
    eng.funding.nav_history = [1.0, 1.0, 1.0]
    eng.user.cash *= 0.88  # -12% drawdown
    res = eng.funding.end_of_day(0.01)
    assert res["dd_pct"] >= 10.0
    assert res["net_lp_flow"] < 0
    assert eng.funding.ic_pressure >= 65.0
    assert len(eng.funding.ic_directives) >= 1

    # 2) Main force Tier 1 (20M) has priority配资 + 15-day bridge loan; interest bleeds even on suspended stocks
    eng.select_role("main_force", tier=1)
    cash_before = eng.user.cash
    assert eng.funding.peizi_principal > 0 and len(eng.funding.bridges) == 1
    res_mf = eng.funding.end_of_day(0.0)
    assert res_mf["daily_cost"] > 0
    assert eng.user.cash < cash_before

    # Bridge maturity with insufficient cash triggers 30% default penalty
    b = eng.funding.bridges[0]
    eng.day_index = b.due_day
    eng.user.cash = 10_000.0
    eng.funding.end_of_day(0.0)
    assert b.defaulted is True


def test_four_stage_quant_lifecycle_and_market_maker():
    eng = _make_eng()
    eng.select_role("quant_manager", tier=1)
    assert eng.quant_action("preset", {"key": "us_t0_scalp", "auto_start": True})["ok"]
    # Manual stock lock & unlock
    assert eng.quant_action("lock_stock", {"symbol": "sh600519", "mode": "MANUAL_BAN", "days": 2})["ok"]
    assert "sh600519" in eng.quant_sys.locks
    assert eng.quant_action("unlock_stock", {"symbol": "sh600519"})["ok"]
    assert "sh600519" not in eng.quant_sys.locks
    # Advance into continuous session so quant system runs cleanly
    eng.run_until(R.T_0930 + 180)
    snap = eng.quant_sys.snapshot()
    assert snap["hft"]["day_limit"] == 20000
    # Kill switch retires all running strategies
    assert eng.quant_action("kill", {"flatten": False})["ok"]
    assert all(s.status == "RETIRED" for s in eng.quant_sys.strategies.values())

    # Market maker role: starter holdings + auto_quote maintains coverage
    eng.select_role("market_maker", tier=0)
    # 做市义务只在科创板/北交所做市股票：开户即为做市标的配置库存
    assert eng.role_mgr.mm_desk.symbols and all(s.startswith(("sh688", "bj")) for s in eng.role_mgr.mm_desk.symbols)
    assert eng.user.h(eng.role_mgr.mm_desk.symbols[0]).total > 0
    assert eng.mm_action("toggle_auto", {"enabled": True})["ok"]
    eng.run_until(R.T_0930 + 300)
    mm_snap = eng.role_mgr.mm_desk.snapshot()
    assert mm_snap["auto_quote"] is True


def test_workbench_rest_api_and_debrief():
    eng = _make_eng()
    app = create_app(engine=eng, run_loop=False)
    client = TestClient(app)

    r = client.get("/api/workbench?symbol=usNVDA")
    assert r.status_code == 200
    wb = r.json()
    assert len(wb["roles_catalog"]) == 6
    assert len(wb["guidance"]["glossary"]) >= 5
    assert len(wb["guidance"]["quests"]) >= 5
    # Verify US T+0 tip surfaces when inspecting usNVDA
    assert any("美股" in t["title"] for t in wb["guidance"]["tips"])

    # Switch role via API and close day to generate daily debrief
    r2 = client.post("/api/role/select", json={"role_id": "etf_manager", "tier": 0, "quick_deploy": True})
    assert r2.status_code == 200
    eng.run_until(R.T_0930 + 30)
    eng._end_day()
    wb2 = client.get("/api/workbench").json()
    assert len(wb2["guidance"]["debriefs"]) >= 1
    assert wb2["guidance"]["debriefs"][0]["grade"] in ("S", "A", "B", "C", "D")
