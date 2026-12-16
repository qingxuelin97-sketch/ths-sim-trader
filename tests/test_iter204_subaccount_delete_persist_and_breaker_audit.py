import asyncio

from backend.engine.manager import MarketManager
from backend.models import CircuitBreakerConfigRequest, CreateSubAccountRequest


def test_iter204_subaccount_lifecycle_and_circuit_breaker_audit(tmp_path):
    """Verify sub-account create/delete returns accurate counts & persists cleanly, and circuit-breaker updates emit audit events."""

    async def _run():
        mgr = MarketManager()
        mgr.sub_accounts_dir = tmp_path / "sub_accounts"
        mgr.sub_accounts_dir.mkdir(parents=True, exist_ok=True)

        created = await mgr.create_sub_account(
            CreateSubAccountRequest(
                account_id="quant_test_204",
                label="量化测试户",
                initial_cash=500_000.0,
                margin_enabled=True,
                max_leverage=2.0,
            )
        )
        assert created.account_id == "quant_test_204"
        assert created.initial_cash == 500_000.0
        assert mgr.accounts["quant_test_204"].margin_enabled is True

        listed = mgr.list_sub_accounts(sort_by_pnl=True)
        assert any(a.account_id == "quant_test_204" for a in listed.accounts)

        del_res = await mgr.delete_sub_account("quant_test_204")
        assert del_res["deleted"] == "quant_test_204"
        assert del_res["accounts_count"] == len(mgr.accounts)
        assert "quant_test_204" not in mgr.accounts

        # Circuit breaker config update emits CIRCUIT_BREAKER_UPDATED audit event
        cb = await mgr.configure_circuit_breaker_async(
            CircuitBreakerConfigRequest(
                enabled=True,
                max_drawdown_pct=5.0,
                max_daily_loss_pct=3.0,
                max_orders_per_minute=20,
                auto_cancel_open_on_trip=True,
                auto_pause_algos_on_trip=True,
            )
        )
        assert cb.enabled is True
        assert cb.max_drawdown_pct == 5.0
        assert cb.max_daily_loss_pct == 3.0
        assert cb.max_orders_per_minute == 20
        events = mgr.hub.list_audit_events(event_type="CIRCUIT_BREAKER_UPDATED", limit=5)
        assert len(events) >= 1
        assert "最大回撤≤5.0%" in events[0].summary

    asyncio.run(_run())
