import asyncio
from datetime import datetime
import tempfile
from pathlib import Path

from backend.engine.manager import MarketManager
from backend.engine.rules import CST
from backend.models import (
    CreateConditionalOrderRequest,
    CreatePovRequest,
    CreateSniperRequest,
    CreateTwapRequest,
    CreateVwapRequest,
    MarketMode,
    OrderStatus,
    OrderType,
    Side,
)


def _make_sim_manager(algo_path: Path | None = None) -> MarketManager:
    mgr = MarketManager()
    mgr.mode = MarketMode.SIM
    if algo_path is not None:
        mgr.algo_path = algo_path
    t_open = datetime(2026, 12, 11, 10, 20, 0, tzinfo=CST)
    for sim in mgr.sim_engines.values():
        sim.sim_clock = t_open
    return mgr


def test_iter196_star_twap_vwap_pov_sniper_never_slice_below_200():
    mgr = _make_sim_manager()
    star_sym = "sh688981"
    assert mgr.metas[star_sym].board == "STAR"
    snap = mgr.get_orderbook(star_sym)

    # 1. STAR TWAP: 500 shares split into 5 slices -> MUST cap to 2 slices (min 200 each) AND absorb 100-share stub!
    twap = asyncio.run(
        mgr.create_twap_order(
            CreateTwapRequest(
                symbol=star_sym,
                side=Side.BUY,
                total_quantity=500,
                slices=5,
                interval_sec=1.0,
                order_type=OrderType.BEST_5_IOC,
            )
        )
    )
    assert twap.slices_total == 2  # 500 // 200 == 2 (not 5!)
    asyncio.run(mgr.evaluate_algo_tasks(force_twap=True))
    asyncio.run(mgr.evaluate_algo_tasks(force_twap=True))
    child_orders = [mgr.account.orders[oid] for oid in twap.child_order_ids]
    assert len(child_orders) >= 1
    assert all(o.status != OrderStatus.REJECTED for o in child_orders), [o.reject_reason for o in child_orders]
    assert all(o.quantity >= 200 for o in child_orders)
    assert twap.status == "COMPLETED"
    assert twap.executed_quantity == 500

    # 2. STAR VWAP: 600 shares split into 6 slices -> MUST cap to 3 slices (>=200 each) with 0 rejections!
    vwap = asyncio.run(
        mgr.create_vwap_order(
            CreateVwapRequest(
                symbol=star_sym,
                side=Side.BUY,
                total_quantity=600,
                slices=6,
                interval_sec=1.0,
                profile="ASHARE_U",
                order_type=OrderType.BEST_5_IOC,
            )
        )
    )
    assert vwap.slices_total == 3
    for _ in range(3):
        asyncio.run(mgr.evaluate_algo_tasks(force_twap=True))
    vwap_children = [mgr.account.orders[oid] for oid in vwap.child_order_ids]
    assert all(o.status != OrderStatus.REJECTED for o in vwap_children), [o.reject_reason for o in vwap_children]
    assert all(o.quantity >= 200 for o in vwap_children)
    assert vwap.status == "COMPLETED"
    assert vwap.executed_quantity == 600

    # 3. STAR POV: 300 shares with force_twap -> must absorb 100-share stub into single >=200 buy (300 shares) with 0 rejections!
    pov = asyncio.run(
        mgr.create_pov_order(
            CreatePovRequest(
                symbol=star_sym,
                side=Side.BUY,
                total_quantity=300,
                participation_rate_pct=20.0,
                max_slice_lots=2,
                order_type=OrderType.BEST_5_IOC,
            )
        )
    )
    asyncio.run(mgr.evaluate_algo_tasks(force_twap=True))
    pov_children = [mgr.account.orders[oid] for oid in pov.child_order_ids]
    assert len(pov_children) == 1
    assert pov_children[0].status != OrderStatus.REJECTED
    assert pov_children[0].quantity == 300
    assert pov.status == "COMPLETED"

    # 4. STAR SNIPER: 300 shares with max_slice_lots=1 -> effective floor 200 + stub absorption -> executes 300 shares cleanly!
    ask1 = snap.asks[0].price
    snp = asyncio.run(
        mgr.create_sniper_order(
            CreateSniperRequest(
                symbol=star_sym,
                side=Side.BUY,
                total_quantity=300,
                limit_price=round(ask1 * 1.015, 2),
                max_slice_lots=1,
                min_sweep_lots=1,
            )
        )
    )
    asyncio.run(mgr.evaluate_algo_tasks(force_twap=True))
    snp_children = [mgr.account.orders[oid] for oid in snp.child_order_ids]
    assert len(snp_children) == 1
    assert snp_children[0].status != OrderStatus.REJECTED
    assert snp_children[0].quantity == 300
    assert snp.status == "COMPLETED"


def test_iter196_conditional_order_persisted_to_disk():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "algo_tasks.json"
        mgr = _make_sim_manager(p)
        snap = mgr.get_orderbook("sh688981")
        cnd = asyncio.run(
            mgr.create_conditional_order(
                CreateConditionalOrderRequest(
                    symbol="sh688981",
                    side=Side.BUY,
                    trigger_op="GTE",
                    trigger_price=round(snap.last_price * 1.05, 2),
                    quantity=237,
                    order_type=OrderType.BEST_5_IOC,
                )
            )
        )
        assert "237股" in cnd.note
        assert p.exists()
        # Reload a fresh MarketManager from the same algo_path and confirm conditional order survived persistence!
        mgr2 = _make_sim_manager(p)
        mgr2._load_algo_tasks()
        assert cnd.task_id in mgr2.algo_tasks
        assert mgr2.algo_tasks[cnd.task_id].total_quantity == 237
